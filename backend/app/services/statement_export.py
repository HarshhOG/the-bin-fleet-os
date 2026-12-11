from datetime import date, datetime, time, timezone
from decimal import Decimal
import io
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.finance import (
    FinancialObligation,
    VendorLedger,
    VendorStatement,
)
from app.models.fleet import Truck, Vendor, VendorDebitNote
from app.models.trip import Trip
from app.services.calculation_engine import q2
from app.services.workflow_engine import next_code


def _build_trip_breakdowns(
    obls: list[FinancialObligation],
    trip_map: dict[str, Trip],
    truck_map: dict[str, str],
) -> list[dict]:
    by_trip: dict[str, list[FinancialObligation]] = {}
    for o in obls:
        if o.trip_id:
            by_trip.setdefault(o.trip_id, []).append(o)

    rows: list[dict] = []
    for trip_id, t_obls in by_trip.items():
        tr = trip_map.get(trip_id)
        if not tr:
            continue
        recv_obls = [o for o in t_obls if o.direction == "RECEIVABLE"]
        pay_obls = [o for o in t_obls if o.direction == "PAYABLE"]
        rows.append(
            {
                "trip_id": tr.id,
                "trip_code": tr.trip_code,
                "booking_date": tr.booking_date.isoformat(),
                "vehicle_number": truck_map.get(tr.truck_id, ""),
                "origin_location": tr.origin_location,
                "destination_location": tr.destination_location,
                "contract_version_no": tr.contract_version_no,
                "receivable_billed": float(q2(sum((Decimal(o.amount_due) for o in recv_obls), Decimal("0.00")))),
                "receivable_settled": float(q2(sum((Decimal(o.amount_settled) for o in recv_obls), Decimal("0.00")))),
                "receivable_outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in recv_obls), Decimal("0.00")))),
                "payable_billed": float(q2(sum((Decimal(o.amount_due) for o in pay_obls), Decimal("0.00")))),
                "payable_settled": float(q2(sum((Decimal(o.amount_settled) for o in pay_obls), Decimal("0.00")))),
                "payable_outstanding": float(q2(sum((Decimal(o.outstanding_amount) for o in pay_obls), Decimal("0.00")))),
                "line_items": [
                    {
                        "obligation_code": o.obligation_code,
                        "obligation_type": o.obligation_type,
                        "direction": o.direction,
                        "amount_due": float(o.amount_due),
                        "amount_settled": float(o.amount_settled),
                        "outstanding_amount": float(o.outstanding_amount),
                        "status": o.status,
                    }
                    for o in t_obls
                ],
            }
        )
    return sorted(rows, key=lambda r: (r["booking_date"], r["trip_code"]))


def build_vendor_statement(
    db: Session,
    *,
    tenant_id: str,
    vendor: Vendor,
    statement_type: str,
    period_start: date,
    period_end: date,
    generated_by: str,
    document_category: str = "STATEMENT",
    trip_ids: list[str] | None = None,
) -> VendorStatement:
    if statement_type not in (
        "VENDOR_PAYABLE",
        "VENDOR_COLLECTION",
        "VEHICLE_OUTSTANDING",
        "VENDOR_ACKNOWLEDGEMENT",
    ):
        raise ValueError("Invalid statement_type")

    doc_cat = (document_category or "STATEMENT").strip().upper()
    if doc_cat not in ("STATEMENT", "INVOICE", "SETTLEMENT"):
        raise ValueError("Invalid document_category")

    selected_trips = list(dict.fromkeys(tid.strip() for tid in (trip_ids or []) if tid and tid.strip()))
    all_vendor_trips = db.scalars(
        select(Trip).where(Trip.tenant_id == tenant_id, Trip.vendor_id == vendor.id)
    ).all()
    trip_map = {t.id: t for t in all_vendor_trips}

    if selected_trips:
        missing = [tid for tid in selected_trips if tid not in trip_map]
        if missing:
            raise ValueError(f"Selected trips do not belong to vendor {vendor.vendor_code}: {', '.join(missing)}")

    period_start_dt = datetime.combine(period_start, time.min, tzinfo=timezone.utc)
    period_end_dt = datetime.combine(period_end, time.max, tzinfo=timezone.utc)

    prior_ledger = db.scalar(
        select(VendorLedger)
        .where(
            VendorLedger.tenant_id == tenant_id,
            VendorLedger.vendor_id == vendor.id,
            VendorLedger.entry_date < period_start,
        )
        .order_by(VendorLedger.entry_date.desc(), VendorLedger.created_at.desc())
    )
    opening_outstanding = q2(prior_ledger.running_balance if prior_ledger else vendor.opening_balance)

    old_unpaid_obls = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == tenant_id,
            FinancialObligation.vendor_id == vendor.id,
            FinancialObligation.direction == "PAYABLE",
            FinancialObligation.status.in_(["OPEN", "PARTIALLY_SETTLED"]),
            FinancialObligation.created_at < period_start_dt,
        )
    ).all()
    old_unpaid_bills = q2(sum((Decimal(o.outstanding_amount) for o in old_unpaid_obls), Decimal("0.00")))

    period_entries = db.scalars(
        select(VendorLedger)
        .where(
            VendorLedger.tenant_id == tenant_id,
            VendorLedger.vendor_id == vendor.id,
            VendorLedger.entry_date >= period_start,
            VendorLedger.entry_date <= period_end,
        )
        .order_by(VendorLedger.entry_date.asc(), VendorLedger.created_at.asc())
    ).all()

    debit_notes = db.scalars(
        select(VendorDebitNote).where(
            VendorDebitNote.tenant_id == tenant_id,
            VendorDebitNote.vendor_id == vendor.id,
            VendorDebitNote.attendance_date >= period_start,
            VendorDebitNote.attendance_date <= period_end,
            VendorDebitNote.status != "REVERSED",
        )
    ).all()
    debit_notes_amt = q2(sum((Decimal(d.amount) for d in debit_notes), Decimal("0.00")))

    trucks = db.scalars(select(Truck).where(Truck.tenant_id == tenant_id, Truck.vendor_id == vendor.id)).all()
    truck_map = {t.id: t.vehicle_number for t in trucks}

    verified_obls_stmt = select(FinancialObligation).where(
        FinancialObligation.tenant_id == tenant_id,
        FinancialObligation.vendor_id == vendor.id,
        FinancialObligation.status != "REVERSED",
        FinancialObligation.verification_status == "VERIFIED",
    )
    if selected_trips:
        verified_obls_stmt = verified_obls_stmt.where(FinancialObligation.trip_id.in_(selected_trips))
    verified_obls = list(db.scalars(verified_obls_stmt).all())

    open_payables = [
        o
        for o in verified_obls
        if o.direction == "PAYABLE" and o.status in ("OPEN", "PARTIALLY_SETTLED")
    ]
    open_receivables = [
        o
        for o in verified_obls
        if o.direction == "RECEIVABLE" and o.status in ("OPEN", "PARTIALLY_SETTLED")
    ]

    if doc_cat in ("INVOICE", "SETTLEMENT"):
        target_dir = "RECEIVABLE" if doc_cat == "INVOICE" else "PAYABLE"
        target_obls = [
            o
            for o in verified_obls
            if o.direction == target_dir
            and (
                selected_trips
                or (o.created_at >= period_start_dt and o.created_at <= period_end_dt)
            )
        ]
        prior_bucket_entries = db.scalars(
            select(VendorLedger).where(
                VendorLedger.tenant_id == tenant_id,
                VendorLedger.vendor_id == vendor.id,
                VendorLedger.ledger_bucket == target_dir,
                VendorLedger.entry_date < period_start,
            )
        ).all()
        if target_dir == "RECEIVABLE":
            opening_outstanding = q2(
                sum((Decimal(e.debit_amount) - Decimal(e.credit_amount) for e in prior_bucket_entries), Decimal("0.00"))
            )
        else:
            opening_outstanding = q2(
                Decimal(vendor.opening_balance)
                + sum((Decimal(e.credit_amount) - Decimal(e.debit_amount) for e in prior_bucket_entries), Decimal("0.00"))
            )

        current_charges = q2(
            sum(
                (Decimal(o.amount_due) for o in target_obls if o.source_entity_type != "OBLIGATION_ADJUSTMENT"),
                Decimal("0.00"),
            )
        )
        adj_add = q2(
            sum(
                (
                    Decimal(o.amount_due)
                    for o in target_obls
                    if o.source_entity_type == "OBLIGATION_ADJUSTMENT" and o.obligation_type.startswith("ADDITIONAL_")
                ),
                Decimal("0.00"),
            )
        )
        adj_credits = q2(
            sum(
                (
                    Decimal(o.amount_settled)
                    for o in target_obls
                    if o.source_entity_type == "OBLIGATION_ADJUSTMENT" and o.obligation_type.startswith("CREDIT_")
                ),
                Decimal("0.00"),
            )
        )
        adjustments_amt = q2(adj_add - adj_credits)
        payments_amt = q2(
            sum(
                (
                    Decimal(o.amount_settled)
                    for o in target_obls
                    if o.source_entity_type != "OBLIGATION_ADJUSTMENT"
                ),
                Decimal("0.00"),
            )
        )
        credit_notes_amt = adj_credits
        advances_amt = Decimal("0.00")
        new_bills = current_charges
        total_debit_notes = debit_notes_amt if target_dir == "RECEIVABLE" else Decimal("0.00")
        net_receivable = q2(sum((Decimal(o.outstanding_amount) for o in target_obls if o.direction == "RECEIVABLE"), Decimal("0.00")))
        net_payable = q2(sum((Decimal(o.outstanding_amount) for o in target_obls if o.direction == "PAYABLE"), Decimal("0.00")))
        gross_receivable_amt = q2(sum((Decimal(o.outstanding_amount) for o in open_receivables), Decimal("0.00")))
        gross_payable_amt = q2(sum((Decimal(o.outstanding_amount) for o in open_payables), Decimal("0.00")))
        closing_balance = net_receivable if doc_cat == "INVOICE" else net_payable
        trip_breakdowns = _build_trip_breakdowns(target_obls, trip_map, truck_map)
    else:
        new_bills = q2(
            sum(
                (Decimal(e.credit_amount) for e in period_entries if e.entry_type in ("MONTHLY_RENTAL", "APPROVED_TRIP_EXPENSE", "CONTRACTUAL_OBLIGATION")),
                Decimal("0.00"),
            )
        )
        credit_notes_amt = q2(
            sum(
                (Decimal(e.credit_amount) for e in period_entries if e.entry_type in ("CREDIT_NOTE", "REVERSAL")),
                Decimal("0.00"),
            )
        )
        ledger_debits = q2(
            sum((Decimal(e.debit_amount) for e in period_entries if e.entry_type == "DEBIT_NOTE"), Decimal("0.00"))
        )
        total_debit_notes = q2(max(debit_notes_amt, ledger_debits))
        advances_amt = q2(
            sum((Decimal(e.debit_amount) for e in period_entries if e.entry_type == "ADVANCE_ISSUED"), Decimal("0.00"))
        )
        payments_amt = q2(
            sum((Decimal(e.debit_amount) for e in period_entries if e.entry_type == "PAYMENT_MADE"), Decimal("0.00"))
        )
        adjustments_amt = Decimal("0.00")
        closing_balance = q2(
            opening_outstanding + new_bills + credit_notes_amt - total_debit_notes - advances_amt - payments_amt
        )
        net_payable = q2(sum((Decimal(o.outstanding_amount) for o in open_payables), Decimal("0.00")))
        net_receivable = q2(sum((Decimal(o.outstanding_amount) for o in open_receivables), Decimal("0.00")))
        gross_receivable_amt = net_receivable
        gross_payable_amt = net_payable
        trip_breakdowns = _build_trip_breakdowns([*open_payables, *open_receivables], trip_map, truck_map)

    vehicle_outstanding: list[dict] = []
    for t in trucks:
        t_pay = sum((Decimal(o.outstanding_amount) for o in open_payables if o.truck_id == t.id), Decimal("0.00"))
        t_rec = sum((Decimal(o.outstanding_amount) for o in open_receivables if o.truck_id == t.id), Decimal("0.00"))
        t_dn = sum((Decimal(d.amount) for d in debit_notes if d.truck_id == t.id), Decimal("0.00"))
        vehicle_outstanding.append(
            {
                "truck_id": t.id,
                "vehicle_number": t.vehicle_number,
                "vehicle_type": t.vehicle_type,
                "payable_outstanding": float(q2(t_pay)),
                "receivable_outstanding": float(q2(t_rec)),
                "debit_notes": float(q2(t_dn)),
            }
        )

    trip_outstanding: list[dict] = []
    for o in [*open_payables, *open_receivables]:
        if o.trip_id:
            trip_outstanding.append(
                {
                    "obligation_code": o.obligation_code,
                    "obligation_type": o.obligation_type,
                    "trip_code": trip_map[o.trip_id].trip_code if o.trip_id in trip_map else "",
                    "vehicle_number": truck_map.get(o.truck_id or "", ""),
                    "direction": o.direction,
                    "amount_due": float(o.amount_due),
                    "outstanding_amount": float(o.outstanding_amount),
                    "status": o.status,
                }
            )

    snapshot = {
        "document_category": doc_cat,
        "selected_trip_ids": selected_trips,
        "vendor": {
            "id": vendor.id,
            "vendor_code": vendor.vendor_code,
            "business_name": vendor.business_name,
            "owner_name": vendor.owner_name,
            "contact_phone": vendor.contact_phone,
            "gstin": vendor.gstin,
            "pan_number": vendor.pan_number,
        },
        "trip_breakdowns": trip_breakdowns,
        "vehicle_outstanding": vehicle_outstanding,
        "trip_outstanding": trip_outstanding,
        "ledger_lines": [
            {
                "entry_date": e.entry_date.isoformat(),
                "entry_type": e.entry_type,
                "ledger_bucket": e.ledger_bucket,
                "description": e.description,
                "debit_amount": float(e.debit_amount),
                "credit_amount": float(e.credit_amount),
                "running_balance": float(e.running_balance),
            }
            for e in period_entries
        ],
        "debit_notes": [
            {
                "debit_note_code": d.debit_note_code,
                "attendance_date": d.attendance_date.isoformat(),
                "reason_type": d.reason_type,
                "vehicle_number": truck_map.get(d.truck_id, ""),
                "amount": float(d.amount),
                "description": d.description,
            }
            for d in debit_notes
        ],
    }

    code_prefix = "INV" if doc_cat == "INVOICE" else ("STL" if doc_cat == "SETTLEMENT" else "STM")
    stmt_code = next_code(db, VendorStatement, tenant_id, code_prefix)
    stmt = VendorStatement(
        tenant_id=tenant_id,
        statement_code=stmt_code,
        statement_type=statement_type,
        document_category=doc_cat,
        vendor_id=vendor.id,
        period_start=period_start,
        period_end=period_end,
        opening_outstanding=opening_outstanding,
        old_unpaid_bills=old_unpaid_bills,
        new_bills=new_bills,
        debit_notes_amt=total_debit_notes,
        credit_notes_amt=credit_notes_amt,
        advances_amt=advances_amt,
        payments_amt=payments_amt,
        adjustments_amt=adjustments_amt,
        gross_receivable_amt=gross_receivable_amt,
        gross_payable_amt=gross_payable_amt,
        net_payable=net_payable,
        net_receivable=net_receivable,
        closing_balance=closing_balance,
        selected_trip_ids_json=selected_trips,
        acknowledgement_status="DRAFT",
        statement_snapshot_json=snapshot,
        generated_by=generated_by,
        last_modified_by=generated_by,
    )
    db.add(stmt)
    db.flush()
    return stmt


def export_statement_xlsx(statement: VendorStatement) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Vendor Statement"
    snap = statement.statement_snapshot_json or {}
    v = snap.get("vendor", {})

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    ws.append(["THE BIN — QUESTION. SIMPLIFY. BUILD.", "", "", ""])
    ws.append([
        f"Category: {statement.document_category} | Type: {statement.statement_type}",
        f"Code: {statement.statement_code}",
        f"Status: {statement.acknowledgement_status}",
        "",
    ])
    ws.append([
        f"Vendor: {v.get('business_name', '')} ({v.get('vendor_code', '')})",
        f"GSTIN: {v.get('gstin', '-')}",
        f"Period: {statement.period_start} to {statement.period_end}",
        "",
    ])
    ws.append([])

    summary_rows = [
        ("Opening Outstanding", float(statement.opening_outstanding)),
        ("Old Unpaid Bills", float(statement.old_unpaid_bills)),
        ("Current Charges / New Bills", float(statement.new_bills)),
        ("Credit Notes / Reversals", float(statement.credit_notes_amt)),
        ("Debit Notes / Penalties", float(statement.debit_notes_amt)),
        ("Adjustments", float(statement.adjustments_amt)),
        ("Advances Issued", float(statement.advances_amt)),
        ("Payments / Receipts", float(statement.payments_amt)),
        ("Gross Receivable Outstanding (Vendor Owes BIN)", float(statement.gross_receivable_amt)),
        ("Gross Payable Outstanding (BIN Owes Vendor)", float(statement.gross_payable_amt)),
        ("Statement Closing Balance", float(statement.closing_balance)),
    ]
    ws.append(["Summary Metric", "Amount (INR)"])
    for cell in ws[ws.max_row]:
        cell.fill = header_fill
        cell.font = header_font
    for label, amt in summary_rows:
        ws.append([label, amt])

    if snap.get("trip_breakdowns"):
        ws.append([])
        ws.append(["Consolidated Trip Breakdown"])
        ws.append(["Trip Code", "Booking Date", "Vehicle", "Route", "Vendor Owes BIN (Due)", "Vendor Owes BIN (Outst)", "BIN Owes Vendor (Due)", "BIN Owes Vendor (Outst)"])
        for cell in ws[ws.max_row]:
            cell.fill = header_fill
            cell.font = header_font
        for tb in snap["trip_breakdowns"]:
            ws.append([
                tb["trip_code"],
                tb["booking_date"],
                tb["vehicle_number"],
                f"{tb['origin_location']} -> {tb['destination_location']}",
                tb["receivable_billed"],
                tb["receivable_outstanding"],
                tb["payable_billed"],
                tb["payable_outstanding"],
            ])

    ws.append([])
    ws.append(["Vehicle-Wise Outstanding"])
    ws.append(["Vehicle Number", "Type", "Payable Outstanding", "Receivable Outstanding", "Debit Notes"])
    for cell in ws[ws.max_row]:
        cell.fill = header_fill
        cell.font = header_font
    for row in snap.get("vehicle_outstanding", []):
        ws.append([row["vehicle_number"], row["vehicle_type"], row["payable_outstanding"], row["receivable_outstanding"], row["debit_notes"]])

    ws.append([])
    ws.append(["Ledger Transactions"])
    ws.append(["Date", "Bucket", "Type", "Description", "Debit", "Credit", "Running Balance"])
    for cell in ws[ws.max_row]:
        cell.fill = header_fill
        cell.font = header_font
    for ln in snap.get("ledger_lines", []):
        ws.append([ln["entry_date"], ln.get("ledger_bucket", "PAYABLE"), ln["entry_type"], ln["description"], ln["debit_amount"], ln["credit_amount"], ln["running_balance"]])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_statement_pdf(statement: VendorStatement) -> bytes:
    snap = statement.statement_snapshot_json or {}
    v = snap.get("vendor", {})

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, f"THE BIN FLEET OS - VENDOR {statement.document_category}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 6, f"Document: {statement.statement_code} | Type: {statement.statement_type} | Ack Status: {statement.acknowledgement_status}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Vendor: {v.get('business_name', '')} ({v.get('vendor_code', '')}) | Phone: {v.get('contact_phone', '-')}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Period: {statement.period_start} to {statement.period_end}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, "Financial Summary (INR)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    summary_items = [
        ("Opening Outstanding", statement.opening_outstanding),
        ("Old Unpaid Bills", statement.old_unpaid_bills),
        ("Current Charges / New Bills", statement.new_bills),
        ("Credit Notes", statement.credit_notes_amt),
        ("Debit Notes / Penalties", statement.debit_notes_amt),
        ("Adjustments", statement.adjustments_amt),
        ("Advances Issued", statement.advances_amt),
        ("Payments / Receipts", statement.payments_amt),
        ("Gross Receivable (Vendor Owes BIN)", statement.gross_receivable_amt),
        ("Gross Payable (BIN Owes Vendor)", statement.gross_payable_amt),
        ("Statement Closing Balance", statement.closing_balance),
    ]
    for label, val in summary_items:
        pdf.cell(95, 6, label, border=1)
        pdf.cell(45, 6, f"INR {val:.2f}", border=1, new_x="LMARGIN", new_y="NEXT")

    if snap.get("trip_breakdowns"):
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 7, "Consolidated Trip Breakdown", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8)
        for tb in snap["trip_breakdowns"]:
            pdf.cell(
                0,
                6,
                f"{tb['trip_code']} ({tb['booking_date']}) | {tb['vehicle_number']} | Recv Out: INR {tb['receivable_outstanding']:.2f} | Pay Out: INR {tb['payable_outstanding']:.2f}",
                new_x="LMARGIN",
                new_y="NEXT",
            )

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, "Vehicle-Wise Summary", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 8)
    for row in snap.get("vehicle_outstanding", []):
        pdf.cell(0, 6, f"{row['vehicle_number']} ({row['vehicle_type']}) | Payable Out: INR {row['payable_outstanding']:.2f} | Receivable Out: INR {row['receivable_outstanding']:.2f} | Debit Notes: INR {row['debit_notes']:.2f}", new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())
