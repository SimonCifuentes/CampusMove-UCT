"""Allow autonomous access events to carry a bicycle credential.

Revision ID: 0008_bicycle_sim
Revises: 0007_simulator
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_bicycle_sim"
down_revision: str | None = "0007_simulator"
branch_labels: str | Sequence[str] | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("access_events", sa.Column("bicycle_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_access_events_bicycle_id_bicycles", "access_events", "bicycles",
                          ["bicycle_id"], ["id"], ondelete="SET NULL")
    op.add_column("simulation_actors", sa.Column("bicycle_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_simulation_actors_bicycle_id_bicycles", "simulation_actors", "bicycles",
                          ["bicycle_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_simulation_actors_bicycle_id_bicycles", "simulation_actors", type_="foreignkey")
    op.drop_column("simulation_actors", "bicycle_id")
    op.drop_constraint("fk_access_events_bicycle_id_bicycles", "access_events", type_="foreignkey")
    op.drop_column("access_events", "bicycle_id")
