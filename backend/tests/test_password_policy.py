"""Regression tests for the web-auth password policy (schemas/auth.py)."""

import pytest
from pydantic import ValidationError

# app.schemas.__init__ imports several schema modules in order; importing a
# single submodule first can trip a partially-initialised circular import.
import app.main  # noqa: F401
from app.schemas.auth import UserCreate, UserLogin


def test_register_rejects_password_shorter_than_minimum():
    with pytest.raises(ValidationError):
        UserCreate(email="candidate@example.com", password="a" * 9, full_name="Candidate")


def test_register_accepts_minimum_length_password():
    payload = UserCreate(email="candidate@example.com", password="a" * 10, full_name="Candidate")
    assert payload.password == "a" * 10


def test_register_rejects_oversized_password():
    with pytest.raises(ValidationError):
        UserCreate(email="candidate@example.com", password="a" * 129, full_name="Candidate")


def test_login_rejects_oversized_password_before_hashing():
    """An unbounded password would let callers inflate Argon2id cost per request."""
    with pytest.raises(ValidationError):
        UserLogin(email="candidate@example.com", password="a" * 129)
