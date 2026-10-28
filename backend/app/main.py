import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import engine
from app.integrations.hikvision import build_hikvision_adapter
from app.integrations.smartcampus import build_smartcampus_adapter
from app.routes import (
    auth,
    autonomous_simulator,
    bicycle_qr,
    facilities,
    integrations,
    managers,
    notifications,
    operations,
    reservations,
    resources,
    simulator,
    users,
)
from app.services.autonomous_simulator import run_scheduler


@asynccontextmanager
async def lifespan(application: FastAPI):
    task = asyncio.create_task(run_scheduler(application), name="campusmove-mock-simulator")
    application.state.simulator_task = task
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="UCT Reservas API", version="0.1.0", lifespan=lifespan)
app.state.hikvision_adapter = build_hikvision_adapter()
app.state.smartcampus_adapter = build_smartcampus_adapter()
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(resources.router)
app.include_router(bicycle_qr.router)
app.include_router(notifications.router)
app.include_router(reservations.router)
app.include_router(simulator.router)
app.include_router(autonomous_simulator.router)
app.include_router(facilities.router)
app.include_router(operations.router)
app.include_router(integrations.router)
app.include_router(integrations.smartcampus_router)
app.include_router(managers.router)


@app.get("/api/v1/health", tags=["system"])
def health() -> dict[str, str]:
    """Liveness check; does not require a working database."""
    return {"status": "ok"}


@app.get("/api/v1/health/ready", tags=["system"], status_code=200)
def readiness() -> dict[str, str]:
    """Readiness check that verifies database connectivity."""
    from fastapi import HTTPException

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ready"}
