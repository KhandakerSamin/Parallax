"""scripts/create_user.py: checks the password rules and refuses duplicate accounts."""

import sys

import pytest
from scripts import create_user
from sqlalchemy import select

from app.core.security import verify_password
from app.models import Role, User

ARGS = ["create_user", "--name", " Samin ", "--email", "Samin@DIU.edu.bd", "--university-id", "221-35-900"]


@pytest.fixture
def run(session_factory, monkeypatch):
    monkeypatch.setattr(create_user, "SessionLocal", session_factory)

    def _run(*extra, password="Parallax#2026"):
        monkeypatch.setattr(sys, "argv", [*ARGS, *extra])
        monkeypatch.setenv("NEW_USER_PASSWORD", password)
        return create_user.main()

    return _run


def test_creates_an_admin_with_a_hashed_password(run, session_factory):
    assert run("--role", "admin") == 0
    with session_factory() as db:
        user = db.scalar(select(User))
    assert user.email == "samin@diu.edu.bd"
    assert user.name == "Samin"
    assert user.role == Role.admin
    assert user.password_hash != "Parallax#2026"
    assert verify_password("Parallax#2026", user.password_hash)


def test_weak_password_is_refused(run, session_factory, capsys):
    assert run("--role", "admin", password="short") == 1
    assert capsys.readouterr().err
    with session_factory() as db:
        assert db.scalar(select(User)) is None


def test_duplicate_email_or_id_is_refused(run, capsys):
    assert run("--role", "student") == 0
    assert run("--role", "admin") == 1
    assert "already exists" in capsys.readouterr().err
