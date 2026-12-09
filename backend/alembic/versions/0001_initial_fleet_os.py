"""Initial THE BIN Fleet OS schema including Admin Config, Teams, Attendance, Idle, SLA, Reconciliation, and Ledgers."""

from alembic import op
from app.db.base import Base
import app.models  # noqa: F401

revision = "0001_fleet_os"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
