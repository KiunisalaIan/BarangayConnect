"""Automatic database setup must never take the live site down: no DDL when the schema is current,
no waiting behind busy tables or another instance, and it runs before anything else touches the DB."""
import time

import pytest
from sqlalchemy import create_engine, text

from bcapp import cli, create_app
from bcapp.config import normalize_db_url
from bcapp.extensions import db

from .test_flow import TEST_DB, app, login, user  # noqa: F401
from bcapp import models as m


def test_current_schema_is_left_alone(app):
    with db.engine.connect() as conn:
        assert cli.schema_is_current(conn)
    assert cli.init_schema(wait=False) is False
    assert cli.setup(wait=False).startswith("schema current")


def test_missing_column_is_added(app):
    with db.engine.begin() as conn:
        conn.execute(text("ALTER TABLE resources DROP COLUMN verification_note"))
    with db.engine.connect() as conn:
        assert not cli.schema_is_current(conn)
    assert cli.init_schema(wait=False) is True
    with db.engine.connect() as conn:
        assert cli.schema_is_current(conn)


def test_busy_tables_make_setup_give_up_quickly(app):
    with db.engine.begin() as conn:
        conn.execute(text("ALTER TABLE resources DROP COLUMN verification_note"))
    other = create_engine(normalize_db_url(TEST_DB))
    with other.connect() as busy:
        busy.execute(text("SELECT count(*) FROM users"))  # open transaction holding a lock on users
        start = time.monotonic()
        with pytest.raises(Exception, match="lock timeout"):
            cli.init_schema(wait=False)
        assert time.monotonic() - start < 15
        busy.rollback()
    other.dispose()


def test_another_instance_setting_up_is_not_waited_for(app):
    with db.engine.begin() as conn:
        conn.execute(text("ALTER TABLE resources DROP COLUMN verification_note"))
    other = create_engine(normalize_db_url(TEST_DB))
    with other.connect() as holder:
        holder.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": cli.SETUP_LOCK_ID})
        with pytest.raises(cli.SetupBusy):
            cli.init_schema(wait=False)
        holder.rollback()
    other.dispose()


def test_auto_setup_runs_first_and_never_breaks_a_page(app, monkeypatch):
    live = create_app({"WTF_CSRF_ENABLED": False, "AUTO_SETUP": True,
                       "SQLALCHEMY_DATABASE_URI": normalize_db_url(TEST_DB)})
    calls = []

    def failing_setup(**kw):
        calls.append(kw)
        raise RuntimeError("canceling statement due to lock timeout")

    monkeypatch.setattr(cli, "setup", failing_setup)
    with live.app_context():
        c = live.test_client()
        assert c.get("/login").status_code == 200  # the page still loads
        assert c.get("/login").status_code == 200
    assert len(calls) == 1 and calls[0]["wait"] is False  # backs off instead of retrying every request
    assert live.before_request_funcs[None][0].__name__ == "_ensure_setup"
