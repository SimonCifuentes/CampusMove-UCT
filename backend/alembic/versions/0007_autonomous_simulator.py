"""Durable autonomous mock simulator control plane.

Revision ID: 0007_simulator
Revises: 0006_managers
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_simulator"
down_revision: Union[str, None] = "0006_managers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "simulation_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_key", sa.String(36), nullable=False, unique=True),
        sa.Column("owner_user_id", sa.Integer(), nullable=False),
        sa.Column("scenario", sa.String(32), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), server_default="RUNNING", nullable=False),
        sa.Column("speed_percent", sa.Integer(), server_default="100", nullable=False),
        sa.Column("intensity", sa.Integer(), server_default="3", nullable=False),
        sa.Column("settings", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("next_ordinal", sa.Integer(), server_default="1", nullable=False),
        sa.Column("max_movements", sa.Integer(), server_default="50", nullable=False),
        sa.Column("tick_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True)),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
        sa.Column("next_tick_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("next_spawn_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('RUNNING', 'PAUSED', 'STOPPED', 'COMPLETED', 'ERROR')", name="ck_simulation_runs_status"),
        sa.CheckConstraint("speed_percent BETWEEN 25 AND 1000", name="ck_simulation_runs_speed_percent"),
        sa.CheckConstraint("intensity BETWEEN 1 AND 20", name="ck_simulation_runs_intensity"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_simulation_runs_status_tick", "simulation_runs", ["status", "next_tick_at"])
    op.create_table(
        "simulation_actors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("parking_lot_id", sa.Integer(), nullable=False),
        sa.Column("actor_type", sa.String(16), server_default="VEHICLE", nullable=False),
        sa.Column("plate", sa.String(32)),
        sa.Column("bicycle_identifier", sa.String(80)),
        sa.Column("user_id", sa.Integer()),
        sa.Column("vehicle_id", sa.Integer()),
        sa.Column("reservation_id", sa.Integer()),
        sa.Column("world_state", sa.String(20), server_default="QUEUED", nullable=False),
        sa.Column("next_action_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("planned_departure_at", sa.DateTime(timezone=True)),
        sa.Column("world_exited_at", sa.DateTime(timezone=True)),
        sa.Column("last_access_event_id", sa.Integer()),
        sa.Column("last_error", sa.String(160)),
        sa.CheckConstraint("actor_type IN ('VEHICLE', 'BICYCLE')", name="ck_simulation_actors_actor_type"),
        sa.CheckConstraint("world_state IN ('QUEUED', 'ENTRY_PENDING', 'INSIDE', 'EXIT_PENDING', 'OUTSIDE', 'DENIED', 'ERROR')", name="ck_simulation_actors_world_state"),
        sa.UniqueConstraint("run_id", "ordinal", name="uq_simulation_actors_run_ordinal"),
        sa.ForeignKeyConstraint(["run_id"], ["simulation_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parking_lot_id"], ["parking_lots.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reservation_id"], ["reservations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["last_access_event_id"], ["access_events.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_simulation_actors_due", "simulation_actors", ["run_id", "world_state", "next_action_at"])


def downgrade() -> None:
    op.drop_index("ix_simulation_actors_due", table_name="simulation_actors")
    op.drop_table("simulation_actors")
    op.drop_index("ix_simulation_runs_status_tick", table_name="simulation_runs")
    op.drop_table("simulation_runs")
