"""Persist simulator workflow and logical barrier commands.

Revision ID: 0005_access
Revises: 0004_assets
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005_access"
down_revision: Union[str, None] = "0004_assets"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("access_points", sa.Column("barrier_mode", sa.String(20), server_default="NORMAL", nullable=False))
    op.add_column("access_points", sa.Column("barrier_state", sa.String(16), server_default="CLOSED", nullable=False))
    with op.batch_alter_table("access_points") as batch:
        batch.create_check_constraint(op.f("ck_access_points_barrier_mode"), "barrier_mode IN ('NORMAL', 'NORMALLY_OPEN')")
        batch.create_check_constraint(op.f("ck_access_points_barrier_state"), "barrier_state IN ('CLOSED', 'OPENING', 'OPEN', 'CLOSING', 'ERROR')")

    with op.batch_alter_table("parking_sessions") as batch:
        batch.drop_constraint(op.f("ck_parking_sessions_entry_source"), type_="check")
        batch.create_check_constraint(op.f("ck_parking_sessions_entry_source"),
                                      "entry_source IN ('MANUAL', 'MOCK', 'SIMULATOR', 'HIKCENTRAL')")

    for name, column_type in (
        ("normalized_plate", sa.String(20)), ("reading_status", sa.String(20)),
        ("confidence", sa.Integer()), ("decision_reason", sa.String(80)),
        ("command_status", sa.String(20)),
        ("passage_confirmed_at", sa.DateTime(timezone=True)),
        ("confirmation_expires_at", sa.DateTime(timezone=True)),
        ("vehicle_id", sa.Integer()), ("user_id", sa.Integer()), ("reservation_id", sa.Integer()),
    ):
        op.add_column("access_events", sa.Column(name, column_type, nullable=True))
    with op.batch_alter_table("access_events") as batch:
        batch.create_foreign_key(op.f("fk_access_events_vehicle_id_vehicles"), "vehicles", ["vehicle_id"], ["id"], ondelete="SET NULL")
        batch.create_foreign_key(op.f("fk_access_events_user_id_users"), "users", ["user_id"], ["id"], ondelete="SET NULL")
        batch.create_foreign_key(op.f("fk_access_events_reservation_id_reservations"), "reservations", ["reservation_id"], ["id"], ondelete="SET NULL")

    op.create_table(
        "barrier_commands",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("access_event_id", sa.Integer(), sa.ForeignKey("access_events.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("access_point_id", sa.Integer(), sa.ForeignKey("access_points.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("action IN ('OPEN', 'CLOSE')", name=op.f("ck_barrier_commands_action")),
    )
    op.create_index("ix_barrier_commands_access_event_id", "barrier_commands", ["access_event_id"])


def downgrade() -> None:
    op.drop_index("ix_barrier_commands_access_event_id", table_name="barrier_commands")
    op.drop_table("barrier_commands")
    with op.batch_alter_table("access_events") as batch:
        batch.drop_constraint(op.f("fk_access_events_reservation_id_reservations"), type_="foreignkey")
        batch.drop_constraint(op.f("fk_access_events_user_id_users"), type_="foreignkey")
        batch.drop_constraint(op.f("fk_access_events_vehicle_id_vehicles"), type_="foreignkey")
        for name in ("reservation_id", "user_id", "vehicle_id", "confirmation_expires_at",
                     "passage_confirmed_at", "command_status", "decision_reason", "confidence",
                     "reading_status", "normalized_plate"):
            batch.drop_column(name)
    with op.batch_alter_table("parking_sessions") as batch:
        batch.drop_constraint(op.f("ck_parking_sessions_entry_source"), type_="check")
        batch.create_check_constraint(op.f("ck_parking_sessions_entry_source"),
                                      "entry_source IN ('MANUAL', 'MOCK', 'HIKCENTRAL')")
    with op.batch_alter_table("access_points") as batch:
        batch.drop_constraint(op.f("ck_access_points_barrier_state"), type_="check")
        batch.drop_constraint(op.f("ck_access_points_barrier_mode"), type_="check")
        batch.drop_column("barrier_state")
        batch.drop_column("barrier_mode")
