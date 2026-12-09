from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.finance import (
    PeriodLock,
    TripExpense,
    VendorLedger,
    VendorSettlement,
    VendorSettlementLine,
)
from app.models.fleet import (
    Attendance,
    DailyRentalCalculation,
    Truck,
    TruckContract,
    Vendor,
    VendorDebitNote,
)
from app.models.ops import AuditLog
from app.models.trip import Trip
from app.services.config_service import get_effective_config

CENT = Decimal("0.01")


def q2(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class SubPeriodPayout:
    contract_id: str
    contract_code: str
    version_no: int
    period_start: date
    period_end: date
    active_days: int
    present_working_days: int
    present_idle_days: int
    absent_days: int
    maintenance_days: int
    breakdown_days: int
    standby_days: int
    missing_attendance_days: int
    billable_days: Decimal
    base_rental_amt: Decimal
    absent_penalty_amt: Decimal
    maintenance_penalty_amt: Decimal
    breakdown_penalty_amt: Decimal
    actual_km: Decimal
    included_km: Decimal
    extra_km: Decimal
    extra_km_amt: Decimal
    snapshot: dict


def _calculate_idle_billable(contract: TruckContract, idle_days: int) -> Decimal:
    if idle_days <= 0:
        return Decimal("0.00")
    if contract.idle_treatment == "BILLABLE_FULL":
        return Decimal(idle_days)
    if contract.idle_treatment == "BILLABLE_PARTIAL":
        return q2(Decimal(idle_days) * (Decimal(contract.idle_billable_pct) / Decimal("100")))
    if contract.idle_treatment == "FREE_DAYS_THEN_NON_BILLABLE":
        return Decimal(min(idle_days, contract.free_idle_days_per_month))
    return Decimal("0.00")


def _calculate_absent_penalty(contract: TruckContract, absent_days: int) -> tuple[Decimal, Decimal]:
    """Returns (absent_billable_days, penalty_amount)."""
    if absent_days <= 0:
        return Decimal("0.00"), Decimal("0.00")
    if contract.absent_treatment == "NO_DEDUCTION":
        return Decimal(absent_days), Decimal("0.00")
    if contract.absent_treatment == "FIXED_PENALTY_PER_DAY":
        return Decimal("0.00"), q2(Decimal(absent_days) * Decimal(contract.absent_penalty_amount))
    if contract.absent_treatment == "MULTIPLIER_PENALTY":
        daily_rate = _contract_daily_rate(contract)
        penalty = q2(Decimal(absent_days) * daily_rate * max(Decimal("0"), Decimal(contract.absent_penalty_multiplier) - Decimal("1")))
        return Decimal("0.00"), penalty
    return Decimal("0.00"), Decimal("0.00")


def _contract_daily_rate(contract: TruckContract) -> Decimal:
    if contract.rental_model == "DAILY_RATE" and Decimal(contract.daily_rent) > Decimal("0.00"):
        return q2(Decimal(contract.daily_rent))
    period = Decimal(contract.contract_period_days or 30)
    return q2(Decimal(contract.monthly_rent) / period)


def _calculate_status_penalty(treatment: str, fixed_amt: Decimal, billable_flag: bool, days: int, daily_rate: Decimal) -> tuple[Decimal, Decimal]:
    if days <= 0:
        return Decimal("0.00"), Decimal("0.00")
    if billable_flag or treatment == "BILLABLE_FULL" or treatment == "NO_DEDUCTION":
        return Decimal(days), Decimal("0.00")
    if treatment == "FIXED_PENALTY_PER_DAY":
        return Decimal("0.00"), q2(Decimal(days) * Decimal(fixed_amt))
    return Decimal("0.00"), Decimal("0.00")


def _working_statuses_from_config(db: Session, tenant_id: str, as_of: datetime | None = None) -> set[str]:
    cfg, _ = get_effective_config(
        db,
        tenant_id=tenant_id,
        config_group="ATTENDANCE_POLICY",
        config_key="attendance_statuses",
        as_of=as_of,
    )
    items = cfg.get("items", [])
    working = {item["code"] for item in items if item.get("counts_as_working")}
    return working or {"PRESENT_WORKING", "UNDER_LOADING", "IN_TRANSIT", "UNDER_UNLOADING"}


def find_contract_for_date(db: Session, *, tenant_id: str, truck_id: str, target_date: date) -> TruckContract | None:
    contracts = db.scalars(
        select(TruckContract)
        .where(
            TruckContract.tenant_id == tenant_id,
            TruckContract.truck_id == truck_id,
            TruckContract.status.in_(["ACTIVE", "SUPERSEDED"]),
            TruckContract.effective_from <= target_date,
        )
        .order_by(TruckContract.effective_from.desc(), TruckContract.version_no.desc())
    ).all()
    for c in contracts:
        if c.effective_to is None or c.effective_to >= target_date:
            return c
    return None


def compute_and_upsert_daily_rental(
    db: Session,
    *,
    tenant_id: str,
    attendance: Attendance,
    truck: Truck,
    actor_user_id: str,
) -> DailyRentalCalculation | None:
    contract = find_contract_for_date(
        db,
        tenant_id=tenant_id,
        truck_id=truck.id,
        target_date=attendance.attendance_date,
    )
    if not contract:
        return None

    daily_rate = _contract_daily_rate(contract)
    working_statuses = _working_statuses_from_config(
        db,
        tenant_id,
        as_of=datetime.combine(attendance.attendance_date, datetime.min.time(), tzinfo=timezone.utc),
    )

    status = attendance.status
    actual_working_rental = Decimal("0.00")
    idle_rental = Decimal("0.00")
    absent_deduction = Decimal("0.00")
    maintenance_deduction = Decimal("0.00")
    breakdown_deduction = Decimal("0.00")
    operational_loss = Decimal("0.00")
    debit_reason_type: str | None = None
    debit_amt = Decimal("0.00")

    if status in working_statuses:
        actual_working_rental = daily_rate
    elif status == "PRESENT_IDLE":
        idle_billable = _calculate_idle_billable(contract, 1)
        idle_rental = q2(daily_rate * idle_billable)
        operational_loss = idle_rental
    elif status == "STANDBY":
        idle_rental = daily_rate if contract.standby_billable else Decimal("0.00")
    elif status == "ABSENT":
        abs_billable, abs_pen = _calculate_absent_penalty(contract, 1)
        if abs_billable > 0:
            actual_working_rental = q2(daily_rate * abs_billable)
        else:
            absent_deduction = q2(daily_rate + abs_pen)
            debit_reason_type = "ABSENT"
            debit_amt = absent_deduction
    elif status == "MAINTENANCE":
        m_billable, m_pen = _calculate_status_penalty(
            contract.maintenance_treatment,
            Decimal(contract.maintenance_penalty_amount),
            contract.maintenance_billable,
            1,
            daily_rate,
        )
        if m_billable > 0:
            actual_working_rental = q2(daily_rate * m_billable)
        else:
            maintenance_deduction = q2(daily_rate + m_pen)
            debit_reason_type = "MAINTENANCE"
            debit_amt = maintenance_deduction
    elif status == "BREAKDOWN":
        b_billable, b_pen = _calculate_status_penalty(
            contract.breakdown_treatment,
            Decimal(contract.breakdown_penalty_amount),
            contract.breakdown_billable,
            1,
            daily_rate,
        )
        if b_billable > 0:
            actual_working_rental = q2(daily_rate * b_billable)
        else:
            breakdown_deduction = q2(daily_rate + b_pen)
            debit_reason_type = "BREAKDOWN"
            debit_amt = breakdown_deduction

    net_vendor_payable = q2(
        actual_working_rental
        + idle_rental
        - max(Decimal("0.00"), absent_deduction - daily_rate)
        - max(Decimal("0.00"), maintenance_deduction - daily_rate)
        - max(Decimal("0.00"), breakdown_deduction - daily_rate)
    )
    if status in ("ABSENT", "MAINTENANCE", "BREAKDOWN") and (absent_deduction + maintenance_deduction + breakdown_deduction) > Decimal("0.00"):
        extra_pen = (absent_deduction + maintenance_deduction + breakdown_deduction) - daily_rate
        net_vendor_payable = q2(-extra_pen) if extra_pen > 0 else Decimal("0.00")

    debit_note_id: str | None = None
    if debit_reason_type and debit_amt > Decimal("0.00"):
        existing_dn = db.scalar(
            select(VendorDebitNote).where(
                VendorDebitNote.tenant_id == tenant_id,
                VendorDebitNote.truck_id == truck.id,
                VendorDebitNote.attendance_date == attendance.attendance_date,
                VendorDebitNote.reason_type == debit_reason_type,
            )
        )
        if existing_dn:
            existing_dn.amount = debit_amt
            existing_dn.contract_id = contract.id
            existing_dn.contract_version_no = contract.version_no
            existing_dn.team_id = attendance.team_id or truck.team_id
            existing_dn.responsible_employee_id = attendance.assigned_employee_id or truck.assigned_employee_id
            existing_dn.last_modified_by = actor_user_id
            debit_note_id = existing_dn.id
        else:
            dn_count = db.scalar(select(func.count()).select_from(VendorDebitNote).where(VendorDebitNote.tenant_id == tenant_id)) or 0
            dn = VendorDebitNote(
                tenant_id=tenant_id,
                debit_note_code=f"VDN-{attendance.attendance_date.year}-{dn_count + 1:05d}",
                vendor_id=truck.vendor_id,
                truck_id=truck.id,
                team_id=attendance.team_id or truck.team_id,
                responsible_employee_id=attendance.assigned_employee_id or truck.assigned_employee_id,
                contract_id=contract.id,
                contract_version_no=contract.version_no,
                attendance_date=attendance.attendance_date,
                reason_type=debit_reason_type,
                amount=debit_amt,
                description=f"{truck.vehicle_number} {debit_reason_type} deduction on {attendance.attendance_date.isoformat()} ({contract.contract_code} v{contract.version_no})",
                status="OPEN",
                created_by=actor_user_id,
                last_modified_by=actor_user_id,
            )
            db.add(dn)
            db.flush()
            debit_note_id = dn.id
            db.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor_user_id=actor_user_id,
                    action="DEBIT_NOTE_CREATE",
                    entity_type="VENDOR_DEBIT_NOTE",
                    entity_id=dn.id,
                    new_values={"debit_note_code": dn.debit_note_code, "amount": str(debit_amt), "reason_type": debit_reason_type},
                )
            )

    snapshot = {
        "contract_code": contract.contract_code,
        "version_no": contract.version_no,
        "rental_model": contract.rental_model,
        "daily_rate": str(daily_rate),
        "idle_treatment": contract.idle_treatment,
        "absent_treatment": contract.absent_treatment,
        "maintenance_treatment": contract.maintenance_treatment,
        "breakdown_treatment": contract.breakdown_treatment,
    }

    existing_calc = db.scalar(
        select(DailyRentalCalculation).where(
            DailyRentalCalculation.tenant_id == tenant_id,
            DailyRentalCalculation.truck_id == truck.id,
            DailyRentalCalculation.attendance_date == attendance.attendance_date,
        )
    )
    if existing_calc:
        existing_calc.attendance_id = attendance.id
        existing_calc.team_id = attendance.team_id or truck.team_id
        existing_calc.responsible_employee_id = attendance.assigned_employee_id or truck.assigned_employee_id
        existing_calc.contract_id = contract.id
        existing_calc.contract_version_no = contract.version_no
        existing_calc.attendance_status = status
        existing_calc.contractual_daily_rental = daily_rate
        existing_calc.actual_working_rental = actual_working_rental
        existing_calc.idle_rental = idle_rental
        existing_calc.absent_deduction = absent_deduction
        existing_calc.maintenance_deduction = maintenance_deduction
        existing_calc.breakdown_deduction = breakdown_deduction
        existing_calc.net_vendor_payable = net_vendor_payable
        existing_calc.operational_loss = operational_loss
        existing_calc.debit_note_id = debit_note_id
        existing_calc.calculation_snapshot_json = snapshot
        existing_calc.last_modified_by = actor_user_id
        db.flush()
        return existing_calc

    calc = DailyRentalCalculation(
        tenant_id=tenant_id,
        attendance_date=attendance.attendance_date,
        attendance_id=attendance.id,
        truck_id=truck.id,
        vendor_id=truck.vendor_id,
        team_id=attendance.team_id or truck.team_id,
        responsible_employee_id=attendance.assigned_employee_id or truck.assigned_employee_id,
        contract_id=contract.id,
        contract_version_no=contract.version_no,
        attendance_status=status,
        contractual_daily_rental=daily_rate,
        actual_working_rental=actual_working_rental,
        idle_rental=idle_rental,
        absent_deduction=absent_deduction,
        maintenance_deduction=maintenance_deduction,
        breakdown_deduction=breakdown_deduction,
        net_vendor_payable=net_vendor_payable,
        operational_loss=operational_loss,
        debit_note_id=debit_note_id,
        calculation_snapshot_json=snapshot,
        created_by=actor_user_id,
        last_modified_by=actor_user_id,
    )
    db.add(calc)
    db.flush()
    return calc


def calculate_truck_monthly_payout(
    db: Session,
    *,
    tenant_id: str,
    truck: Truck,
    year: int,
    month: int,
) -> list[SubPeriodPayout]:
    last_day = monthrange(year, month)[1]
    month_start = date(year, month, 1)
    month_end = date(year, month, last_day)

    active_start = max(month_start, truck.joining_date)
    active_end = min(month_end, truck.exit_date) if truck.exit_date else month_end
    if active_start > active_end:
        return []

    working_statuses = _working_statuses_from_config(
        db,
        tenant_id,
        as_of=datetime.combine(month_end, datetime.min.time(), tzinfo=timezone.utc),
    )

    contracts = db.scalars(
        select(TruckContract)
        .where(
            TruckContract.tenant_id == tenant_id,
            TruckContract.truck_id == truck.id,
            TruckContract.status.in_(["ACTIVE", "SUPERSEDED"]),
            TruckContract.effective_from <= active_end,
        )
        .order_by(TruckContract.effective_from.asc(), TruckContract.version_no.asc())
    ).all()

    att_rows = db.scalars(
        select(Attendance).where(
            Attendance.tenant_id == tenant_id,
            Attendance.truck_id == truck.id,
            Attendance.attendance_date >= active_start,
            Attendance.attendance_date <= active_end,
        )
    ).all()
    att_by_date = {row.attendance_date: row for row in att_rows}

    results: list[SubPeriodPayout] = []
    for contract in contracts:
        c_end = contract.effective_to or active_end
        sub_start = max(active_start, contract.effective_from)
        sub_end = min(active_end, c_end)
        if sub_start > sub_end:
            continue

        active_days = (sub_end - sub_start).days + 1
        counts = {
            "PRESENT_WORKING": 0,
            "PRESENT_IDLE": 0,
            "ABSENT": 0,
            "MAINTENANCE": 0,
            "BREAKDOWN": 0,
            "STANDBY": 0,
        }
        missing = 0
        actual_km = Decimal("0.00")

        for offset in range(active_days):
            d = date.fromordinal(sub_start.toordinal() + offset)
            rec = att_by_date.get(d)
            if rec is None:
                missing += 1
                continue
            bucket = "PRESENT_WORKING" if rec.status in working_statuses else rec.status
            counts[bucket] = counts.get(bucket, 0) + 1
            if rec.daily_km is not None:
                actual_km += Decimal(rec.daily_km)

        if actual_km == Decimal("0.00"):
            trips = db.scalars(
                select(Trip).where(
                    Trip.tenant_id == tenant_id,
                    Trip.truck_id == truck.id,
                    Trip.booking_date >= sub_start,
                    Trip.booking_date <= sub_end,
                    Trip.operational_status != "CANCELLED",
                )
            ).all()
            actual_km = sum((Decimal(t.total_km or 0) for t in trips), Decimal("0.00"))

        daily_rate = _contract_daily_rate(contract)
        idle_billable = _calculate_idle_billable(contract, counts["PRESENT_IDLE"])
        absent_billable, absent_penalty = _calculate_absent_penalty(contract, counts["ABSENT"])
        maint_billable, maint_penalty = _calculate_status_penalty(
            contract.maintenance_treatment,
            Decimal(contract.maintenance_penalty_amount),
            contract.maintenance_billable,
            counts["MAINTENANCE"],
            daily_rate,
        )
        break_billable, break_penalty = _calculate_status_penalty(
            contract.breakdown_treatment,
            Decimal(contract.breakdown_penalty_amount),
            contract.breakdown_billable,
            counts["BREAKDOWN"],
            daily_rate,
        )

        billable_days = Decimal(counts["PRESENT_WORKING"]) + idle_billable + absent_billable + maint_billable + break_billable
        if contract.standby_billable:
            billable_days += Decimal(counts["STANDBY"])
        billable_days = q2(billable_days)

        period_days = Decimal(contract.contract_period_days)
        if contract.rental_model == "FIXED_MONTHLY":
            base_rent = q2(Decimal(contract.monthly_rent))
        elif contract.rental_model == "DAILY_RATE":
            base_rent = q2(Decimal(contract.daily_rent) * billable_days)
        elif contract.rental_model == "HYBRID_MIN_GUARANTEE":
            base_rent = q2(max(Decimal(contract.monthly_rent), Decimal(contract.daily_rent) * billable_days))
        elif contract.rental_model == "TRIP_BASED":
            trip_count = db.scalars(
                select(Trip).where(
                    Trip.tenant_id == tenant_id,
                    Trip.truck_id == truck.id,
                    Trip.booking_date >= sub_start,
                    Trip.booking_date <= sub_end,
                    Trip.verification_status.in_(["APPROVED", "PARTIALLY_APPROVED"]),
                )
            ).all()
            base_rent = q2(Decimal(len(trip_count)) * Decimal(contract.daily_rent))
        else:
            base_rent = q2(Decimal(contract.monthly_rent) * (billable_days / period_days))

        if contract.prorate_included_km:
            effective_included_km = q2(Decimal(contract.included_km) * (Decimal(active_days) / period_days))
        else:
            effective_included_km = q2(Decimal(contract.included_km))

        extra_km = q2(max(Decimal("0.00"), actual_km - effective_included_km))
        extra_km_amt = q2(extra_km * Decimal(contract.extra_km_rate))

        snapshot = {
            "contract_code": contract.contract_code,
            "version_no": contract.version_no,
            "rental_model": contract.rental_model,
            "monthly_rent": str(contract.monthly_rent),
            "daily_rent": str(contract.daily_rent),
            "contract_period_days": contract.contract_period_days,
            "included_km": str(contract.included_km),
            "prorate_included_km": contract.prorate_included_km,
            "effective_included_km": str(effective_included_km),
            "extra_km_rate": str(contract.extra_km_rate),
            "idle_treatment": contract.idle_treatment,
            "idle_billable_pct": str(contract.idle_billable_pct),
            "absent_treatment": contract.absent_treatment,
            "maintenance_treatment": contract.maintenance_treatment,
            "breakdown_treatment": contract.breakdown_treatment,
            "active_days": active_days,
            "missing_attendance_days": missing,
        }

        results.append(
            SubPeriodPayout(
                contract_id=contract.id,
                contract_code=contract.contract_code,
                version_no=contract.version_no,
                period_start=sub_start,
                period_end=sub_end,
                active_days=active_days,
                present_working_days=counts["PRESENT_WORKING"],
                present_idle_days=counts["PRESENT_IDLE"],
                absent_days=counts["ABSENT"],
                maintenance_days=counts["MAINTENANCE"],
                breakdown_days=counts["BREAKDOWN"],
                standby_days=counts["STANDBY"],
                missing_attendance_days=missing,
                billable_days=billable_days,
                base_rental_amt=base_rent,
                absent_penalty_amt=absent_penalty,
                maintenance_penalty_amt=maint_penalty,
                breakdown_penalty_amt=break_penalty,
                actual_km=q2(actual_km),
                included_km=effective_included_km,
                extra_km=extra_km,
                extra_km_amt=extra_km_amt,
                snapshot=snapshot,
            )
        )

    return results


def generate_vendor_settlement_draft(
    db: Session,
    *,
    tenant_id: str,
    vendor: Vendor,
    year: int,
    month: int,
    generated_by: str,
    additions_amt: Decimal = Decimal("0.00"),
    advance_deduction_amt: Decimal = Decimal("0.00"),
    extra_penalty_amt: Decimal = Decimal("0.00"),
) -> VendorSettlement:
    period_lock = db.scalar(
        select(PeriodLock).where(
            PeriodLock.tenant_id == tenant_id,
            PeriodLock.billing_year == year,
            PeriodLock.billing_month == month,
            PeriodLock.is_locked.is_(True),
        )
    )
    if period_lock:
        raise ValueError(f"Period {year}-{month:02d} is locked. Authorized reopening is required.")

    existing = db.scalars(
        select(VendorSettlement)
        .where(
            VendorSettlement.tenant_id == tenant_id,
            VendorSettlement.vendor_id == vendor.id,
            VendorSettlement.billing_year == year,
            VendorSettlement.billing_month == month,
        )
        .order_by(VendorSettlement.version_no.desc())
    ).first()

    if existing and existing.is_locked:
        raise ValueError("Settlement for this vendor and month is locked. Reopen explicitly to create a new version.")

    version_no = (existing.version_no + 1) if existing else 1
    if existing and existing.status == "DRAFT":
        version_no = existing.version_no
        attached_exps = db.scalars(
            select(TripExpense).where(TripExpense.included_in_vendor_settlement_id == existing.id)
        ).all()
        for exp in attached_exps:
            exp.included_in_vendor_settlement_id = None
        db.delete(existing)
        db.flush()

    last_day = monthrange(year, month)[1]
    period_start = date(year, month, 1)
    period_end = date(year, month, last_day)

    fin_cfg, fin_cfg_id = get_effective_config(
        db,
        tenant_id=tenant_id,
        config_group="FINANCIAL_RULES",
        config_key="financial_defaults",
        as_of=datetime.combine(period_end, datetime.min.time(), tzinfo=timezone.utc),
    )

    settlement = VendorSettlement(
        tenant_id=tenant_id,
        settlement_code=f"SET-{year}-{month:02d}-{vendor.vendor_code}-V{version_no}",
        version_no=version_no,
        vendor_id=vendor.id,
        billing_year=year,
        billing_month=month,
        period_start=period_start,
        period_end=period_end,
        additions_amt=q2(additions_amt),
        advance_deduction_amt=q2(advance_deduction_amt),
        config_snapshot_json={"financial_config_id": fin_cfg_id, "financial_rules": fin_cfg},
        generated_by=generated_by,
        status="DRAFT",
    )
    db.add(settlement)
    db.flush()

    trucks = db.scalars(
        select(Truck).where(Truck.tenant_id == tenant_id, Truck.vendor_id == vendor.id)
    ).all()

    total_base_rent = Decimal("0.00")
    total_extra_km = Decimal("0.00")
    total_penalties = Decimal("0.00")

    for truck in trucks:
        payouts = calculate_truck_monthly_payout(db, tenant_id=tenant_id, truck=truck, year=year, month=month)
        for p in payouts:
            total_base_rent += p.base_rental_amt
            total_extra_km += p.extra_km_amt
            total_penalties += p.absent_penalty_amt + p.maintenance_penalty_amt + p.breakdown_penalty_amt

            db.add(
                VendorSettlementLine(
                    tenant_id=tenant_id,
                    settlement_id=settlement.id,
                    truck_id=truck.id,
                    contract_id=p.contract_id,
                    line_type="BASE_RENT",
                    description=f"{truck.vehicle_number} Base Rent ({p.period_start} to {p.period_end})",
                    present_working_days=p.present_working_days,
                    present_idle_days=p.present_idle_days,
                    absent_days=p.absent_days,
                    billable_days=p.billable_days,
                    actual_km=p.actual_km,
                    included_km=p.included_km,
                    extra_km=p.extra_km,
                    amount=p.base_rental_amt,
                    calculation_snapshot=p.snapshot,
                )
            )
            if p.extra_km_amt > Decimal("0.00"):
                db.add(
                    VendorSettlementLine(
                        tenant_id=tenant_id,
                        settlement_id=settlement.id,
                        truck_id=truck.id,
                        contract_id=p.contract_id,
                        line_type="EXTRA_KM",
                        description=f"{truck.vehicle_number} Extra KM ({p.extra_km} km)",
                        actual_km=p.actual_km,
                        included_km=p.included_km,
                        extra_km=p.extra_km,
                        amount=p.extra_km_amt,
                        calculation_snapshot=p.snapshot,
                    )
                )

    eligible_expenses = db.scalars(
        select(TripExpense).where(
            TripExpense.tenant_id == tenant_id,
            TripExpense.vendor_id == vendor.id,
            TripExpense.verification_status == "APPROVED",
            TripExpense.paid_by_type == "VENDOR",
            TripExpense.responsible_party.in_(["NINJACART", "COMPANY"]),
            TripExpense.included_in_vendor_settlement_id.is_(None),
            TripExpense.expense_date <= period_end,
        )
    ).all()

    total_approved_expenses = Decimal("0.00")
    for exp in eligible_expenses:
        amt = q2(exp.approved_amount if exp.approved_amount is not None else exp.amount)
        total_approved_expenses += amt
        exp.included_in_vendor_settlement_id = settlement.id
        db.add(
            VendorSettlementLine(
                tenant_id=tenant_id,
                settlement_id=settlement.id,
                truck_id=exp.truck_id,
                trip_id=exp.trip_id,
                trip_expense_id=exp.id,
                line_type="TRIP_EXPENSE",
                description=f"Expense {exp.expense_code}: {exp.description}",
                amount=amt,
                calculation_snapshot={"expense_code": exp.expense_code},
            )
        )

    last_ledger = db.scalar(
        select(VendorLedger)
        .where(
            VendorLedger.tenant_id == tenant_id,
            VendorLedger.vendor_id == vendor.id,
            VendorLedger.entry_date < period_start,
        )
        .order_by(VendorLedger.entry_date.desc(), VendorLedger.created_at.desc())
    )
    previous_dues = q2(last_ledger.running_balance if last_ledger else vendor.opening_balance)

    total_penalties_all = q2(total_penalties + Decimal(extra_penalty_amt))
    gross_taxable = q2(total_base_rent + total_extra_km)
    tds_rate = Decimal(vendor.tds_rate_pct) if vendor.tds_rate_pct is not None else Decimal(str(fin_cfg.get("default_tds_rate_pct", 1.0)))
    tds_amt = q2(gross_taxable * (tds_rate / Decimal("100")))

    net_payable = q2(
        total_base_rent
        + total_extra_km
        + total_approved_expenses
        + previous_dues
        + q2(additions_amt)
        - q2(advance_deduction_amt)
        - total_penalties_all
        - tds_amt
    )

    settlement.base_rental_amt = q2(total_base_rent)
    settlement.extra_km_amt = q2(total_extra_km)
    settlement.approved_expenses_amt = q2(total_approved_expenses)
    settlement.previous_dues_amt = previous_dues
    settlement.penalty_deduction_amt = total_penalties_all
    settlement.tds_deduction_amt = tds_amt
    settlement.net_payable_amt = net_payable

    db.flush()
    return settlement


def compute_vehicle_profitability(
    db: Session,
    *,
    tenant_id: str,
    truck: Truck,
    year: int,
    month: int,
) -> dict:
    last_day = monthrange(year, month)[1]
    period_start = date(year, month, 1)
    period_end = date(year, month, last_day)

    payouts = calculate_truck_monthly_payout(db, tenant_id=tenant_id, truck=truck, year=year, month=month)
    base_rent = sum((p.base_rental_amt for p in payouts), Decimal("0.00"))
    extra_km_cost = sum((p.extra_km_amt for p in payouts), Decimal("0.00"))
    penalties = sum((p.absent_penalty_amt + p.maintenance_penalty_amt + p.breakdown_penalty_amt for p in payouts), Decimal("0.00"))
    working_days = sum(p.present_working_days for p in payouts)
    idle_days = sum(p.present_idle_days for p in payouts)
    absent_days = sum(p.absent_days for p in payouts)
    active_days = sum(p.active_days for p in payouts) or 1
    actual_km = sum((p.actual_km for p in payouts), Decimal("0.00"))

    trips = db.scalars(
        select(Trip).where(
            Trip.tenant_id == tenant_id,
            Trip.truck_id == truck.id,
            Trip.booking_date >= period_start,
            Trip.booking_date <= period_end,
            Trip.operational_status != "CANCELLED",
        )
    ).all()
    trip_ids = [t.id for t in trips]

    revenue = sum((Decimal(t.expected_revenue_amt) for t in trips), Decimal("0.00"))
    empty_km = sum((Decimal(t.empty_running_km) for t in trips), Decimal("0.00"))

    expense_filter = (
        or_(TripExpense.truck_id == truck.id, TripExpense.trip_id.in_(trip_ids))
        if trip_ids
        else (TripExpense.truck_id == truck.id)
    )
    expenses = db.scalars(
        select(TripExpense).where(
            TripExpense.tenant_id == tenant_id,
            TripExpense.verification_status == "APPROVED",
            TripExpense.responsible_party.in_(["NINJACART", "COMPANY"]),
            expense_filter,
            TripExpense.expense_date >= period_start,
            TripExpense.expense_date <= period_end,
        )
    ).all()
    trip_expense_cost = sum(
        (Decimal(e.approved_amount if e.approved_amount is not None else e.amount) for e in expenses),
        Decimal("0.00"),
    )

    total_cost = q2(base_rent + extra_km_cost - penalties + trip_expense_cost)
    contribution = q2(revenue - total_cost)
    utilisation_pct = q2((Decimal(working_days) / Decimal(active_days)) * Decimal("100"))
    cost_per_km = q2(total_cost / actual_km) if actual_km > 0 else Decimal("0.00")
    revenue_per_km = q2(revenue / actual_km) if actual_km > 0 else Decimal("0.00")
    empty_km_pct = q2((empty_km / actual_km) * Decimal("100")) if actual_km > 0 else Decimal("0.00")

    daily_rent_avg = q2(base_rent / Decimal(active_days))
    idle_cost = q2(daily_rent_avg * Decimal(idle_days))

    return {
        "truck_id": truck.id,
        "vehicle_number": truck.vehicle_number,
        "year": year,
        "month": month,
        "working_days": working_days,
        "idle_days": idle_days,
        "absent_days": absent_days,
        "utilisation_pct": float(utilisation_pct),
        "actual_km": float(q2(actual_km)),
        "empty_running_km": float(q2(empty_km)),
        "empty_running_pct": float(empty_km_pct),
        "revenue": float(q2(revenue)),
        "base_rent": float(q2(base_rent)),
        "extra_km_cost": float(q2(extra_km_cost)),
        "trip_expenses": float(q2(trip_expense_cost)),
        "total_cost": float(total_cost),
        "contribution": float(contribution),
        "revenue_per_km": float(revenue_per_km),
        "cost_per_km": float(cost_per_km),
        "idle_cost": float(idle_cost),
        "trip_count": len(trips),
    }
