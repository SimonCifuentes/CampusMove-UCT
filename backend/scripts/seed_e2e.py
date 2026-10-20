"""Create deterministic actors and facilities in a dedicated E2E PostgreSQL database."""

import os
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.db import SessionLocal
from app.models import (
    AccessPoint,
    Bicycle,
    Campus,
    GuardAssignment,
    ManagerAssignment,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    Role,
    User,
    Vehicle,
)
from app.security import hash_password


def main() -> None:
    url = os.environ.get("UCT_E2E_DATABASE_URL") or os.environ.get("DATABASE_URL", "")
    password = os.environ.get("UCT_E2E_PASSWORD")
    if not url or not password:
        raise SystemExit("Set UCT_E2E_DATABASE_URL and UCT_E2E_PASSWORD")
    database = make_url(url).database or ""
    if "test" not in database.lower():
        raise SystemExit("Refusing to seed a database whose name does not include 'test'")
    if len(password) < 12:
        raise SystemExit("UCT_E2E_PASSWORD must have at least 12 characters")

    credentials = {
        "USER": ("user@campusmove.test", "E2E Usuario"),
        "GUARD": ("guard@campusmove.test", "E2E Guardia"),
        "MANAGER": ("manager@campusmove.test", "E2E Encargado"),
        "ADMIN": ("admin@campusmove.test", "E2E Administrador"),
    }
    with SessionLocal() as db:
        roles = {role.name: role for role in db.scalars(select(Role))}
        missing_roles = set(credentials) - roles.keys()
        if missing_roles:
            raise SystemExit(f"Missing roles; apply migrations first: {sorted(missing_roles)}")
        users: dict[str, User] = {}
        for role_name, (email, full_name) in credentials.items():
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, full_name=full_name, password_hash=hash_password(password))
                db.add(user)
            user.full_name = full_name
            user.password_hash = hash_password(password)
            user.is_active = True
            user.roles = [roles[role_name]]
            users[role_name] = user
        db.flush()

        def campus_for(code: str, name: str) -> Campus:
            campus = db.scalar(select(Campus).where(Campus.code == code))
            if campus is None:
                campus = Campus(name=name, code=code, address="Entorno local de pruebas")
                db.add(campus)
                db.flush()
            return campus

        hospital = campus_for("E2E-HOSPITAL", "CampusMove E2E Hospital")
        entry_only_campus = campus_for("E2E-ENTRY", "CampusMove E2E Entrada")

        def lot_for(campus: Campus, code: str, name: str, kind: str, capacity: int) -> ParkingLot:
            lot = db.scalar(select(ParkingLot).where(ParkingLot.code == code))
            if lot is None:
                lot = ParkingLot(
                    campus_id=campus.id,
                    name=name,
                    code=code,
                    kind=kind,
                    capacity=capacity,
                    reservable_capacity=capacity,
                    access_policy="OPEN",
                    reservations_enabled=True,
                    visitors_enabled=True,
                    operational_status="OPEN",
                )
                db.add(lot)
                db.flush()
            return lot

        parking = lot_for(hospital, "E2E-PARK", "E2E Estacionamiento", "PARKING", 8)
        entry_only = lot_for(entry_only_campus, "E2E-ENTRY-ONLY", "E2E Solo entradas", "PARKING", 8)
        bicycle_lot = lot_for(hospital, "E2E-BIKE", "E2E Bicicletero", "BICYCLE", 20)
        unassigned = lot_for(hospital, "E2E-UNASSIGNED", "E2E Sin asignación", "PARKING", 4)

        def point_for(lot: ParkingLot, code: str, direction: str) -> AccessPoint:
            point = db.scalar(select(AccessPoint).where(
                AccessPoint.parking_lot_id == lot.id, AccessPoint.code == code,
            ))
            if point is None:
                point = AccessPoint(
                    parking_lot_id=lot.id,
                    name=f"E2E {direction.title()}",
                    code=code,
                    direction=direction,
                )
                db.add(point)
            return point

        for lot in (parking, entry_only, bicycle_lot, unassigned):
            schedules = list(db.scalars(select(ParkingSchedule).where(
                ParkingSchedule.parking_lot_id == lot.id,
            )))
            if not schedules:
                db.add_all(ParkingSchedule(
                    parking_lot_id=lot.id,
                    day_of_week=day,
                    opens_at=time(0),
                    closes_at=time(0),
                    spans_next_day=True,
                ) for day in range(7))
        point_for(parking, "E2E-PARK-IN", "ENTRY")
        point_for(parking, "E2E-PARK-OUT", "EXIT")
        point_for(entry_only, "E2E-ENTRY-IN", "ENTRY")
        point_for(bicycle_lot, "E2E-BIKE-IN", "ENTRY")
        point_for(bicycle_lot, "E2E-BIKE-OUT", "EXIT")

        for lot in (parking, entry_only, bicycle_lot):
            if db.scalar(select(GuardAssignment.id).where(
                GuardAssignment.guard_user_id == users["GUARD"].id,
                GuardAssignment.parking_lot_id == lot.id,
            )) is None:
                db.add(GuardAssignment(
                    guard_user_id=users["GUARD"].id,
                    parking_lot_id=lot.id,
                    can_approve_exceptions=True,
                ))
            if lot.id == unassigned.id:
                continue
            assignment = db.scalar(select(ManagerAssignment).where(
                ManagerAssignment.manager_user_id == users["MANAGER"].id,
                ManagerAssignment.parking_lot_id == lot.id,
            ))
            if assignment is None:
                assignment = ManagerAssignment(
                    manager_user_id=users["MANAGER"].id,
                    parking_lot_id=lot.id,
                )
                db.add(assignment)
            assignment.can_view_operations = True
            assignment.can_manage_schedule = True
            assignment.can_manage_closures = True
            assignment.can_manage_capacity = True
            assignment.can_view_reports = True
            assignment.can_review_incidents = True
            assignment.can_adjust_occupancy = True

        if db.scalar(select(Vehicle.id).where(
            Vehicle.user_id == users["USER"].id, Vehicle.plate == "ZZ9999",
        )) is None:
            db.add(Vehicle(user_id=users["USER"].id, plate="ZZ9999", vehicle_type="CAR"))
        if db.scalar(select(Bicycle.id).where(
            Bicycle.user_id == users["USER"].id, Bicycle.identifier == "E2E-BIKE-USER",
        )) is None:
            db.add(Bicycle(user_id=users["USER"].id, identifier="E2E-BIKE-USER"))

        stale = db.scalar(select(ParkingSession.id).where(
            ParkingSession.parking_lot_id == entry_only.id,
            ParkingSession.normalized_plate == "E2E1111",
            ParkingSession.exited_at.is_(None),
        ))
        if stale is None:
            db.add(ParkingSession(
                parking_lot_id=entry_only.id,
                identity_type="VISITOR",
                entry_source="SIMULATOR",
                authorization_result="ALLOW",
                observed_plate="E2E1111",
                normalized_plate="E2E1111",
                entered_at=datetime.now(UTC) - timedelta(hours=12),
            ))
        db.commit()

    print("E2E fixtures ready for user, guard, manager and admin accounts.")


if __name__ == "__main__":
    main()
