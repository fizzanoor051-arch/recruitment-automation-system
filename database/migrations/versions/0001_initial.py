"""initial schema

Revision ID: 0001
Revises:
"""
from alembic import op

from backend import models  # noqa: F401  (registers tables)
from backend.database import Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Creates every table defined in backend/models.py. Later schema changes: `alembic revision --autogenerate`.
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
