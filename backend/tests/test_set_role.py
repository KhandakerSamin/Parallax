"""scripts/set_role.py: changes the role of an existing account and reactivates it."""

import sys

import pytest
from scripts import set_role
from sqlalchemy import select

from app.core.security import hash_password
from app.models import Role, User


@pytest.fixture
def run(session_factory, monkeypatch):
    monkeypatch.setattr(set_role, "SessionLocal", session_factory)

    def _run(email, role):
        monkeypatch.setattr(sys, "argv", ["set_role", "--email", email, "--role", role])
        return set_role.main()

    return _run


@pytest.fixture
def student(session_factory):
    with session_factory() as db:
        db.add(
            User(
                name="Student",
                email="student@diu.edu.bd",
                university_id="221-35-001",
                role=Role.student,
                department="Software Engineering",
                password_hash=hash_password("Parallax#2026"),
                is_active=False,
            )
        )
        db.commit()


def test_promotes_and_reactivates(run, student, session_factory, capsys):
    assert run(" Student@DIU.edu.bd ", "super_admin") == 0
    assert "student -> super_admin" in capsys.readouterr().out
    with session_factory() as db:
        user = db.scalar(select(User))
    assert user.role == Role.super_admin
    assert user.is_active


def test_unknown_email_is_refused(run, student, capsys):
    assert run("nobody@diu.edu.bd", "admin") == 1
    assert "No account uses" in capsys.readouterr().err
