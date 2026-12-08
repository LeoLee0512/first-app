from __future__ import annotations

import io
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mechanics_mvp.auth import (
    AuthConfig,
    AuthConflictError,
    AuthCsrfError,
    AuthInvalidCredentialsError,
    AuthRateLimitError,
    AuthService,
    AuthValidationError,
    AvatarUpload,
)
from mechanics_mvp.database import Database


class AuthServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.database = Database(f"sqlite:///{(root / 'auth.db').as_posix()}")
        self.database.migrate()
        self.service = AuthService(
            self.database,
            AuthConfig(
                avatar_root=root / "avatars",
                audit_secret=b"test-audit-secret-with-enough-entropy",
                session_ttl=timedelta(hours=1),
                login_window=timedelta(minutes=15),
                login_username_limit=3,
                login_address_limit=10,
                registration_window=timedelta(hours=1),
                registration_address_limit=5,
            ),
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    @staticmethod
    def _png_bytes() -> bytes:
        buffer = io.BytesIO()
        Image.new("RGB", (32, 32), (20, 40, 60)).save(buffer, format="PNG")
        return buffer.getvalue()

    def _register(self, username: str = "student01"):
        return self.service.register(
            username=username,
            password="correct-horse-battery",
            display_name="结构力学同学",
            remote_address="127.0.0.1",
        )

    def test_migration_creates_required_auth_tables(self) -> None:
        rows = self.database.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = ?",
            ("table",),
        )
        names = {row["name"] for row in rows}
        self.assertTrue(
            {
                "users",
                "sessions",
                "roles",
                "login_attempts",
                "schema_migrations",
            }.issubset(names)
        )
        # v1.5.1 dropped the membership tables; no plan, entitlement or invite data remains.
        self.assertTrue(
            {
                "entitlements",
                "subscription_plans",
                "user_entitlements",
                "role_entitlements",
                "internal_access_grants",
                "pinn_waitlist",
            }.isdisjoint(names)
        )
        role_names = {row["name"] for row in self.database.fetch_all("SELECT name FROM roles")}
        self.assertEqual(role_names, {"free", "admin"})

    def test_registration_hashes_password_and_issues_revocable_session(self) -> None:
        issued = self._register()
        row = self.database.fetch_one(
            "SELECT username, password_hash, display_name, role FROM users WHERE id = ?",
            (issued.user.id,),
        )
        self.assertIsNotNone(row)
        self.assertEqual(row["username"], "student01")
        self.assertEqual(row["display_name"], "结构力学同学")
        self.assertEqual(row["role"], "free")
        self.assertTrue(row["password_hash"].startswith("$argon2id$"))
        self.assertNotIn("correct-horse-battery", row["password_hash"])
        self.assertGreater(len(issued.session_token), 40)
        self.assertGreater(len(issued.csrf_token), 40)

        stored_session = self.database.fetch_one(
            "SELECT token_hash, csrf_token_hash, revoked_at FROM sessions WHERE user_id = ?",
            (issued.user.id,),
        )
        self.assertNotEqual(stored_session["token_hash"], issued.session_token)
        self.assertNotEqual(stored_session["csrf_token_hash"], issued.csrf_token)
        self.assertIsNone(stored_session["revoked_at"])

    def test_duplicate_registration_is_rejected(self) -> None:
        self._register()
        with self.assertRaises(AuthConflictError):
            self._register()

    def test_login_uses_same_generic_error_for_missing_user_and_bad_password(self) -> None:
        self._register()
        messages = []
        for username, password in (
            ("student01", "definitely-wrong"),
            ("missing-user", "definitely-wrong"),
        ):
            with self.assertRaises(AuthInvalidCredentialsError) as captured:
                self.service.login(
                    username=username,
                    password=password,
                    remote_address=f"192.0.2.{len(messages) + 1}",
                )
            messages.append(str(captured.exception))
        self.assertEqual(messages[0], messages[1])

    def test_login_rate_limit_uses_hashed_audit_subjects(self) -> None:
        self._register()
        for _ in range(3):
            with self.assertRaises(AuthInvalidCredentialsError):
                self.service.login(
                    username="student01",
                    password="wrong-password",
                    remote_address="198.51.100.4",
                )
        with self.assertRaises(AuthRateLimitError):
            self.service.login(
                username="student01",
                password="wrong-password",
                remote_address="198.51.100.4",
            )
        attempts = self.database.fetch_all(
            "SELECT subject_hash, address_hash FROM login_attempts WHERE kind = ?",
            ("login",),
        )
        self.assertTrue(attempts)
        serialized = repr(attempts)
        self.assertNotIn("student01", serialized)
        self.assertNotIn("198.51.100.4", serialized)
        self.assertNotIn("wrong-password", serialized)

    def test_concurrent_login_failures_cannot_bypass_the_rate_limit(self):
        """The old check-then-act gate let 12 parallel wrong passwords
        through with zero 429s; the reservation must serialize them."""
        self._register()
        barrier = threading.Barrier(12)

        def attempt(_: int) -> str:
            barrier.wait()
            try:
                self.service.login(
                    username="student01",
                    password="wrong-password",
                    remote_address="198.51.100.4",
                )
                return "ok"
            except AuthRateLimitError:
                return "limited"
            except AuthInvalidCredentialsError:
                return "invalid"

        with ThreadPoolExecutor(max_workers=12) as pool:
            outcomes = list(pool.map(attempt, range(12)))

        # login_username_limit = 3: exactly three attempts may verify,
        # every further concurrent attempt must be rate-limited.
        self.assertEqual(outcomes.count("invalid"), 3)
        self.assertEqual(outcomes.count("limited"), 9)
        self.assertNotIn("ok", outcomes)

    def test_concurrent_registrations_cannot_bypass_the_address_limit(self):
        barrier = threading.Barrier(12)

        def attempt(index: int) -> str:
            barrier.wait()
            try:
                self.service.register(
                    username=f"burst{index:02d}",
                    password="correct-horse-battery",
                    display_name=f"U{index}",
                    remote_address="203.0.113.7",
                )
                return "ok"
            except AuthRateLimitError:
                return "limited"

        with ThreadPoolExecutor(max_workers=12) as pool:
            outcomes = list(pool.map(attempt, range(12)))

        # registration_address_limit = 5, counting successes and failures.
        self.assertEqual(outcomes.count("ok"), 5)
        self.assertEqual(outcomes.count("limited"), 7)

    def test_session_refresh_preserves_csrf_and_logout_revokes_session(self) -> None:
        issued = self._register()
        view = self.service.session(issued.session_token)
        self.assertIsNotNone(view)
        self.assertEqual(view.csrf_token, issued.csrf_token)
        self.assertEqual(view.user.username, "student01")

        self.service.logout(issued.session_token, view.csrf_token)
        self.assertIsNone(self.service.session(issued.session_token))

    def test_profile_and_password_changes_require_valid_csrf_and_old_password(self) -> None:
        issued = self._register()
        with self.assertRaises(AuthCsrfError):
            self.service.update_profile(
                issued.session_token,
                "invalid-csrf",
                display_name="新昵称",
            )

        updated = self.service.update_profile(
            issued.session_token,
            issued.csrf_token,
            display_name="新昵称",
        )
        self.assertEqual(updated.display_name, "新昵称")

        with self.assertRaises(AuthInvalidCredentialsError):
            self.service.change_password(
                issued.session_token,
                issued.csrf_token,
                current_password="wrong-old-password",
                new_password="new-correct-horse-battery",
            )

        rotated = self.service.change_password(
            issued.session_token,
            issued.csrf_token,
            current_password="correct-horse-battery",
            new_password="new-correct-horse-battery",
        )
        self.assertNotEqual(rotated.session_token, issued.session_token)
        self.assertIsNone(self.service.session(issued.session_token))
        logged_in = self.service.login(
            username="student01",
            password="new-correct-horse-battery",
            remote_address="127.0.0.1",
        )
        self.assertEqual(logged_in.user.id, issued.user.id)

    def test_avatar_validation_checks_name_mime_content_and_safe_path(self) -> None:
        issued = self._register()
        avatar = AvatarUpload(
            filename="portrait.png",
            content_type="image/png",
            data=self._png_bytes(),
        )
        user = self.service.update_avatar(
            issued.session_token,
            issued.csrf_token,
            avatar,
        )
        self.assertTrue(user.avatar_path.endswith(".png"))
        avatar_file = self.service.avatar_file(user.avatar_path)
        self.assertTrue(avatar_file.is_file())
        self.assertTrue(avatar_file.is_relative_to(self.service.config.avatar_root.resolve()))

        for invalid in (
            AvatarUpload("../../escape.png", "image/png", self._png_bytes()),
            AvatarUpload("portrait.jpg", "image/jpeg", self._png_bytes()),
            AvatarUpload("portrait.png", "image/png", b"not-an-image"),
        ):
            with self.subTest(filename=invalid.filename, content_type=invalid.content_type):
                with self.assertRaises(AuthValidationError):
                    self.service.update_avatar(
                        issued.session_token,
                        issued.csrf_token,
                        invalid,
                    )

    def test_avatar_validation_maps_decompression_bomb_and_syntax_errors_to_validation_error(self) -> None:
        from unittest.mock import patch

        issued = self._register()
        valid_bytes = self._png_bytes()
        for err in (Image.DecompressionBombError("bomb"), SyntaxError("bad chunk"), EOFError("truncated")):
            with self.subTest(error=type(err).__name__):
                with patch("mechanics_mvp.auth.Image.open", side_effect=err):
                    with self.assertRaises(AuthValidationError):
                        self.service.update_avatar(
                            issued.session_token,
                            issued.csrf_token,
                            AvatarUpload("p.png", "image/png", valid_bytes),
                        )

    def test_session_throttles_last_seen_writes_and_prunes_expired_records(self) -> None:
        from datetime import datetime, timezone
        from unittest.mock import patch

        now_box = [datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)]
        root = Path(self.temp_dir.name)
        clock_service = AuthService(
            self.database,
            AuthConfig(
                avatar_root=root / "avatars",
                audit_secret=b"test-audit-secret-with-enough-entropy",
                session_ttl=timedelta(hours=1),
                login_window=timedelta(minutes=15),
                registration_window=timedelta(hours=1),
            ),
            now=lambda: now_box[0],
        )
        issued = clock_service.register(
            username="clockuser",
            password="correct-horse-battery",
            display_name="时钟测试",
            remote_address="198.51.100.88",
        )
        # Immediate session read within 60s touch window should not perform an UPDATE write
        real_execute_on = self.database.execute_on
        writes: list[str] = []

        def spy_execute(conn, stmt, params=()):
            if "UPDATE sessions SET last_seen_at" in stmt:
                writes.append(stmt)
            return real_execute_on(conn, stmt, params)

        now_box[0] += timedelta(seconds=10)
        with patch.object(self.database, "execute_on", side_effect=spy_execute):
            view = clock_service.session(issued.session_token)
        self.assertIsNotNone(view)
        self.assertEqual(len(writes), 0)

        # After 65s, last_seen_at IS refreshed
        now_box[0] += timedelta(seconds=65)
        with patch.object(self.database, "execute_on", side_effect=spy_execute):
            view2 = clock_service.session(issued.session_token)
        self.assertIsNotNone(view2)
        self.assertEqual(len(writes), 1)

        # Advance past session_ttl + retention window so old session & attempts are expired/stale
        now_box[0] += timedelta(days=2)
        fresh = clock_service.login(
            username="clockuser",
            password="correct-horse-battery",
            remote_address="198.51.100.88",
        )
        self.assertNotEqual(fresh.session_token, issued.session_token)
        remaining_sessions = self.database.fetch_all(
            "SELECT id FROM sessions WHERE user_id = ?",
            (issued.user.id,),
        )
        self.assertEqual(len(remaining_sessions), 1)
        remaining_attempts = self.database.fetch_all("SELECT id, attempted_at FROM login_attempts")
        self.assertEqual(len(remaining_attempts), 1)


if __name__ == "__main__":
    unittest.main()
