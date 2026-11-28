"""scripts/seed_demo_users.py: creates the demo accounts once, resets them on request, never in production."""

import sys

import pytest
from scripts import seed_demo_users
from sqlalchemy import func, select

from app.core.security import verify_password
from app.models import User


class FakeSettings:
    def __init__(self, app_env):
        self.app_env = app_env


@pytest.fixture
def run(session_factory, monkeypatch):
    monkeypatch.setattr(seed_demo_users, "SessionLocal", session_factory)
    monkeypatch.setenv("DEMO_PASSWORD", "Parallax#2026")

    def _run(*extra, app_env="development"):
        monkeypatch.setattr(seed_demo_users, "get_settings", lambda: FakeSettings(app_env))
        monkeypatch.setattr(sys, "argv", ["seed_demo_users", *extra])
        return seed_demo_users.main()

    return _run


def count_users(session_factory):
    with session_factory() as db:
        return db.scalar(select(func.count()).select_from(User))


def test_creates_both_accounts_once(run, session_factory, capsys):
    assert run() == 0
    assert run() == 0
    assert count_users(session_factory) == 2
    assert capsys.readouterr().out.count("exists") == 2


def test_reset_restores_the_password_and_reactivates(run, session_factory, monkeypatch):
    run()
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "student@diu.edu.bd"))
        user.is_active = False
        user.password_hash = "changed"
        db.commit()

    assert run("--reset") == 0
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "student@diu.edu.bd"))
    assert user.is_active
    assert verify_password("Parallax#2026", user.password_hash)


def test_refuses_in_production(run, session_factory, capsys):
    assert run(app_env="production") == 1
    assert "Refusing" in capsys.readouterr().err
    assert count_users(session_factory) == 0
