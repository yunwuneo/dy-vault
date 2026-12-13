"""Add account quiet hours columns."""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "quiet_hours_enabled",
            sa.Integer(),
            sa.CheckConstraint(
                "quiet_hours_enabled IN (0, 1)",
                name="ck_accounts_quiet_hours_enabled",
            ),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "accounts",
        sa.Column(
            "quiet_hours_json",
            sa.Text(),
            nullable=False,
            server_default="[]",
        ),
    )
    op.add_column(
        "accounts",
        sa.Column(
            "quiet_hours_tz_offset_minutes",
            sa.Integer(),
            sa.CheckConstraint(
                "quiet_hours_tz_offset_minutes BETWEEN -720 AND 840",
                name="ck_accounts_quiet_hours_tz_offset",
            ),
            nullable=False,
            server_default=sa.text("480"),
        ),
    )


def downgrade() -> None:
    op.drop_column("accounts", "quiet_hours_tz_offset_minutes")
    op.drop_column("accounts", "quiet_hours_json")
    op.drop_column("accounts", "quiet_hours_enabled")
