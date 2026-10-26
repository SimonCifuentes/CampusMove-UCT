"""Add configurable reservation limits and no-show status.

Revision ID: 0010_reservation_policy
Revises: 39488cecbe22
Create Date: 2026-10-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_reservation_policy"
down_revision: Union[str, None] = "39488cecbe22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "reservation_policies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("max_future_reservations", sa.Integer(), server_default=sa.text("2"), nullable=False),
        sa.Column("arrival_grace_minutes", sa.Integer(), server_default=sa.text("15"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_reservation_policies_singleton")),
        sa.CheckConstraint("max_future_reservations BETWEEN 1 AND 20", name=op.f("ck_reservation_policies_max_future_reservations")),
        sa.CheckConstraint("arrival_grace_minutes BETWEEN 0 AND 15", name=op.f("ck_reservation_policies_arrival_grace_minutes")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reservation_policies")),
    )
    op.execute(sa.text(
        "INSERT INTO reservation_policies (id, max_future_reservations, arrival_grace_minutes) "
        "VALUES (1, 2, 15)"
    ))
    op.drop_constraint(op.f("ck_reservations_status"), "reservations", type_="check")
    op.create_check_constraint(
        op.f("ck_reservations_status"), "reservations",
        "status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'USED', 'EXPIRED', 'NO_SHOW')",
    )


def downgrade() -> None:
    op.execute(sa.text("UPDATE reservations SET status = 'EXPIRED' WHERE status = 'NO_SHOW'"))
    op.drop_constraint(op.f("ck_reservations_status"), "reservations", type_="check")
    op.create_check_constraint(
        op.f("ck_reservations_status"), "reservations",
        "status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'USED', 'EXPIRED')",
    )
    op.drop_table("reservation_policies")
