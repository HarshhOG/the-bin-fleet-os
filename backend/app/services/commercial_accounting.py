from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.finance import (
    FinancialObligation,
    Payment,
    PaymentAllocation,
    TripExpense,
    VendorLedger,
)
from app.models.fleet import DailyRentalCalculation, Truck, TruckContract, Vendor
from app.models.trip import Trip
from app.services.calculation_engine import q2
from app.services.workflow_engine import next_code, post_vendor_ledger_entry, record_audit_log


def resolve_active_contract_for_trip(
    db: Session,
    *,
    tenant_id: str,
    truck_id: str,
    booking_date: date,
) -> TruckContract | None:
    """Resolve active effective-dated commercial contract for a truck at trip booking date."""
    contracts = db.scalars(
        select(TruckContract)
        .where(
            TruckContract.tenant_id == tenant_id,
            TruckContract.truck_id == truck_id,
            TruckContract.status == "ACTIVE",
            TruckContract.effective_from <= booking_date,
        )
        .order_by(TruckContract.effective_from.desc(), TruckContract.version_no.desc())
    ).all()
    for c in contracts:
        if c.effective_to is None or c.effective_to >= booking_date:
            return c
    return None


def _normalize_charge_items(raw_items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if not raw_items:
        return normalized
    for idx, item in enumerate(raw_items, start=1):
        amt = float(q2(item.get("amount", 0) or 0))
        if amt <= 0:
            continue
        raw_code = str(item.get("code") or f"CHG_{idx}").strip().upper()[:24]
        raw_label = str(item.get("label") or raw_code).strip()
        direction = str(item.get("direction") or "VENDOR_OWES_BIN").strip().upper()
        if direction not in ("VENDOR_OWES_BIN", "BIN_OWES_VENDOR"):
            direction = "VENDOR_OWES_BIN"
        category = str(item.get("category") or "CHARGE").strip().upper()
        normalized.append(
            {
                "code": raw_code,
                "label": raw_label,
                "amount": amt,
                "direction": direction,
                "category": category,
                "active": bool(item.get("active", True)),
            }
        )
    return normalized


def build_trip_commercial_snapshot(contract: TruckContract | None) -> dict[str, Any]:
    """Capture immutable commercial terms from a contract into a trip-level snapshot."""
    if not contract:
        return {
            "contract_id": None,
            "contract_code": None,
            "contract_version_no": None,
            "effective_from": None,
            "effective_to": None,
            "rental_charging_basis": "NONE",
            "vehicle_rental_amount": 0.0,
            "fixed_profit_share_amt": 0.0,
            "expense_recovery_rules": {"mode": "INDEPENDENT_BY_LINE"},
            "other_charges": [],
            "deductions": [],
            "is_overridden": False,
            "base_contract_terms": None,
            "override_history": [],
        }

    basis = (contract.rental_charging_basis or "MONTHLY_PRORATED").strip().upper()
    if basis == "PER_TRIP":
        rental_amt = float(q2(contract.fixed_trip_rental_amt))
    elif basis == "DAILY":
        base_daily = contract.fixed_trip_rental_amt if Decimal(contract.fixed_trip_rental_amt) > 0 else contract.daily_rent
        rental_amt = float(q2(base_daily))
    else:
        rental_amt = float(q2(contract.fixed_trip_rental_amt))

    profit_share = float(q2(contract.fixed_profit_share_amt))
    terms = contract.commercial_terms_json or {}
    all_items = _normalize_charge_items(terms.get("other_charges"))
    vendor_charges = [i for i in all_items if i["direction"] == "VENDOR_OWES_BIN" and i.get("active", True)]
    bin_deductions = [i for i in all_items if i["direction"] == "BIN_OWES_VENDOR" and i.get("active", True)]
    extra_deductions = _normalize_charge_items(terms.get("deductions"))
    for d in extra_deductions:
        d["direction"] = "BIN_OWES_VENDOR"
        bin_deductions.append(d)

    base_terms = {
        "contract_id": contract.id,
        "contract_code": contract.contract_code,
        "contract_version_no": contract.version_no,
        "rental_charging_basis": basis,
        "vehicle_rental_amount": rental_amt,
        "fixed_profit_share_amt": profit_share,
        "expense_recovery_rules": deepcopy(contract.expense_recovery_rules_json or {"mode": "INDEPENDENT_BY_LINE"}),
        "other_charges": deepcopy(vendor_charges),
        "deductions": deepcopy(bin_deductions),
    }

    return {
        "contract_id": contract.id,
        "contract_code": contract.contract_code,
        "contract_version_no": contract.version_no,
        "effective_from": contract.effective_from.isoformat(),
        "effective_to": contract.effective_to.isoformat() if contract.effective_to else None,
        "rental_charging_basis": basis,
        "vehicle_rental_amount": rental_amt,
        "fixed_profit_share_amt": profit_share,
        "expense_recovery_rules": deepcopy(base_terms["expense_recovery_rules"]),
        "other_charges": deepcopy(vendor_charges),
        "deductions": deepcopy(bin_deductions),
        "is_overridden": False,
        "base_contract_terms": base_terms,
        "override_history": [],
    }


def _create_commercial_obligation(
    db: Session,
    *,
    trip: Trip,
    obligation_type: str,
    direction: str,
    source_entity_type: str,
    source_entity_id: str,
    amount: Decimal,
    entry_type: str,
    description: str,
    actor_user_id: str,
    source_snapshot: dict[str, Any],
) -> FinancialObligation | None:
    amt = q2(amount)
    if amt <= Decimal("0.00"):
        return None

    existing = db.scalar(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == trip.tenant_id,
            FinancialObligation.source_entity_type == source_entity_type,
            FinancialObligation.source_entity_id == source_entity_id,
            FinancialObligation.obligation_type == obligation_type,
        )
    )
    if existing:
        return None

    queue_type = "VENDOR_RECEIVABLE" if direction == "RECEIVABLE" else "VENDOR_PAYABLE"
    bucket = "RECEIVABLE" if direction == "RECEIVABLE" else "PAYABLE"

    obl = FinancialObligation(
        tenant_id=trip.tenant_id,
        obligation_code=next_code(db, FinancialObligation, trip.tenant_id, "OBL"),
        queue_type=queue_type,
        obligation_type=obligation_type,
        direction=direction,
        party_type="VENDOR",
        party_id=trip.vendor_id,
        source_entity_type=source_entity_type,
        source_entity_id=source_entity_id,
        trip_id=trip.id,
        truck_id=trip.truck_id,
        vendor_id=trip.vendor_id,
        team_id=trip.team_id,
        amount_due=amt,
        amount_settled=Decimal("0.00"),
        outstanding_amount=amt,
        due_date=trip.booking_date,
        status="OPEN",
        verification_status="VERIFIED",
        source_snapshot_json=source_snapshot,
    )
    db.add(obl)
    db.flush()

    post_vendor_ledger_entry(
        db,
        tenant_id=trip.tenant_id,
        vendor_id=trip.vendor_id,
        entry_date=trip.booking_date,
        entry_type=entry_type,
        ledger_bucket=bucket,
        reference_type=source_entity_type,
        reference_id=obl.id,
        trip_id=trip.id,
        truck_id=trip.truck_id,
        team_id=trip.team_id,
        debit_amount=amt if direction == "RECEIVABLE" else Decimal("0.00"),
        credit_amount=amt if direction == "PAYABLE" else Decimal("0.00"),
        description=f"{description} ({trip.trip_code})",
        created_by=actor_user_id,
    )
    return obl


def materialize_trip_commercial_obligations(
    db: Session,
    *,
    trip: Trip,
    actor_user_id: str,
) -> list[FinancialObligation]:
    """Idempotently materialize verified receivable and payable obligations from a trip's commercial snapshot."""
    snap = deepcopy(trip.commercial_snapshot_json or {})
    if not snap:
        return []

    created: list[FinancialObligation] = []
    base_meta = {
        "trip_code": trip.trip_code,
        "contract_id": snap.get("contract_id"),
        "contract_code": snap.get("contract_code"),
        "contract_version_no": snap.get("contract_version_no"),
        "is_overridden": snap.get("is_overridden", False),
    }

    rental_amt = q2(snap.get("vehicle_rental_amount", 0) or 0)
    if rental_amt > Decimal("0.00"):
        obl = _create_commercial_obligation(
            db,
            trip=trip,
            obligation_type="VEHICLE_RENTAL",
            direction="RECEIVABLE",
            source_entity_type="TRIP_COMMERCIAL",
            source_entity_id=trip.id,
            amount=rental_amt,
            entry_type="VEHICLE_RENTAL",
            description=f"Trip vehicle rental ({snap.get('rental_charging_basis', 'PER_TRIP')})",
            actor_user_id=actor_user_id,
            source_snapshot={**base_meta, "rental_charging_basis": snap.get("rental_charging_basis")},
        )
        if obl:
            created.append(obl)

    profit_amt = q2(snap.get("fixed_profit_share_amt", 0) or 0)
    if profit_amt > Decimal("0.00"):
        obl = _create_commercial_obligation(
            db,
            trip=trip,
            obligation_type="PROFIT_SHARE",
            direction="RECEIVABLE",
            source_entity_type="TRIP_COMMERCIAL",
            source_entity_id=trip.id,
            amount=profit_amt,
            entry_type="PROFIT_SHARE",
            description="Fixed BIN trip profit-sharing fee",
            actor_user_id=actor_user_id,
            source_snapshot={**base_meta, "fixed_profit_share_amt": float(profit_amt)},
        )
        if obl:
            created.append(obl)

    for idx, chg in enumerate(_normalize_charge_items(snap.get("other_charges")), start=1):
        if chg["direction"] == "VENDOR_OWES_BIN" and chg.get("active", True):
            obl = _create_commercial_obligation(
                db,
                trip=trip,
                obligation_type="OTHER_VENDOR_CHARGE",
                direction="RECEIVABLE",
                source_entity_type="TRIP_COMMERCIAL_CHARGE",
                source_entity_id=f"{trip.id}:VOB:{idx}:{chg['code']}",
                amount=q2(chg["amount"]),
                entry_type="OTHER_VENDOR_CHARGE",
                description=f"Contract charge: {chg['label']}",
                actor_user_id=actor_user_id,
                source_snapshot={**base_meta, "charge": chg},
            )
            if obl:
                created.append(obl)

    for idx, ded in enumerate(_normalize_charge_items(snap.get("deductions")), start=1):
        if ded.get("active", True):
            obl = _create_commercial_obligation(
                db,
                trip=trip,
                obligation_type="CONTRACTUAL_OBLIGATION",
                direction="PAYABLE",
                source_entity_type="TRIP_COMMERCIAL_CHARGE",
                source_entity_id=f"{trip.id}:BOV:{idx}:{ded['code']}",
                amount=q2(ded["amount"]),
                entry_type="CONTRACTUAL_OBLIGATION",
                description=f"Contractual payable / obligation: {ded['label']}",
                actor_user_id=actor_user_id,
                source_snapshot={**base_meta, "charge": ded},
            )
            if obl:
                created.append(obl)

    if created:
        record_audit_log(
            db,
            tenant_id=trip.tenant_id,
            actor_user_id=actor_user_id,
            actor_role=None,
            action="MATERIALIZE_COMMERCIAL",
            entity_type="TRIP",
            entity_id=trip.id,
            new_values={
                "trip_code": trip.trip_code,
                "created_obligations": [
                    {"code": o.obligation_code, "type": o.obligation_type, "direction": o.direction, "amount": str(o.amount_due)}
                    for o in created
                ],
            },
        )
    db.flush()
    return created


def override_trip_commercial_snapshot(
    db: Session,
    *,
    trip: Trip,
    updates: dict[str, Any],
    actor_user_id: str,
    actor_name: str,
    actor_roles: str,
    reason: str,
) -> dict[str, Any]:
    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise ValueError("Mandatory reason is required when overriding trip commercial terms")

    existing_comm = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == trip.tenant_id,
            FinancialObligation.trip_id == trip.id,
            FinancialObligation.source_entity_type.in_(["TRIP_COMMERCIAL", "TRIP_COMMERCIAL_CHARGE"]),
            FinancialObligation.status != "REVERSED",
        )
    ).all()
    if existing_comm:
        raise ValueError(
            "Commercial obligations have already been materialized for this trip; record an audited financial adjustment instead of modifying the snapshot."
        )

    snap = deepcopy(trip.commercial_snapshot_json or build_trip_commercial_snapshot(None))
    prev_values = {
        "rental_charging_basis": snap.get("rental_charging_basis"),
        "vehicle_rental_amount": snap.get("vehicle_rental_amount"),
        "fixed_profit_share_amt": snap.get("fixed_profit_share_amt"),
        "expense_recovery_rules": deepcopy(snap.get("expense_recovery_rules")),
        "other_charges": deepcopy(snap.get("other_charges", [])),
        "deductions": deepcopy(snap.get("deductions", [])),
    }

    if updates.get("rental_charging_basis") is not None:
        snap["rental_charging_basis"] = str(updates["rental_charging_basis"]).strip().upper()
    if updates.get("vehicle_rental_amount") is not None:
        snap["vehicle_rental_amount"] = float(q2(updates["vehicle_rental_amount"]))
    if updates.get("fixed_profit_share_amt") is not None:
        snap["fixed_profit_share_amt"] = float(q2(updates["fixed_profit_share_amt"]))
    if updates.get("expense_recovery_rules") is not None:
        snap["expense_recovery_rules"] = deepcopy(updates["expense_recovery_rules"])
    if updates.get("other_charges") is not None:
        items = _normalize_charge_items(updates["other_charges"])
        for it in items:
            it["direction"] = "VENDOR_OWES_BIN"
        snap["other_charges"] = items
    if updates.get("deductions") is not None:
        items = _normalize_charge_items(updates["deductions"])
        for it in items:
            it["direction"] = "BIN_OWES_VENDOR"
        snap["deductions"] = items

    new_values = {
        "rental_charging_basis": snap.get("rental_charging_basis"),
        "vehicle_rental_amount": snap.get("vehicle_rental_amount"),
        "fixed_profit_share_amt": snap.get("fixed_profit_share_amt"),
        "expense_recovery_rules": deepcopy(snap.get("expense_recovery_rules")),
        "other_charges": deepcopy(snap.get("other_charges", [])),
        "deductions": deepcopy(snap.get("deductions", [])),
    }

    now = datetime.now(timezone.utc)
    history = list(snap.get("override_history") or [])
    history.append(
        {
            "override_no": len(history) + 1,
            "overridden_by": actor_user_id,
            "overridden_by_name": actor_name,
            "overridden_at": now.isoformat(),
            "reason": cleaned_reason,
            "previous_values": prev_values,
            "new_values": new_values,
        }
    )
    snap["is_overridden"] = True
    snap["override_history"] = history

    trip.commercial_snapshot_json = snap
    trip.commercial_override_by = actor_user_id
    trip.commercial_override_at = now
    trip.commercial_override_reason = cleaned_reason
    trip.last_modified_by = actor_user_id

    record_audit_log(
        db,
        tenant_id=trip.tenant_id,
        actor_user_id=actor_user_id,
        actor_role=actor_roles,
        action="COMMERCIAL_OVERRIDE",
        entity_type="TRIP",
        entity_id=trip.id,
        old_values=prev_values,
        new_values=new_values,
        reason=cleaned_reason,
    )
    db.flush()
    return snap


def create_obligation_adjustment(
    db: Session,
    *,
    obligation: FinancialObligation,
    adjustment_type: str,
    amount: Decimal,
    reason: str,
    actor_user_id: str,
    actor_roles: str,
) -> FinancialObligation:
    """Append-only adjustment/credit against an existing obligation without deleting history."""
    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise ValueError("Mandatory reason required for financial adjustment")
    amt = q2(amount)
    if amt <= Decimal("0.00"):
        raise ValueError("Adjustment amount must be greater than zero")

    adj_mode = (adjustment_type or "").strip().upper()
    if adj_mode not in ("ADDITIONAL_CHARGE", "CREDIT_OR_WAIVER"):
        raise ValueError("adjustment_type must be ADDITIONAL_CHARGE or CREDIT_OR_WAIVER")

    if adj_mode == "CREDIT_OR_WAIVER":
        if amt > Decimal(obligation.outstanding_amount):
            raise ValueError(
                f"Credit/waiver {amt} cannot exceed current outstanding amount {obligation.outstanding_amount}"
            )
        old_out = Decimal(obligation.outstanding_amount)
        adj_count = db.scalars(
            select(FinancialObligation).where(
                FinancialObligation.tenant_id == obligation.tenant_id,
                FinancialObligation.adjusted_from_obligation_id == obligation.id,
            )
        ).all()
        adj_obl = FinancialObligation(
            tenant_id=obligation.tenant_id,
            obligation_code=next_code(db, FinancialObligation, obligation.tenant_id, "ADJ"),
            queue_type=obligation.queue_type,
            obligation_type=f"CREDIT_ADJUSTMENT_{len(adj_count) + 1}",
            direction=obligation.direction,
            party_type=obligation.party_type,
            party_id=obligation.party_id,
            source_entity_type="OBLIGATION_ADJUSTMENT",
            source_entity_id=f"{obligation.id}:{len(adj_count) + 1}",
            trip_id=obligation.trip_id,
            truck_id=obligation.truck_id,
            vendor_id=obligation.vendor_id,
            customer_id=obligation.customer_id,
            team_id=obligation.team_id,
            amount_due=Decimal("0.00"),
            amount_settled=amt,
            outstanding_amount=Decimal("0.00"),
            due_date=date.today(),
            status="SETTLED",
            verification_status="VERIFIED",
            adjusted_from_obligation_id=obligation.id,
            source_snapshot_json={
                "adjustment_type": adj_mode,
                "credit_amount": float(amt),
                "target_obligation_code": obligation.obligation_code,
                "reason": cleaned_reason,
            },
        )
        db.add(adj_obl)
        obligation.amount_due = q2(max(Decimal("0.00"), Decimal(obligation.amount_due) - amt))
        obligation.outstanding_amount = q2(max(Decimal("0.00"), Decimal(obligation.amount_due) - Decimal(obligation.amount_settled)))
        if obligation.outstanding_amount == Decimal("0.00"):
            obligation.status = "SETTLED"

        if obligation.vendor_id:
            if obligation.direction == "RECEIVABLE":
                post_vendor_ledger_entry(
                    db,
                    tenant_id=obligation.tenant_id,
                    vendor_id=obligation.vendor_id,
                    entry_date=date.today(),
                    entry_type="RECEIVABLE_ADJUSTMENT",
                    ledger_bucket="RECEIVABLE",
                    reference_type="OBLIGATION_ADJUSTMENT",
                    reference_id=adj_obl.id,
                    trip_id=obligation.trip_id,
                    truck_id=obligation.truck_id,
                    credit_amount=amt,
                    description=f"Receivable credit adjustment on {obligation.obligation_code}: {cleaned_reason}",
                    created_by=actor_user_id,
                )
            else:
                post_vendor_ledger_entry(
                    db,
                    tenant_id=obligation.tenant_id,
                    vendor_id=obligation.vendor_id,
                    entry_date=date.today(),
                    entry_type="PAYABLE_ADJUSTMENT",
                    ledger_bucket="PAYABLE",
                    reference_type="OBLIGATION_ADJUSTMENT",
                    reference_id=adj_obl.id,
                    trip_id=obligation.trip_id,
                    truck_id=obligation.truck_id,
                    debit_amount=amt,
                    description=f"Payable waiver/reduction on {obligation.obligation_code}: {cleaned_reason}",
                    created_by=actor_user_id,
                )

        record_audit_log(
            db,
            tenant_id=obligation.tenant_id,
            actor_user_id=actor_user_id,
            actor_role=actor_roles,
            action="OBLIGATION_ADJUSTMENT",
            entity_type="FINANCIAL_OBLIGATION",
            entity_id=obligation.id,
            old_values={"outstanding_amount": str(old_out)},
            new_values={"outstanding_amount": str(obligation.outstanding_amount), "credit_amount": str(amt)},
            reason=cleaned_reason,
        )
        db.flush()
        return adj_obl

    existing_adjs = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == obligation.tenant_id,
            FinancialObligation.adjusted_from_obligation_id == obligation.id,
        )
    ).all()
    adj_obl = FinancialObligation(
        tenant_id=obligation.tenant_id,
        obligation_code=next_code(db, FinancialObligation, obligation.tenant_id, "ADJ"),
        queue_type=obligation.queue_type,
        obligation_type=f"ADDITIONAL_ADJUSTMENT_{len(existing_adjs) + 1}",
        direction=obligation.direction,
        party_type=obligation.party_type,
        party_id=obligation.party_id,
        source_entity_type="OBLIGATION_ADJUSTMENT",
        source_entity_id=f"{obligation.id}:{len(existing_adjs) + 1}",
        trip_id=obligation.trip_id,
        truck_id=obligation.truck_id,
        vendor_id=obligation.vendor_id,
        customer_id=obligation.customer_id,
        team_id=obligation.team_id,
        amount_due=amt,
        amount_settled=Decimal("0.00"),
        outstanding_amount=amt,
        due_date=date.today(),
        status="OPEN",
        verification_status="VERIFIED",
        adjusted_from_obligation_id=obligation.id,
        source_snapshot_json={
            "adjustment_type": adj_mode,
            "target_obligation_code": obligation.obligation_code,
            "reason": cleaned_reason,
        },
    )
    db.add(adj_obl)
    db.flush()

    if obligation.vendor_id:
        is_recv = obligation.direction == "RECEIVABLE"
        post_vendor_ledger_entry(
            db,
            tenant_id=obligation.tenant_id,
            vendor_id=obligation.vendor_id,
            entry_date=date.today(),
            entry_type="RECEIVABLE_ADJUSTMENT" if is_recv else "PAYABLE_ADJUSTMENT",
            ledger_bucket="RECEIVABLE" if is_recv else "PAYABLE",
            reference_type="OBLIGATION_ADJUSTMENT",
            reference_id=adj_obl.id,
            trip_id=obligation.trip_id,
            truck_id=obligation.truck_id,
            debit_amount=amt if is_recv else Decimal("0.00"),
            credit_amount=amt if not is_recv else Decimal("0.00"),
            description=f"Additional {obligation.direction.lower()} adjustment on {obligation.obligation_code}: {cleaned_reason}",
            created_by=actor_user_id,
        )

    record_audit_log(
        db,
        tenant_id=obligation.tenant_id,
        actor_user_id=actor_user_id,
        actor_role=actor_roles,
        action="OBLIGATION_ADJUSTMENT",
        entity_type="FINANCIAL_OBLIGATION",
        entity_id=adj_obl.id,
        new_values={"parent_obligation_id": obligation.id, "amount": str(amt), "direction": obligation.direction},
        reason=cleaned_reason,
    )
    db.flush()
    return adj_obl


def _compute_ageing_buckets(obls: list[FinancialObligation], today: date) -> dict[str, float]:
    buckets = {"0_30": Decimal("0.00"), "31_60": Decimal("0.00"), "61_90": Decimal("0.00"), "90_plus": Decimal("0.00")}
    for o in obls:
        out = Decimal(o.outstanding_amount)
        if out <= Decimal("0.00") or o.status in ("REVERSED", "SETTLED", "EXCEPTION_APPROVED"):
            continue
        ref_date = o.due_date or o.created_at.date()
        age = max(0, (today - ref_date).days)
        if age <= 30:
            buckets["0_30"] += out
        elif age <= 60:
            buckets["31_60"] += out
        elif age <= 90:
            buckets["61_90"] += out
        else:
            buckets["90_plus"] += out
    return {k: float(q2(v)) for k, v in buckets.items()}


def build_vendor_consolidated_accounting(db: Session, *, tenant_id: str, vendor: Vendor) -> dict[str, Any]:
    """Compile separate gross receivable & payable ledgers, trip financial statements, vehicle & profit-share summaries, and payment allocations."""
    today = date.today()
    trucks = db.scalars(
        select(Truck).where(Truck.tenant_id == tenant_id, Truck.vendor_id == vendor.id).order_by(Truck.vehicle_number)
    ).all()
    truck_map = {t.id: t for t in trucks}

    trips = db.scalars(
        select(Trip).where(Trip.tenant_id == tenant_id, Trip.vendor_id == vendor.id).order_by(Trip.booking_date.desc(), Trip.created_at.desc())
    ).all()
    trip_map = {t.id: t for t in trips}

    obls = db.scalars(
        select(FinancialObligation)
        .where(
            FinancialObligation.tenant_id == tenant_id,
            FinancialObligation.vendor_id == vendor.id,
            FinancialObligation.status != "REVERSED",
        )
        .order_by(FinancialObligation.created_at.desc())
    ).all()
    obl_map = {o.id: o for o in obls}

    recv_obls = [o for o in obls if o.direction == "RECEIVABLE"]
    pay_obls = [o for o in obls if o.direction == "PAYABLE"]

    payments = db.scalars(
        select(Payment)
        .where(Payment.tenant_id == tenant_id, Payment.linked_vendor_id == vendor.id)
        .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    ).all()
    pay_ids = [p.id for p in payments]
    alloc_rows = (
        db.scalars(
            select(PaymentAllocation).where(PaymentAllocation.payment_id.in_(pay_ids))
        ).all()
        if pay_ids
        else []
    )
    allocs_by_pay: dict[str, list[PaymentAllocation]] = {}
    for a in alloc_rows:
        allocs_by_pay.setdefault(a.payment_id, []).append(a)

    unalloc_recv_adv = q2(
        sum(
            (
                Decimal(p.unallocated_amount)
                for p in payments
                if p.direction == "RECEIVABLE" and p.status not in ("REVERSED", "CANCELLED", "DRAFT")
            ),
            Decimal("0.00"),
        )
    )
    unalloc_pay_adv = q2(
        sum(
            (
                Decimal(p.unallocated_amount)
                for p in payments
                if p.direction == "PAYABLE" and p.status not in ("REVERSED", "CANCELLED", "DRAFT")
            ),
            Decimal("0.00"),
        )
    )

    gross_recv_billed = q2(sum((Decimal(o.amount_due) for o in recv_obls), Decimal("0.00")))
    gross_recv_settled = q2(sum((Decimal(o.amount_settled) for o in recv_obls), Decimal("0.00")))
    gross_recv_out = q2(sum((Decimal(o.outstanding_amount) for o in recv_obls), Decimal("0.00")))

    gross_pay_billed = q2(sum((Decimal(o.amount_due) for o in pay_obls), Decimal("0.00")))
    gross_pay_settled = q2(sum((Decimal(o.amount_settled) for o in pay_obls), Decimal("0.00")))
    gross_pay_out = q2(sum((Decimal(o.outstanding_amount) for o in pay_obls), Decimal("0.00")))

    # Separate Receivable Ledger & Payable Ledger
    ledger_rows = db.scalars(
        select(VendorLedger)
        .where(VendorLedger.tenant_id == tenant_id, VendorLedger.vendor_id == vendor.id)
        .order_by(VendorLedger.entry_date.asc(), VendorLedger.created_at.asc())
    ).all()

    receivable_ledger: list[dict[str, Any]] = []
    payable_ledger: list[dict[str, Any]] = []
    recv_bal = Decimal("0.00")
    pay_bal = Decimal(vendor.opening_balance)

    for le in ledger_rows:
        bucket = (le.ledger_bucket or "PAYABLE").upper()
        base_item = {
            "id": le.id,
            "entry_date": le.entry_date.isoformat(),
            "entry_type": le.entry_type,
            "ledger_bucket": bucket,
            "reference_type": le.reference_type,
            "reference_id": le.reference_id,
            "trip_id": le.trip_id,
            "trip_code": trip_map[le.trip_id].trip_code if le.trip_id and le.trip_id in trip_map else None,
            "truck_id": le.truck_id,
            "vehicle_number": truck_map[le.truck_id].vehicle_number if le.truck_id and le.truck_id in truck_map else None,
            "debit_amount": float(le.debit_amount),
            "credit_amount": float(le.credit_amount),
            "description": le.description,
        }
        if bucket == "RECEIVABLE":
            recv_bal = q2(recv_bal + Decimal(le.debit_amount) - Decimal(le.credit_amount))
            receivable_ledger.append({**base_item, "bucket_running_balance": float(recv_bal)})
        else:
            pay_bal = q2(pay_bal + Decimal(le.credit_amount) - Decimal(le.debit_amount))
            payable_ledger.append({**base_item, "bucket_running_balance": float(pay_bal)})

    # Trip-wise Financial Statements
    expenses_all = db.scalars(
        select(TripExpense).where(TripExpense.tenant_id == tenant_id, TripExpense.vendor_id == vendor.id)
    ).all()
    trip_statements: list[dict[str, Any]] = []
    for tr in trips:
        tr_obls = [o for o in obls if o.trip_id == tr.id]
        tr_recv = [o for o in tr_obls if o.direction == "RECEIVABLE"]
        tr_pay = [o for o in tr_obls if o.direction == "PAYABLE"]
        snap = tr.commercial_snapshot_json or {}

        rental_due = q2(sum((Decimal(o.amount_due) for o in tr_recv if o.obligation_type == "VEHICLE_RENTAL"), Decimal("0.00")))
        profit_due = q2(sum((Decimal(o.amount_due) for o in tr_recv if o.obligation_type == "PROFIT_SHARE"), Decimal("0.00")))
        comp_rec_due = q2(sum((Decimal(o.amount_due) for o in tr_recv if o.obligation_type == "VENDOR_RECOVERY"), Decimal("0.00")))
        other_chg_due = q2(sum((Decimal(o.amount_due) for o in tr_recv if o.obligation_type == "OTHER_VENDOR_CHARGE"), Decimal("0.00")))

        vnd_exp_due = q2(sum((Decimal(o.amount_due) for o in tr_pay if o.obligation_type == "VENDOR_TRIP_EXPENSE"), Decimal("0.00")))
        contractual_due = q2(sum((Decimal(o.amount_due) for o in tr_pay if o.obligation_type == "CONTRACTUAL_OBLIGATION"), Decimal("0.00")))

        tr_exps = [e for e in expenses_all if e.trip_id == tr.id]
        trip_statements.append(
            {
                "trip_id": tr.id,
                "trip_code": tr.trip_code,
                "booking_date": tr.booking_date.isoformat(),
                "truck_id": tr.truck_id,
                "vehicle_number": truck_map[tr.truck_id].vehicle_number if tr.truck_id in truck_map else "",
                "origin_location": tr.origin_location,
                "destination_location": tr.destination_location,
                "operational_status": tr.operational_status,
                "verification_status": tr.verification_status,
                "financial_status": tr.financial_status,
                "contract_code": snap.get("contract_code"),
                "contract_version_no": tr.contract_version_no or snap.get("contract_version_no"),
                "is_overridden": bool(snap.get("is_overridden")),
                "override_reason": tr.commercial_override_reason,
                "snapshot_vehicle_rental": float(q2(snap.get("vehicle_rental_amount", 0) or 0)),
                "snapshot_profit_share": float(q2(snap.get("fixed_profit_share_amt", 0) or 0)),
                "vendor_owes_bin": {
                    "vehicle_rental": float(rental_due),
                    "fixed_profit_share": float(profit_due),
                    "company_recoverable_expenses": float(comp_rec_due),
                    "other_charges": float(other_chg_due),
                    "gross_billed": float(q2(sum((Decimal(o.amount_due) for o in tr_recv), Decimal("0.00")))),
                    "settled": float(q2(sum((Decimal(o.amount_settled) for o in tr_recv), Decimal("0.00")))),
                    "outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in tr_recv), Decimal("0.00")))),
                },
                "bin_owes_vendor": {
                    "vendor_recoverable_expenses": float(vnd_exp_due),
                    "contractual_obligations": float(contractual_due),
                    "gross_billed": float(q2(sum((Decimal(o.amount_due) for o in tr_pay), Decimal("0.00")))),
                    "settled": float(q2(sum((Decimal(o.amount_settled) for o in tr_pay), Decimal("0.00")))),
                    "outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in tr_pay), Decimal("0.00")))),
                },
                "expense_count": len(tr_exps),
                "verified_obligation_count": sum(1 for o in tr_obls if o.verification_status == "VERIFIED"),
            }
        )

    # Vehicle-wise Rental Summary + Daily Rental Calculations
    daily_calcs = db.scalars(
        select(DailyRentalCalculation).where(
            DailyRentalCalculation.tenant_id == tenant_id,
            DailyRentalCalculation.vendor_id == vendor.id,
        )
    ).all()
    vehicle_rental_summary: list[dict[str, Any]] = []
    for t in trucks:
        t_trips = [tr for tr in trips if tr.truck_id == t.id]
        t_recv = [o for o in recv_obls if o.truck_id == t.id]
        t_pay = [o for o in pay_obls if o.truck_id == t.id]
        t_trip_rental = sum((Decimal(o.amount_due) for o in t_recv if o.obligation_type == "VEHICLE_RENTAL"), Decimal("0.00"))
        t_profit_share = sum((Decimal(o.amount_due) for o in t_recv if o.obligation_type == "PROFIT_SHARE"), Decimal("0.00"))
        t_daily_rental = sum((Decimal(dc.net_vendor_payable) for dc in daily_calcs if dc.truck_id == t.id), Decimal("0.00"))
        vehicle_rental_summary.append(
            {
                "truck_id": t.id,
                "vehicle_number": t.vehicle_number,
                "vehicle_type": t.vehicle_type,
                "trip_count": len(t_trips),
                "trip_rental_billed": float(q2(t_trip_rental)),
                "fixed_profit_share_billed": float(q2(t_profit_share)),
                "attendance_daily_rental_accrued": float(q2(t_daily_rental)),
                "gross_receivable_outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in t_recv), Decimal("0.00")))),
                "gross_payable_outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in t_pay), Decimal("0.00")))),
            }
        )

    # Fixed Profit-Sharing Summary per Contract Version
    profit_by_contract: dict[tuple[str, int], dict[str, Any]] = {}
    for st in trip_statements:
        code = st["contract_code"] or "UNASSIGNED"
        ver = int(st["contract_version_no"] or 0)
        key = (code, ver)
        row = profit_by_contract.setdefault(
            key,
            {
                "contract_code": code,
                "contract_version_no": ver,
                "trip_count": 0,
                "snapshot_profit_share_total": 0.0,
                "billed_profit_share": 0.0,
            },
        )
        row["trip_count"] += 1
        row["snapshot_profit_share_total"] = float(
            q2(Decimal(str(row["snapshot_profit_share_total"])) + Decimal(str(st["snapshot_profit_share"])))
        )
        row["billed_profit_share"] = float(
            q2(Decimal(str(row["billed_profit_share"])) + Decimal(str(st["vendor_owes_bin"]["fixed_profit_share"])))
        )

    profit_obls = [o for o in recv_obls if o.obligation_type == "PROFIT_SHARE"]
    profit_sharing_summary = {
        "total_billed": float(q2(sum((Decimal(o.amount_due) for o in profit_obls), Decimal("0.00")))),
        "total_collected": float(q2(sum((Decimal(o.amount_settled) for o in profit_obls), Decimal("0.00")))),
        "total_outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in profit_obls), Decimal("0.00")))),
        "by_contract": list(profit_by_contract.values()),
    }

    # Payment & Allocation History
    payment_history: list[dict[str, Any]] = []
    for p in payments:
        p_allocs = allocs_by_pay.get(p.id, [])
        payment_history.append(
            {
                "id": p.id,
                "payment_code": p.payment_code,
                "direction": p.direction,
                "classification_type": p.classification_type,
                "payment_date": p.payment_date.isoformat(),
                "amount": float(p.amount),
                "allocated_amount": float(p.allocated_amount),
                "unallocated_amount": float(p.unallocated_amount),
                "is_advance": p.is_advance,
                "utr_number": p.utr_number,
                "status": p.status,
                "reversal_of_payment_id": p.reversal_of_payment_id,
                "allocations": [
                    {
                        "id": a.id,
                        "obligation_id": a.obligation_id,
                        "obligation_code": obl_map[a.obligation_id].obligation_code if a.obligation_id in obl_map else a.obligation_id,
                        "obligation_type": obl_map[a.obligation_id].obligation_type if a.obligation_id in obl_map else "",
                        "trip_code": (
                            trip_map[obl_map[a.obligation_id].trip_id].trip_code
                            if a.obligation_id in obl_map
                            and obl_map[a.obligation_id].trip_id
                            and obl_map[a.obligation_id].trip_id in trip_map
                            else None
                        ),
                        "allocated_amount": float(a.allocated_amount),
                        "allocation_date": a.allocation_date.isoformat(),
                        "is_reversed": a.is_reversed,
                        "reversal_reason": a.reversal_reason,
                    }
                    for a in p_allocs
                ],
            }
        )

    return {
        "vendor": {
            "id": vendor.id,
            "vendor_code": vendor.vendor_code,
            "business_name": vendor.business_name,
            "opening_balance": float(vendor.opening_balance),
            "tds_rate_pct": float(vendor.tds_rate_pct),
        },
        "gross_summary": {
            "gross_receivable_billed": float(gross_recv_billed),
            "gross_receivable_collected": float(gross_recv_settled),
            "gross_receivable_outstanding": float(gross_recv_out),
            "unallocated_vendor_receipt_advances": float(unalloc_recv_adv),
            "gross_payable_billed": float(gross_pay_billed),
            "gross_payable_paid": float(gross_pay_settled),
            "gross_payable_outstanding": float(gross_pay_out),
            "unallocated_vendor_payout_advances": float(unalloc_pay_adv),
            "net_memorandum_position": float(q2(gross_pay_out - gross_recv_out)),
            "receivables_ageing": _compute_ageing_buckets(recv_obls, today),
            "payables_ageing": _compute_ageing_buckets(pay_obls, today),
        },
        "trip_statements": trip_statements,
        "receivable_ledger": receivable_ledger,
        "payable_ledger": payable_ledger,
        "vehicle_rental_summary": vehicle_rental_summary,
        "profit_sharing_summary": profit_sharing_summary,
        "payment_allocation_history": payment_history,
        "obligations": [
            {
                "id": o.id,
                "obligation_code": o.obligation_code,
                "direction": o.direction,
                "queue_type": o.queue_type,
                "obligation_type": o.obligation_type,
                "trip_id": o.trip_id,
                "trip_code": trip_map[o.trip_id].trip_code if o.trip_id and o.trip_id in trip_map else None,
                "vehicle_number": truck_map[o.truck_id].vehicle_number if o.truck_id and o.truck_id in truck_map else None,
                "amount_due": float(o.amount_due),
                "amount_settled": float(o.amount_settled),
                "outstanding_amount": float(o.outstanding_amount),
                "due_date": o.due_date.isoformat() if o.due_date else None,
                "status": o.status,
                "verification_status": o.verification_status,
                "adjusted_from_obligation_id": o.adjusted_from_obligation_id,
            }
            for o in obls
        ],
    }
