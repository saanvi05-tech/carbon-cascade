import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Use a temp DB for accounts.
_tmp = tempfile.mkdtemp()
os.environ["CARBON_CASCADE_DB"] = _tmp
import accounts  # noqa: E402

accounts.DB_PATH = Path(_tmp) / "accounts.db"


def test_create_and_authenticate():
    accounts.init_db()
    user = accounts.create_user("test@example.com", "a-very-strong-password-123")
    assert user["role"] == "viewer"
    assert user["active"] is True
    authed = accounts.authenticate("test@example.com", "a-very-strong-password-123")
    assert authed is not None
    assert authed["email"] == "test@example.com"


def test_wrong_password():
    accounts.init_db()
    accounts.create_user("test2@example.com", "a-very-strong-password-123")
    assert accounts.authenticate("test2@example.com", "wrong-password") is None


def test_set_role_and_active():
    accounts.init_db()
    user = accounts.create_user("test3@example.com", "a-very-strong-password-123")
    assert accounts.set_role(user["id"], "admin") is True
    assert accounts.set_active(user["id"], False) is True
    assert accounts.authenticate("test3@example.com", "a-very-strong-password-123") is None


def test_change_password():
    accounts.init_db()
    user = accounts.create_user("test4@example.com", "a-very-strong-password-123")
    assert accounts.change_password(user["id"], "a-very-strong-password-123", "new-strong-password-456") is True
    assert accounts.authenticate("test4@example.com", "new-strong-password-456") is not None
    assert accounts.authenticate("test4@example.com", "a-very-strong-password-123") is None
