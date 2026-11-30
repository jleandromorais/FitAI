"""initial schema (equivalente ao Flyway V1..V8 do Spring)

Revision ID: 0001
Revises:
Create Date: 2026-11-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password", sa.String(255)),
        sa.Column("google_id", sa.String(255), unique=True),
        sa.Column("refresh_token", sa.String(512)),
        sa.Column("refresh_token_expiry", sa.DateTime),
        sa.Column("reset_token", sa.String(512)),
        sa.Column("reset_token_expiry", sa.DateTime),
    )

    op.create_table(
        "workouts",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("code", sa.String(2), nullable=False),
        sa.Column("schedule", sa.String(255)),
    )

    # Sem PK, igual ao Spring (@ElementCollection).
    op.create_table(
        "workout_tags",
        sa.Column(
            "workout_id",
            sa.BigInteger,
            sa.ForeignKey("workouts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tag", sa.String(255), nullable=False),
    )

    op.create_table(
        "exercises",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "workout_id",
            sa.BigInteger,
            sa.ForeignKey("workouts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("muscle", sa.String(255)),
        sa.Column("rest_seconds", sa.Integer),
        sa.Column("position", sa.Integer),
    )

    op.create_table(
        "set_data",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "exercise_id",
            sa.BigInteger,
            sa.ForeignKey("exercises.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reps", sa.Integer),
        sa.Column("weight", sa.Float),
        sa.Column("done", sa.Boolean),
        sa.Column("prev", sa.Float),
        sa.Column("position", sa.Integer),
    )

    op.create_table(
        "workout_sessions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "workout_id",
            sa.BigInteger,
            sa.ForeignKey("workouts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("executed_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("duration_minutes", sa.Integer),
        sa.Column("sets_completed", sa.Integer),
        sa.Column("total_volume", sa.Float),
    )
    op.create_index(
        "idx_workout_sessions_user_date",
        "workout_sessions",
        ["user_id", sa.text("executed_at DESC")],
    )

    op.create_table(
        "body_photos",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("muscle_group", sa.String(50), nullable=False),
        sa.Column("photo_url", sa.Text, nullable=False),
        sa.Column("captured_at", sa.Date, nullable=False, server_default=sa.text("CURRENT_DATE")),
    )
    op.create_index(
        "idx_body_photos_user_date", "body_photos", ["user_id", sa.text("captured_at DESC")]
    )

    op.create_table(
        "workout_generation_jobs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("request_params", sa.Text, nullable=False),
        sa.Column("result_json", sa.Text),
        sa.Column("error_message", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "idx_workout_generation_jobs_user_created",
        "workout_generation_jobs",
        ["user_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "body_measurements",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("measured_at", sa.Date, nullable=False, server_default=sa.text("CURRENT_DATE")),
        sa.Column("weight_kg", sa.Float, nullable=False),
        sa.Column("height_cm", sa.Float),
        sa.Column("body_fat_pct", sa.Float),
        sa.Column("note", sa.String(280)),
    )
    op.create_index(
        "idx_body_measurements_user_date",
        "body_measurements",
        ["user_id", sa.text("measured_at DESC")],
    )

    op.create_table(
        "body_weight_goals",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("target_weight_kg", sa.Float, nullable=False),
        sa.Column("target_date", sa.Date),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "idx_body_weight_goals_user_created",
        "body_weight_goals",
        ["user_id", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    for table in (
        "body_weight_goals",
        "body_measurements",
        "workout_generation_jobs",
        "body_photos",
        "workout_sessions",
        "set_data",
        "exercises",
        "workout_tags",
        "workouts",
        "users",
    ):
        op.drop_table(table)
