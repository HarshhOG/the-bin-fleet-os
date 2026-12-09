from datetime import date
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, require_permission
from app.db.session import get_db
from app.models.finance import Collection, VendorLedger
from app.models.fleet import Customer, Truck, Vendor
from app.services.calculation_engine import compute_vehicle_profitability

router = APIRouter(tags=["Reports & Analytics"])


@router.get("/reports/fleet-pnl")
def fleet_pnl(
    year: int | None = None,
    month: int | None = None,
    user: CurrentUser = Depends(require_permission("reports.pnl_export")),
    db: Session = Depends(get_db),
) -> list[dict]:
    today = date.today()
    y = year or today.year
    m = month or today.month
    trucks = db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id).order_by(Truck.vehicle_number)).all()
    return [compute_vehicle_profitability(db, tenant_id=user.tenant_id, truck=t, year=y, month=m) for t in trucks]


@router.get("/reports/vendor-exposure")
def vendor_exposure(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Vendor).where(Vendor.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(Vendor.id == user.vendor_id)
    vendors = db.scalars(stmt).all()
    out = []
    for v in vendors:
        last = db.scalar(
            select(VendorLedger)
            .where(VendorLedger.tenant_id == user.tenant_id, VendorLedger.vendor_id == v.id)
            .order_by(VendorLedger.entry_date.desc(), VendorLedger.created_at.desc())
        )
        out.append({
            "vendor_id": v.id,
            "vendor_code": v.vendor_code,
            "business_name": v.business_name,
            "opening_balance": float(v.opening_balance),
            "current_net_payable": float(last.running_balance) if last else float(v.opening_balance),
            "status": v.status,
        })
    return out


@router.get("/reports/receivables-ageing")
def receivables_ageing(
    user: CurrentUser = Depends(require_permission("reports.pnl_export")),
    db: Session = Depends(get_db),
) -> list[dict]:
    today = date.today()
    cols = db.scalars(select(Collection).where(Collection.tenant_id == user.tenant_id)).all()
    customers = {c.id: c.legal_name for c in db.scalars(select(Customer).where(Customer.tenant_id == user.tenant_id)).all()}
    out = []
    for c in cols:
        if float(c.outstanding_amount) <= 0:
            continue
        age_days = (today - c.due_date).days if c.due_date and today > c.due_date else 0
        out.append({
            "collection_code": c.collection_code,
            "customer_name": customers.get(c.customer_id, ""),
            "expected_amount": float(c.expected_amount),
            "collected_amount": float(c.collected_amount),
            "outstanding_amount": float(c.outstanding_amount),
            "overdue_days": age_days,
            "status": c.status,
        })
    return out
