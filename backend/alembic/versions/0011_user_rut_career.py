"""Add student RUT and career to user profiles.

Revision ID: 0011_user_rut_career
Revises: 0010_reservation_policy
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_user_rut_career"
down_revision: Union[str, None] = "0010_reservation_policy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("rut", sa.String(length=12), nullable=True))
    op.add_column("users", sa.Column("career", sa.String(length=120), nullable=True))
    op.create_unique_constraint("uq_users_rut", "users", ["rut"])


def downgrade() -> None:
    op.drop_constraint("uq_users_rut", "users", type_="unique")
    op.drop_column("users", "career")
    op.drop_column("users", "rut")
