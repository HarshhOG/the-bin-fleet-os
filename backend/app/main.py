from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    accounts,
    admin,
    attendance,
    auth,
    central_ops,
    dashboard,
    expenses,
    fleet,
    reports,
    settlements,
    trips,
)
from app.core.config import settings
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.seed import seed_pilot_data


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_pilot_data(db)
    finally:
        db.close()
    yield


app = FastAPI(title=settings.APP_NAME, version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in [
    auth.router,
    admin.router,
    dashboard.router,
    fleet.router,
    attendance.router,
    trips.router,
    expenses.router,
    central_ops.router,
    accounts.router,
    settlements.router,
    reports.router,
]:
    app.include_router(router, prefix=settings.API_V1_PREFIX)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": settings.APP_NAME, "version": "2.0.0"}
