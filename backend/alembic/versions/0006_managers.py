"""Add parking-lot scoped manager role and assignments.

Revision ID: 0006_managers
Revises: 0005_access
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_managers"
down_revision: Union[str, None] = "0005_access"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "manager_assignments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("manager_user_id", sa.Integer(), nullable=False),
        sa.Column("parking_lot_id", sa.Integer(), nullable=False),
        sa.Column("can_view_operations", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_manage_schedule", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_manage_closures", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_manage_capacity", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_view_reports", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_review_incidents", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_adjust_occupancy", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(["manager_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parking_lot_id"], ["parking_lots.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("manager_user_id", "parking_lot_id", name="uq_manager_assignments_manager_lot"),
    )
    op.create_index("ix_manager_assignments_manager", "manager_assignments", ["manager_user_id"])
    op.execute(sa.text("INSERT INTO roles (name) SELECT 'MANAGER' WHERE NOT EXISTS (SELECT 1 FROM roles WHERE name = 'MANAGER')"))


def downgrade() -> None:
    op.drop_index("ix_manager_assignments_manager", table_name="manager_assignments")
    op.drop_table("manager_assignments")
    op.execute(sa.text("DELETE FROM user_roles WHERE role_id IN (SELECT id FROM roles WHERE name = 'MANAGER')"))
    op.execute(sa.text("DELETE FROM roles WHERE name = 'MANAGER'"))
