"""Parent authentication using Argon2id password hashing and session timeout."""

from __future__ import annotations

import logging
import secrets
import time
from datetime import datetime, timedelta
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

from app.database.repositories import AuditLogRepository, ParentAuthRepository, SettingsRepository

logger = logging.getLogger(__name__)


class ParentAuthManager:
    """Handles Argon2id password hashing, verification, lockout, and admin session timeout."""

    MIN_PASSWORD_LENGTH = 8  # for new passwords; shorter existing ones keep working
    MAX_FAILED_ATTEMPTS = 5
    LOCKOUT_SECONDS = 60     # doubles with every further lockout
    MAX_LOCKOUT_SECONDS = 3600
    LOCKOUT_COUNT_KEY = "parent_lockout_count"
    SESSION_TIMEOUT_SECONDS = 600  # 10 minutes of inactivity

    RECOVERY_KEY = "parent_recovery_hash"
    # No 0/O, 1/I/L or U/V: the code is written down and typed by hand.
    RECOVERY_ALPHABET = "23456789ABCDEFGHJKMNPQRSTWXYZ"
    RECOVERY_LENGTH = 16

    def __init__(
        self,
        auth_repo: ParentAuthRepository,
        audit_repo: AuditLogRepository,
        settings_repo: SettingsRepository | None = None,
    ) -> None:
        self.auth_repo = auth_repo
        self.audit_repo = audit_repo
        self.settings_repo = settings_repo
        self._hasher = PasswordHasher(
            time_cost=3,
            memory_cost=65536,
            parallelism=2,
            hash_len=32,
            salt_len=16,
        )
        self._unlocked_until_monotonic: float = 0.0

    def is_configured(self) -> bool:
        return self.auth_repo.get() is not None

    def set_initial_password(self, password: str) -> None:
        self._require_length(password)
        hashed = self._hasher.hash(password)
        self.auth_repo.save_password_hash(hashed)
        self.audit_repo.log("parent_password_set", "Initial parent password configured.")

    def _require_length(self, password: str) -> None:
        if len(password) < self.MIN_PASSWORD_LENGTH:
            raise ValueError(f"The password needs at least {self.MIN_PASSWORD_LENGTH} characters.")

    def _lockout_count(self) -> int:
        stored = self.settings_repo.get(self.LOCKOUT_COUNT_KEY, 0) if self.settings_repo else 0
        return stored if isinstance(stored, int) and stored > 0 else 0

    def _set_lockout_count(self, count: int) -> None:
        if self.settings_repo is not None and count != self._lockout_count():
            self.settings_repo.set(self.LOCKOUT_COUNT_KEY, count)

    def has_recovery_code(self) -> bool:
        return bool(self.settings_repo and self.settings_repo.get(self.RECOVERY_KEY, ""))

    def create_recovery_code(self) -> str:
        """Replace the recovery code and return it once; only its hash is stored."""
        if self.settings_repo is None:
            raise RuntimeError("Recovery codes need a settings repository.")
        code = "".join(secrets.choice(self.RECOVERY_ALPHABET) for _ in range(self.RECOVERY_LENGTH))
        self.settings_repo.set(self.RECOVERY_KEY, self._hasher.hash(code))
        self.audit_repo.log("parent_recovery_code_created", "A new recovery code replaced the previous one.")
        return "-".join(code[start:start + 4] for start in range(0, len(code), 4))

    def reset_password_with_recovery_code(self, code: str, new_password: str) -> tuple[bool, Optional[int]]:
        """Set a new password; a used code becomes invalid.

        Wrong codes count towards the same lockout as wrong passwords.
        """
        self._require_length(new_password)
        stored = str(self.settings_repo.get(self.RECOVERY_KEY, "")) if self.settings_repo else ""
        if not stored:
            return False, None
        normalized = "".join(character for character in code.upper() if character.isalnum())
        ok, remaining = self._verify(stored, normalized)
        if not ok:
            return False, remaining
        self.settings_repo.set(self.RECOVERY_KEY, "")
        self.auth_repo.save_password_hash(self._hasher.hash(new_password))
        self.auth_repo.update_attempts(0, None)
        self.refresh_session()
        self.audit_repo.log("parent_password_recovered", "Parent password reset with the recovery code.")
        return True, None

    def verify_password(self, password: str) -> tuple[bool, Optional[int]]:
        """Verify parent password.

        Returns (success, lockout_remaining_seconds).
        """
        record = self.auth_repo.get()
        if record is None:
            return False, None
        ok, remaining = self._verify(record.password_hash, password)
        if not ok:
            return False, remaining

        # Rehash if Argon2 parameters upgraded
        if self._hasher.check_needs_rehash(record.password_hash):
            self.auth_repo.save_password_hash(self._hasher.hash(password))
        elif record.failed_attempts > 0 or record.locked_until is not None:
            self.auth_repo.update_attempts(0, None)

        self.refresh_session()
        self.audit_repo.log("parent_mode_unlocked", "Parent mode unlocked.")
        return True, None

    def _verify(self, stored_hash: str, secret: str) -> tuple[bool, Optional[int]]:
        """Compare a secret with its hash under the shared lockout rules."""
        record = self.auth_repo.get()
        if record is None:
            return False, None

        now = datetime.now()
        if record.locked_until:
            try:
                locked_dt = datetime.fromisoformat(record.locked_until)
                if now < locked_dt:
                    # A clock that was set back must not lock the parent out for years.
                    remaining = min(int((locked_dt - now).total_seconds()) + 1, self.MAX_LOCKOUT_SECONDS)
                    if locked_dt - now > timedelta(seconds=self.MAX_LOCKOUT_SECONDS):
                        limit = now + timedelta(seconds=self.MAX_LOCKOUT_SECONDS)
                        self.auth_repo.update_attempts(record.failed_attempts, limit.isoformat(timespec="seconds"))
                    return False, remaining
            except ValueError:
                pass

        try:
            self._hasher.verify(stored_hash, secret)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            attempts = record.failed_attempts + 1
            locked_until = None
            lock_rem = None
            if attempts >= self.MAX_FAILED_ATTEMPTS:
                earlier = self._lockout_count()
                lock_rem = min(self.LOCKOUT_SECONDS * 2 ** min(earlier, 10), self.MAX_LOCKOUT_SECONDS)
                locked_until = (now + timedelta(seconds=lock_rem)).isoformat(timespec="seconds")
                self._set_lockout_count(earlier + 1)
                attempts = 0
                self.audit_repo.log("parent_auth_lockout", "Too many failed password attempts.")
            self.auth_repo.update_attempts(attempts, locked_until)
            return False, lock_rem
        self._set_lockout_count(0)
        return True, None

    def change_password(self, current_password: str, new_password: str) -> bool:
        self._require_length(new_password)
        ok, _ = self.verify_password(current_password)
        if not ok:
            return False
        self.auth_repo.save_password_hash(self._hasher.hash(new_password))
        self.audit_repo.log("parent_password_changed", "Parent password updated.")
        return True

    def refresh_session(self) -> None:
        self._unlocked_until_monotonic = time.monotonic() + self.SESSION_TIMEOUT_SECONDS

    def is_unlocked(self) -> bool:
        return time.monotonic() < self._unlocked_until_monotonic

    def lock(self) -> None:
        if self.is_unlocked():
            self.audit_repo.log("parent_mode_locked", "Parent mode locked.")
        self._unlocked_until_monotonic = 0.0
