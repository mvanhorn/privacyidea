"""
Progress output and duplicate fido2_user_id warning tests for migration 7d4e9b2c1a3f
("v3.14: Add internaluserattribute table and migrate internal entries out of customuserattribute").
"""
import importlib
import json
import logging

import sqlalchemy as sa

MIGRATION = importlib.import_module("privacyidea.migrations.versions.7d4e9b2c1a3f_internaluserattribute")


def _create_tables(connection) -> None:
    connection.execute(sa.text(
        'CREATE TABLE customuserattribute ('
        'id INTEGER PRIMARY KEY AUTOINCREMENT, '
        'user_id VARCHAR(320), '
        'resolver VARCHAR(120), '
        'realm_id INTEGER, '
        '"Key" VARCHAR(255), '
        '"Value" TEXT, '
        '"Type" VARCHAR(100))'
    ))
    connection.execute(sa.text(
        'CREATE TABLE internaluserattribute ('
        'id INTEGER PRIMARY KEY AUTOINCREMENT, '
        'user_id VARCHAR(320), '
        'resolver VARCHAR(120), '
        'realm_id INTEGER, '
        '"Key" VARCHAR(255) NOT NULL, '
        '"Value" JSON, '
        'last_modified DATETIME, '
        'node VARCHAR(120), '
        'UNIQUE (user_id, resolver, realm_id, "Key"))'
    ))
    connection.commit()


def test_data_migration_prints_counts_and_preserves_data(capsys):
    engine = sa.create_engine("sqlite:///:memory:")
    try:
        with engine.connect() as connection:
            _create_tables(connection)
            connection.execute(sa.text(
                'INSERT INTO customuserattribute (user_id, resolver, realm_id, "Key", "Value", "Type") VALUES '
                "('u1', 'res1', 1, 'fido2_user_id', 'id-1', ''), "
                "('u2', 'res1', 1, 'fido2_user_id', 'id-2', ''), "
                "('u1', 'res1', 1, 'last_used_token_agent-a', 'push', 'pi_internal'), "
                "('u1', 'res1', 1, 'last_used_token_agent-b', 'totp', 'pi_internal')"
            ))
            connection.commit()

            MIGRATION._run_data_migration(connection)
            connection.commit()

            output = capsys.readouterr().out
            assert "Migrating 2 'fido2_user_id' rows" in output
            assert "Migrating 1 'last_used_token' rows" in output

            rows = {
                (r[0], r[1]): json.loads(r[2]) if isinstance(r[2], str) else r[2]
                for r in connection.execute(sa.text('SELECT user_id, "Key", "Value" FROM internaluserattribute'))
            }
            assert rows == {
                ("u1", "fido2_user_id"): "id-1",
                ("u2", "fido2_user_id"): "id-2",
                ("u1", "last_used_token"): {"agent-a": "push", "agent-b": "totp"},
            }
            remaining = connection.execute(sa.text("SELECT COUNT(*) FROM customuserattribute")).scalar()
            assert remaining == 0
    finally:
        engine.dispose()


def test_data_migration_warns_and_keeps_first_on_duplicate_fido2_user_id(caplog):
    engine = sa.create_engine("sqlite:///:memory:")
    try:
        with engine.connect() as connection:
            _create_tables(connection)
            connection.execute(sa.text(
                'INSERT INTO customuserattribute (user_id, resolver, realm_id, "Key", "Value", "Type") VALUES '
                "('u1', 'res1', 1, 'fido2_user_id', 'first-id', ''), "
                "('u1', 'res1', 1, 'fido2_user_id', 'second-id', ''), "
                "('u1', 'res1', 1, 'fido2_user_id', 'third-id', '')"
            ))
            connection.commit()

            with caplog.at_level(logging.WARNING, logger="alembic.runtime.migration"):
                MIGRATION._run_data_migration(connection)
            connection.commit()

            rows = connection.execute(
                sa.text('SELECT user_id, "Value" FROM internaluserattribute WHERE "Key" = \'fido2_user_id\'')
            ).fetchall()
            assert len(rows) == 1
            stored = json.loads(rows[0][1]) if isinstance(rows[0][1], str) else rows[0][1]
            assert stored == "first-id"
            remaining = connection.execute(sa.text("SELECT COUNT(*) FROM customuserattribute")).scalar()
            assert remaining == 0

            warnings = [
                r for r in caplog.records
                if r.name == "alembic.runtime.migration" and r.levelno == logging.WARNING
            ]
            assert len(warnings) == 2
            for record in warnings:
                assert "fido2_user_id" in record.message
                assert "u1" in record.message
    finally:
        engine.dispose()


def test_data_migration_prints_nothing_when_empty(capsys):
    engine = sa.create_engine("sqlite:///:memory:")
    try:
        with engine.connect() as connection:
            _create_tables(connection)
            MIGRATION._run_data_migration(connection)
            connection.commit()
            assert capsys.readouterr().out == ""
    finally:
        engine.dispose()
