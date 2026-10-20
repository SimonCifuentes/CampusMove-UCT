"""Local operator commands; no public endpoint can create the first admin."""

import argparse
import getpass
from datetime import time

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import AccessPoint, AuditLog, Campus, ParkingLot, ParkingSchedule, Role, User
from app.schemas import RegisterIn
from app.security import hash_password


def bootstrap_admin() -> None:
    with SessionLocal() as db:
        admin_role = db.scalar(select(Role).where(Role.name == "ADMIN"))
        if admin_role is None:
            raise SystemExit("Run Alembic migrations before bootstrapping an admin")
        if db.scalar(select(User.id).join(User.roles).where(Role.name == "ADMIN")) is not None:
            raise SystemExit("An admin already exists; use the protected role endpoint")
        email = input("Admin email: ").strip().lower()
        full_name = input("Full name: ").strip()
        password = getpass.getpass("Password (at least 12 characters): ")
        confirmation = getpass.getpass("Repeat password: ")
        if password != confirmation:
            raise SystemExit("Passwords do not match")
        data = RegisterIn(email=email, full_name=full_name, password=password)
        if db.scalar(select(User.id).where(User.email == data.email)) is not None:
            raise SystemExit("Email already exists")
        user = User(email=data.email, full_name=data.full_name, password_hash=hash_password(data.password), roles=[admin_role])
        db.add(user)
        db.flush()
        db.add(AuditLog(actor_user_id=user.id, action="ADMIN_BOOTSTRAP", resource_type="user", resource_id=str(user.id)))
        db.commit()
        print("Initial admin created")


def seed_demo_bicycle() -> None:
    """Create isolated, clearly named demo data without updating existing institutional rows."""
    if settings.app_env.lower() == "production":
        raise SystemExit("Demo seed is disabled in production")
    with SessionLocal() as db:
        campus = db.scalar(select(Campus).where(Campus.code == "CM-DEMO"))
        if campus is None:
            campus = Campus(name="CampusMove Demo", code="CM-DEMO",
                            description="Datos de demostración aislados; no representa un recinto institucional.")
            db.add(campus)
            db.flush()
        lot = db.scalar(select(ParkingLot).where(
            ParkingLot.campus_id == campus.id, ParkingLot.code == "CM-DEMO-BIKE"))
        if lot is None:
            lot = ParkingLot(campus_id=campus.id, name="Bicicletero Demo", code="CM-DEMO-BIKE",
                             kind="BICYCLE", capacity=40, reservable_capacity=10,
                             access_policy="OPEN", reservations_enabled=True, visitors_enabled=True,
                             operational_status="OPEN", description="Solo datos de prueba")
            db.add(lot)
            db.flush()
        for code, name, direction in (("CM-DEMO-BIKE-IN", "Entrada demo", "ENTRY"),
                                      ("CM-DEMO-BIKE-OUT", "Salida demo", "EXIT")):
            if db.scalar(select(AccessPoint.id).where(AccessPoint.parking_lot_id == lot.id,
                                                       AccessPoint.code == code)) is None:
                db.add(AccessPoint(parking_lot_id=lot.id, name=name, code=code,
                                   direction=direction, operational_status="ACTIVE",
                                   barrier_mode="NORMAL", barrier_state="CLOSED", is_active=True))
        for day in range(7):
            if db.scalar(select(ParkingSchedule.id).where(
                ParkingSchedule.parking_lot_id == lot.id, ParkingSchedule.day_of_week == day,
                ParkingSchedule.opens_at == time(6))) is None:
                db.add(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                       opens_at=time(6), closes_at=time(22), spans_next_day=False))
        db.commit()
        print(f"Demo bicycle parking lot available: campus_id={campus.id}, parking_lot_id={lot.id}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["bootstrap-admin", "seed-demo-bicycle"])
    args = parser.parse_args()
    if args.command == "bootstrap-admin":
        bootstrap_admin()
    elif args.command == "seed-demo-bicycle":
        seed_demo_bicycle()


if __name__ == "__main__":
    main()
