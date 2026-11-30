"""Garante que o schema do Alembic é equivalente ao do Flyway (V1..V8)."""

from sqlalchemy import inspect, text

from app.core.database import engine

EXPECTED_TABLES = {
    "users",
    "workouts",
    "workout_tags",
    "exercises",
    "set_data",
    "workout_sessions",
    "body_photos",
    "workout_generation_jobs",
    "body_measurements",
    "body_weight_goals",
}

EXPECTED_INDEXES = {
    "idx_workout_sessions_user_date",
    "idx_body_photos_user_date",
    "idx_workout_generation_jobs_user_created",
    "idx_body_measurements_user_date",
    "idx_body_weight_goals_user_created",
}


async def _inspect(fn):
    async with engine.connect() as conn:
        return await conn.run_sync(lambda sync_conn: fn(inspect(sync_conn)))


async def test_all_tables_exist():
    tables = await _inspect(lambda i: set(i.get_table_names()))

    assert EXPECTED_TABLES <= tables


async def test_users_columns():
    cols = await _inspect(lambda i: {c["name"]: c for c in i.get_columns("users")})

    assert set(cols) == {
        "id", "name", "email", "password", "google_id",
        "refresh_token", "refresh_token_expiry", "reset_token", "reset_token_expiry",
        "token_version",  # só no FastAPI (migration 0002, M3)
    }  # fmt: skip
    assert cols["email"]["nullable"] is False
    assert cols["password"]["nullable"] is True
    assert cols["token_version"]["nullable"] is False


async def test_token_version_defaults_to_zero_on_raw_insert():
    # Linhas inseridas sem o ORM (ou existentes antes da 0002) ficam com 0.
    async with engine.begin() as conn:
        version = (
            await conn.execute(
                text(
                    "INSERT INTO users (name, email) VALUES ('t', 'tv@test.dev') "
                    "RETURNING token_version"
                )
            )
        ).scalar_one()
        await conn.execute(text("DELETE FROM users WHERE email = 'tv@test.dev'"))
    assert version == 0


async def test_indexes_exist():
    found = await _inspect(
        lambda i: {ix["name"] for t in EXPECTED_TABLES for ix in i.get_indexes(t)}
    )

    assert EXPECTED_INDEXES <= found


async def test_foreign_keys_cascade_on_delete():
    result = await _inspect(
        lambda i: {
            t: [fk["options"].get("ondelete") for fk in i.get_foreign_keys(t)]
            for t in EXPECTED_TABLES - {"users"}
        }
    )

    for table, ondeletes in result.items():
        assert ondeletes, f"{table} sem FK"
        assert all(o == "CASCADE" for o in ondeletes), table


async def test_workout_tags_has_no_primary_key():
    pk = await _inspect(lambda i: i.get_pk_constraint("workout_tags")["constrained_columns"])

    assert pk == []


async def test_defaults_applied_on_insert():
    async with engine.begin() as conn:
        uid = (
            await conn.execute(
                text("INSERT INTO users (name, email) VALUES ('t', 'schema@test.dev') RETURNING id")
            )
        ).scalar_one()
        status = (
            await conn.execute(
                text(
                    "INSERT INTO workout_generation_jobs (user_id, request_params) "
                    "VALUES (:u, '{}') RETURNING status"
                ),
                {"u": uid},
            )
        ).scalar_one()
        await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})

    assert status == "PENDING"


async def test_every_table_hangs_off_users_with_cascade():
    """A limpeza do conftest usa DELETE FROM users; toda tabela precisa cascatear a partir dela."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT c.conrelid::regclass::text, c.confdeltype::text "
                "FROM pg_constraint c WHERE c.contype = 'f'"
            )
        )
        fks = {(table, deltype) for table, deltype in rows}
    assert fks, "esperava FKs no schema"
    assert all(deltype == "c" for _, deltype in fks)
    referencing = {table for table, _ in fks}
    assert EXPECTED_TABLES - {"users"} == referencing
