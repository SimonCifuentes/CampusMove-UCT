"""administracion de campus estacionamientos y accesos

Revision ID: 0003_admin
Revises: 0002_auth
Create Date: 2026-10-11 10:56:43.727408
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003_admin'
down_revision: Union[str, None] = '0002_auth'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add nullable codes first, then backfill deterministic values for existing rows.
    op.add_column('campuses', sa.Column('code', sa.String(40), nullable=True))
    op.add_column('campuses', sa.Column('description', sa.Text(), nullable=True))
    op.add_column('campuses', sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False))
    op.execute("UPDATE campuses SET code = 'CAMPUS-' || CAST(id AS VARCHAR) WHERE code IS NULL")
    with op.batch_alter_table('campuses') as batch:
        batch.alter_column('code', existing_type=sa.String(40), nullable=False)
        batch.create_unique_constraint('uq_campuses_code', ['code'])

    op.add_column('parking_lots', sa.Column('code', sa.String(40), nullable=True))
    op.add_column('parking_lots', sa.Column('description', sa.Text(), nullable=True))
    op.add_column('parking_lots', sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False))
    op.execute("UPDATE parking_lots SET code = 'LOT-' || CAST(id AS VARCHAR) WHERE code IS NULL")
    with op.batch_alter_table('parking_lots') as batch:
        batch.alter_column('code', existing_type=sa.String(40), nullable=False)
        batch.create_unique_constraint('uq_parking_lots_campus_code', ['campus_id', 'code'])

    # The existing BOTH value is renamed without dropping or rebuilding the PG table.
    with op.batch_alter_table('access_points') as batch:
        batch.drop_constraint(op.f('ck_access_points_direction'), type_='check')
        batch.alter_column('direction', existing_type=sa.String(8), type_=sa.String(16), nullable=False)
    op.execute("UPDATE access_points SET direction = 'BIDIRECTIONAL' WHERE direction = 'BOTH'")
    op.add_column('access_points', sa.Column('code', sa.String(40), nullable=True))
    op.add_column('access_points', sa.Column('integration_config', sa.JSON(), nullable=True))
    op.add_column('access_points', sa.Column('operational_status', sa.String(16), server_default=sa.text("'ACTIVE'"), nullable=False))
    op.add_column('access_points', sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False))
    op.add_column('access_points', sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False))
    op.execute("UPDATE access_points SET code = 'POINT-' || CAST(id AS VARCHAR), operational_status = CASE WHEN is_active THEN 'ACTIVE' ELSE 'INACTIVE' END WHERE code IS NULL")
    with op.batch_alter_table('access_points') as batch:
        batch.alter_column('code', existing_type=sa.String(40), nullable=False)
        batch.create_unique_constraint('uq_access_points_lot_code', ['parking_lot_id', 'code'])
        batch.create_check_constraint(op.f('ck_access_points_direction'), "direction IN ('ENTRY', 'EXIT', 'BIDIRECTIONAL')")
        batch.create_check_constraint(op.f('ck_access_points_operational_status'), "operational_status IN ('ACTIVE', 'INACTIVE', 'MAINTENANCE')")

    op.create_table(
        'parking_schedules',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('parking_lot_id', sa.Integer(), sa.ForeignKey('parking_lots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('day_of_week', sa.Integer(), nullable=False),
        sa.Column('opens_at', sa.Time(), nullable=False),
        sa.Column('closes_at', sa.Time(), nullable=False),
        sa.Column('spans_next_day', sa.Boolean(), nullable=False),
        sa.CheckConstraint('day_of_week BETWEEN 0 AND 6', name='ck_parking_schedules_day_of_week'),
        sa.UniqueConstraint('parking_lot_id', 'day_of_week', 'opens_at', name='uq_parking_schedules_parking_lot_id'),
    )
    op.create_table(
        'schedule_exceptions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('parking_lot_id', sa.Integer(), sa.ForeignKey('parking_lots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('is_closed', sa.Boolean(), nullable=False),
        sa.Column('opens_at', sa.Time(), nullable=True),
        sa.Column('closes_at', sa.Time(), nullable=True),
        sa.Column('spans_next_day', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('reason', sa.String(255), nullable=True),
        sa.UniqueConstraint('parking_lot_id', 'date', name='uq_schedule_exceptions_parking_lot_id'),
    )
    op.create_table(
        'occupancy_observations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('parking_lot_id', sa.Integer(), sa.ForeignKey('parking_lots.id', ondelete='CASCADE'), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.Column('source', sa.String(80), nullable=False),
        sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('count >= 0', name='ck_occupancy_observations_nonnegative_count'),
    )
    op.create_index('ix_occupancy_observations_lot_time', 'occupancy_observations', ['parking_lot_id', 'observed_at'])


def downgrade() -> None:
    op.drop_index('ix_occupancy_observations_lot_time', table_name='occupancy_observations')
    op.drop_table('occupancy_observations')
    op.drop_table('schedule_exceptions')
    op.drop_table('parking_schedules')
    with op.batch_alter_table('access_points') as batch:
        batch.drop_constraint('uq_access_points_lot_code', type_='unique')
        batch.drop_constraint(op.f('ck_access_points_operational_status'), type_='check')
        batch.drop_constraint(op.f('ck_access_points_direction'), type_='check')
    op.execute("UPDATE access_points SET direction = 'BOTH' WHERE direction = 'BIDIRECTIONAL'")
    with op.batch_alter_table('access_points') as batch:
        batch.alter_column('direction', existing_type=sa.String(16), type_=sa.String(8), nullable=False)
        batch.create_check_constraint(op.f('ck_access_points_direction'), "direction IN ('ENTRY', 'EXIT', 'BOTH')")
        batch.drop_column('updated_at')
        batch.drop_column('created_at')
        batch.drop_column('operational_status')
        batch.drop_column('integration_config')
        batch.drop_column('code')
    with op.batch_alter_table('parking_lots') as batch:
        batch.drop_constraint('uq_parking_lots_campus_code', type_='unique')
        batch.drop_column('is_active')
        batch.drop_column('description')
        batch.drop_column('code')
    with op.batch_alter_table('campuses') as batch:
        batch.drop_constraint('uq_campuses_code', type_='unique')
        batch.drop_column('is_active')
        batch.drop_column('description')
        batch.drop_column('code')
