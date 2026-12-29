"""Add work_interactions table for like/bookmark metadata and bidirectional sync."""

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_SYNC_STATUSES = (
    "('synced', 'local_only', 'pending_sync', 'sync_failed', 'upstream_unavailable')"
)


def upgrade() -> None:
    op.create_table(
        "work_interactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "work_id",
            sa.Integer(),
            sa.ForeignKey("works.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("liked", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("bookmarked", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("liked_updated_at", sa.Text(), nullable=True),
        sa.Column("bookmarked_updated_at", sa.Text(), nullable=True),
        sa.Column("liked_sync_status", sa.Text(), nullable=False, server_default="local_only"),
        sa.Column("bookmarked_sync_status", sa.Text(), nullable=False, server_default="local_only"),
        sa.Column("liked_synced_at", sa.Text(), nullable=True),
        sa.Column("bookmarked_synced_at", sa.Text(), nullable=True),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("liked IN (0, 1)", name="ck_work_interactions_liked"),
        sa.CheckConstraint("bookmarked IN (0, 1)", name="ck_work_interactions_bookmarked"),
        sa.CheckConstraint(
            f"liked_sync_status IN {_SYNC_STATUSES}",
            name="ck_work_interactions_liked_sync_status",
        ),
        sa.CheckConstraint(
            f"bookmarked_sync_status IN {_SYNC_STATUSES}",
            name="ck_work_interactions_bookmarked_sync_status",
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "uq_work_interactions_account_work",
        "work_interactions",
        ["account_id", "work_id"],
        unique=True,
        sqlite_where=sa.text("account_id IS NOT NULL"),
    )
    op.create_index(
        "uq_work_interactions_global_work",
        "work_interactions",
        ["work_id"],
        unique=True,
        sqlite_where=sa.text("account_id IS NULL"),
    )
    op.create_index("idx_work_interactions_work", "work_interactions", ["work_id", "account_id"])
    op.create_index(
        "idx_work_interactions_account_liked",
        "work_interactions",
        ["account_id", "liked", "work_id"],
        sqlite_where=sa.text("liked = 1"),
    )
    op.create_index(
        "idx_work_interactions_account_bookmarked",
        "work_interactions",
        ["account_id", "bookmarked", "work_id"],
        sqlite_where=sa.text("bookmarked = 1"),
    )

    # Backfill existing like/bookmark relations into work_interactions.
    # For unavailable works, preserve stored like/bookmark status as authoritative locally.
    op.execute(
        sa.text(
            """
            INSERT INTO work_interactions (
                account_id,
                work_id,
                liked,
                bookmarked,
                liked_updated_at,
                bookmarked_updated_at,
                liked_sync_status,
                bookmarked_sync_status,
                liked_synced_at,
                bookmarked_synced_at,
                created_at,
                updated_at
            )
            SELECT
                wr.account_id,
                wr.work_id,
                MAX(
                    CASE
                        WHEN wr.source_type = 'like'
                         AND (wr.state = 'present' OR w.availability != 'active')
                        THEN 1
                        ELSE 0
                    END
                ) AS liked,
                MAX(
                    CASE
                        WHEN wr.source_type = 'bookmark'
                         AND (wr.state = 'present' OR w.availability != 'active')
                        THEN 1
                        ELSE 0
                    END
                ) AS bookmarked,
                MAX(CASE WHEN wr.source_type = 'like' THEN wr.last_seen_at END) AS liked_updated_at,
                MAX(CASE WHEN wr.source_type = 'bookmark' THEN wr.last_seen_at END) AS bookmarked_updated_at,
                CASE
                    WHEN MAX(CASE WHEN wr.source_type = 'like' THEN 1 ELSE 0 END) = 0 THEN 'local_only'
                    WHEN w.availability != 'active' THEN 'upstream_unavailable'
                    ELSE 'synced'
                END AS liked_sync_status,
                CASE
                    WHEN MAX(CASE WHEN wr.source_type = 'bookmark' THEN 1 ELSE 0 END) = 0 THEN 'local_only'
                    WHEN w.availability != 'active' THEN 'upstream_unavailable'
                    ELSE 'synced'
                END AS bookmarked_sync_status,
                MAX(
                    CASE
                        WHEN wr.source_type = 'like' AND w.availability = 'active'
                        THEN wr.last_seen_at
                    END
                ) AS liked_synced_at,
                MAX(
                    CASE
                        WHEN wr.source_type = 'bookmark' AND w.availability = 'active'
                        THEN wr.last_seen_at
                    END
                ) AS bookmarked_synced_at,
                MIN(wr.first_seen_at) AS created_at,
                MAX(wr.last_seen_at) AS updated_at
            FROM work_relations AS wr
            JOIN works AS w ON w.id = wr.work_id
            WHERE wr.account_id IS NOT NULL
              AND wr.source_type IN ('like', 'bookmark')
            GROUP BY wr.account_id, wr.work_id
            """
        )
    )


def downgrade() -> None:
    op.drop_table("work_interactions")
