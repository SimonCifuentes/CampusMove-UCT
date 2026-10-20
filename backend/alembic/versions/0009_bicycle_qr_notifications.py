"""Secure bicycle QR credentials and persistent user notifications.

Revision ID: 0009_qr_notifications
Revises: 0008_bicycle_sim
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_qr_notifications"
down_revision: str | None = "0008_bicycle_sim"
branch_labels: str | Sequence[str] | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "bicycle_qr_credentials",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("public_id", sa.String(36), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("bicycle_id", sa.Integer(), sa.ForeignKey("bicycles.id", ondelete="CASCADE")),
        sa.Column("secret_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("simulator_run_key", sa.String(36)),
        sa.Column("simulator_actor_id", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("(simulator_run_key IS NULL) OR (simulator_actor_id IS NOT NULL)", name="ck_bicycle_qr_credentials_sim_actor_pair"),
    )
    op.create_index("ix_bicycle_qr_credentials_active", "bicycle_qr_credentials", ["bicycle_id", "revoked_at", "expires_at"])
    op.create_index("ix_bicycle_qr_credentials_user_id", "bicycle_qr_credentials", ["user_id"])
    op.create_index("ix_bicycle_qr_credentials_bicycle_id", "bicycle_qr_credentials", ["bicycle_id"])
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("notification_type", sa.String(48), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("dedupe_key", sa.String(180), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),
    )
    op.create_index("ix_notifications_recipient_created", "notifications", ["recipient_user_id", "created_at"])
    op.add_column("simulation_actors", sa.Column("bicycle_credential_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_sim_actors_bicycle_qr_id",
                          "simulation_actors", "bicycle_qr_credentials", ["bicycle_credential_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_sim_actors_bicycle_qr_id", "simulation_actors", type_="foreignkey")
    op.drop_column("simulation_actors", "bicycle_credential_id")
    op.drop_index("ix_notifications_recipient_created", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_bicycle_qr_credentials_user_id", table_name="bicycle_qr_credentials")
    op.drop_index("ix_bicycle_qr_credentials_bicycle_id", table_name="bicycle_qr_credentials")
    op.drop_index("ix_bicycle_qr_credentials_active", table_name="bicycle_qr_credentials")
    op.drop_table("bicycle_qr_credentials")
