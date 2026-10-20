"""Operational vehicle and bicycle attributes.

Revision ID: 0004_assets
Revises: 0003_admin
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_assets"
down_revision: Union[str, None] = "0003_admin"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("vehicles", sa.Column("vehicle_type", sa.String(16), server_default="CAR", nullable=False))
    op.add_column("vehicles", sa.Column("brand", sa.String(80), nullable=True))
    op.add_column("vehicles", sa.Column("model", sa.String(80), nullable=True))
    op.add_column("vehicles", sa.Column("color", sa.String(40), nullable=True))
    with op.batch_alter_table("vehicles") as batch:
        batch.create_check_constraint(op.f("ck_vehicles_vehicle_type"), "vehicle_type IN ('CAR', 'MOTORCYCLE')")

    op.add_column("bicycles", sa.Column("brand", sa.String(80), nullable=True))
    op.add_column("bicycles", sa.Column("model", sa.String(80), nullable=True))
    op.add_column("bicycles", sa.Column("color", sa.String(40), nullable=True))
    op.add_column("bicycles", sa.Column("serial_number", sa.String(80), nullable=True))
    with op.batch_alter_table("bicycles") as batch:
        batch.create_unique_constraint("uq_bicycles_serial_number", ["serial_number"])


def downgrade() -> None:
    with op.batch_alter_table("bicycles") as batch:
        batch.drop_constraint("uq_bicycles_serial_number", type_="unique")
        batch.drop_column("serial_number")
        batch.drop_column("color")
        batch.drop_column("model")
        batch.drop_column("brand")
    with op.batch_alter_table("vehicles") as batch:
        batch.drop_constraint(op.f("ck_vehicles_vehicle_type"), type_="check")
        batch.drop_column("color")
        batch.drop_column("model")
        batch.drop_column("brand")
        batch.drop_column("vehicle_type")
