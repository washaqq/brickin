"""Comprehensive Phase F1 tests for Discord & Telegram user webhook notifications."""

from __future__ import annotations

import datetime
import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import db
import integrations
import server

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"

VALID_DISCORD_URL = "https://discord.com/api/webhooks/123456789/abcdefTOKENxyz"
VALID_DISCORD_URL_2 = "https://canary.discord.com/api/webhooks/987654321/otherTOKEN"
VALID_TG_TOKEN = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
VALID_TG_CHAT_ID = "-1001234567890"


class _SessionClient:
    """Minimal stateful HTTP client with an independent cookie jar."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def _update_cookies(self, set_cookie_headers: list[str]) -> None:
        for hdr in set_cookie_headers:
            jar = SimpleCookie()
            jar.load(hdr)
            for name, morsel in jar.items():
                max_age = morsel["max-age"]
                val = urllib.parse.unquote(morsel.value)
                if (max_age is not None and str(max_age).strip() == "0") or val == "":
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value

    def raw(
        self,
        method: str,
        path: str,
        body: bytes | dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        headers: dict[str, str] = {"Connection": "close"}
        payload: bytes | None = None
        if isinstance(body, dict):
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif isinstance(body, bytes):
            payload = body
        if self.cookies and (not extra_headers or "Cookie" not in extra_headers):
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if extra_headers:
            headers.update(extra_headers)

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw_bytes = resp.read()
            self._update_cookies(resp.headers.get_all("Set-Cookie") or [])
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw_bytes
        finally:
            conn.close()

    def json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        status, _, raw_bytes = self.raw(method, path, body=body, extra_headers=extra_headers)
        if not raw_bytes:
            return status, {}
        return status, json.loads(raw_bytes.decode("utf-8"))

    def register(
        self,
        username: str,
        password: str,
        display_name: str = "",
        warehouse_name: str = "",
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {"username": username, "password": password}
        if display_name:
            payload["display_name"] = display_name
        if warehouse_name:
            payload["warehouse_name"] = warehouse_name
        return self.json("POST", "/api/auth/register", payload)

    def login(self, username: str, password: str) -> tuple[int, dict[str, Any]]:
        return self.json("POST", "/api/auth/login", {"username": username, "password": password})


class WebhookUnitTest(unittest.TestCase):
    """Unit tests for Discord URL SSRF validation and notification dispatch."""

    def test_validate_discord_webhook_url_rejects_invalid_and_ssrf_urls(self) -> None:
        invalid_urls = [
            "http://discord.com/api/webhooks/1/a",
            "https://localhost/api/webhooks/1/a",
            "https://127.0.0.1/api/webhooks/1/a",
            "https://evil.com/api/webhooks/1/a",
            "https://discord.com/api/v10/users/@me",
            "https://user:pass@discord.com/api/webhooks/1/a",
            "https://discord.com:8443/api/webhooks/1/a",
            "https://discord.com/api/webhooks/12345",
            "https://discord.com/api/webhooks/12345/",
            "",
            "   ",
            "https://discord.com/api/webhooks/12345/" + ("a" * 280),
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    integrations.validate_discord_webhook_url(url)

    def test_validate_discord_webhook_url_accepts_allowed_hosts(self) -> None:
        valid_urls = [
            "https://discord.com/api/webhooks/12345/abcdef",
            "https://discordapp.com/api/webhooks/12345/abcdef",
            "https://ptb.discord.com/api/webhooks/12345/abcdef",
            "https://canary.discord.com/api/webhooks/12345/abcdef",
        ]
        for url in valid_urls:
            with self.subTest(url=url):
                self.assertEqual(integrations.validate_discord_webhook_url(url), url)

    def test_dispatch_error_isolation_and_secret_redaction(self) -> None:
        def failing_discord(url: str, title: str, msg: str) -> dict[str, Any]:
            raise RuntimeError(f"Connection failed for {url}")

        def succeeding_telegram(token: str, chat_id: str, text: str) -> dict[str, Any]:
            self.assertEqual(token, VALID_TG_TOKEN)
            self.assertEqual(chat_id, VALID_TG_CHAT_ID)
            return {"ok": True, "channel": "telegram", "status": 200}

        res = integrations.dispatch_warehouse_notification(
            {
                "discord_webhook_url": VALID_DISCORD_URL,
                "telegram_bot_token": VALID_TG_TOKEN,
                "telegram_chat_id": VALID_TG_CHAT_ID,
            },
            "Alert",
            "Body",
            event_type="test",
            discord_sender=failing_discord,
            telegram_sender=succeeding_telegram,
        )
        self.assertTrue(res["sent"])
        by_ch = {c["channel"]: c for c in res["channels"]}
        self.assertFalse(by_ch["discord"]["ok"])
        self.assertTrue(by_ch["telegram"]["ok"])
        self.assertNotIn(VALID_DISCORD_URL, by_ch["discord"]["error"])
        self.assertIn("***", by_ch["discord"]["error"])

        # Also verify Telegram error redacts bot token
        def failing_telegram(token: str, chat_id: str, text: str) -> dict[str, Any]:
            return {"ok": False, "error": f"Bad request to bot{token}"}

        res2 = integrations.dispatch_warehouse_notification(
            {
                "discord_webhook_url": "",
                "telegram_bot_token": VALID_TG_TOKEN,
                "telegram_chat_id": VALID_TG_CHAT_ID,
            },
            "Alert",
            "Body",
            event_type="test",
            telegram_sender=failing_telegram,
        )
        self.assertFalse(res2["sent"])
        tg_err = res2["channels"][0]["error"]
        self.assertNotIn(VALID_TG_TOKEN, tg_err)
        self.assertIn("***", tg_err)


class WebhookApiTest(unittest.TestCase):
    """End-to-end HTTP API tests for webhook settings, dispatch, RBAC, and isolation."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "f1_test.db"
        self.cfg = server.AppConfig(
            db_path=self.db_path,
            public_dir=PUBLIC_DIR,
        )
        server.ensure_initialized(self.cfg)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def new_client(self) -> _SessionClient:
        return _SessionClient(self.port)

    def _setup_owner_and_users(
        self,
    ) -> tuple[_SessionClient, _SessionClient, _SessionClient, int, int]:
        owner = self.new_client()
        st, reg = owner.register("owner_f1", "OwnerPass1!", "Owner F1", "WH One")
        self.assertEqual(st, 201)
        wh1_id = int(reg["warehouse"]["id"])

        st, wh2 = owner.json("POST", "/api/warehouses", {"name": "WH Two"})
        self.assertEqual(st, 201)
        wh2_id = int(wh2["id"])

        # Switch back to WH1 and allow public registration for test users
        st, _ = owner.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)
        st, _ = owner.json("PUT", "/api/settings", {"allow_public_registration": True})
        self.assertEqual(st, 200)

        editor = self.new_client()
        st, _ = editor.register("editor_f1", "EditorPass1!", "Editor F1", "Editor Personal")
        self.assertEqual(st, 201)

        viewer = self.new_client()
        st, _ = viewer.register("viewer_f1", "ViewerPass1!", "Viewer F1", "Viewer Personal")
        self.assertEqual(st, 201)

        # Add editor & viewer to WH1
        st, _ = owner.json(
            "POST",
            f"/api/warehouses/{wh1_id}/members",
            {"username": "editor_f1", "role": "editor"},
        )
        self.assertEqual(st, 201)
        st, _ = owner.json(
            "POST",
            f"/api/warehouses/{wh1_id}/members",
            {"username": "viewer_f1", "role": "viewer"},
        )
        self.assertEqual(st, 201)

        st, _ = editor.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)
        st, _ = viewer.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)

        return owner, editor, viewer, wh1_id, wh2_id

    def test_settings_secret_masking_preserving_clearing_and_validation(self) -> None:
        c = self.new_client()

        # Invalid URL / chat ID rejected with 400
        for bad_url in (
            "http://discord.com/api/webhooks/1/a",
            "https://evil.com/api/webhooks/1/a",
            "https://127.0.0.1/api/webhooks/1/a",
            "https://discord.com/api/webhooks/12345",
        ):
            st, _ = c.json("PUT", "/api/settings", {"discord_webhook_url": bad_url})
            self.assertEqual(st, 400, f"Expected 400 for bad discord_webhook_url={bad_url!r}")

        for bad_chat in ("bad chat id!", "123/456", "a" * 65):
            st, _ = c.json("PUT", "/api/settings", {"telegram_chat_id": bad_chat})
            self.assertEqual(st, 400, f"Expected 400 for bad telegram_chat_id={bad_chat!r}")

        # Set valid secrets
        st, updated = c.json(
            "PUT",
            "/api/settings",
            {
                "webhooks_enabled": True,
                "webhook_on_missing": True,
                "discord_webhook_url": VALID_DISCORD_URL,
                "telegram_bot_token": VALID_TG_TOKEN,
                "telegram_chat_id": VALID_TG_CHAT_ID,
            },
        )
        self.assertEqual(st, 200)
        self.assertTrue(updated["has_discord_webhook"])
        self.assertTrue(updated["has_telegram_bot_token"])
        self.assertEqual(updated["telegram_chat_id"], VALID_TG_CHAT_ID)
        self.assertNotIn("discord_webhook_url", updated)
        self.assertNotIn("telegram_bot_token", updated)
        self.assertNotIn(VALID_DISCORD_URL, json.dumps(updated))
        self.assertNotIn(VALID_TG_TOKEN, json.dumps(updated))

        # GET /api/settings never leaks raw secrets
        st, fetched = c.json("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertTrue(fetched["has_discord_webhook"])
        self.assertTrue(fetched["has_telegram_bot_token"])
        self.assertNotIn("discord_webhook_url", fetched)
        self.assertNotIn("telegram_bot_token", fetched)

        # Omitted secrets preserve existing values
        st, preserved = c.json("PUT", "/api/settings", {"webhook_on_missing": False})
        self.assertEqual(st, 200)
        self.assertTrue(preserved["has_discord_webhook"])
        self.assertTrue(preserved["has_telegram_bot_token"])

        # __KEEP__ preserves existing values
        st, kept = c.json(
            "PUT",
            "/api/settings",
            {
                "discord_webhook_url": "__KEEP__",
                "telegram_bot_token": "__KEEP__",
            },
        )
        self.assertEqual(st, 200)
        self.assertTrue(kept["has_discord_webhook"])
        self.assertTrue(kept["has_telegram_bot_token"])

        # __CLEAR__ clears secrets
        st, cleared = c.json(
            "PUT",
            "/api/settings",
            {
                "discord_webhook_url": "__CLEAR__",
                "telegram_bot_token": "__CLEAR__",
            },
        )
        self.assertEqual(st, 200)
        self.assertFalse(cleared["has_discord_webhook"])
        self.assertFalse(cleared["has_telegram_bot_token"])

    def test_webhook_test_endpoint_and_rbac(self) -> None:
        owner, editor, viewer, _, _ = self._setup_owner_and_users()

        # Unconfigured -> 400
        st, _ = owner.json("POST", "/api/integrations/webhooks/test", {})
        self.assertEqual(st, 400)

        # Configure Discord webhook
        st, _ = owner.json(
            "PUT",
            "/api/settings",
            {"webhooks_enabled": True, "discord_webhook_url": VALID_DISCORD_URL},
        )
        self.assertEqual(st, 200)

        # Configured -> 200 with mocked dispatch
        fake_res = {"sent": True, "channels": [{"channel": "discord", "ok": True, "error": ""}]}
        with mock.patch(
            "integrations.dispatch_warehouse_notification", return_value=fake_res
        ) as m_dispatch:
            st, data = owner.json("POST", "/api/integrations/webhooks/test", {})
            self.assertEqual(st, 200)
            self.assertTrue(data["sent"])
            self.assertEqual(m_dispatch.call_count, 1)
            self.assertEqual(m_dispatch.call_args.kwargs.get("event_type"), "test")

        # Viewer forbidden -> 403
        st, _ = viewer.json("POST", "/api/integrations/webhooks/test", {})
        self.assertEqual(st, 403)

        # Editor forbidden -> 403 (default manage_integrations is False for editor)
        st, _ = editor.json("POST", "/api/integrations/webhooks/test", {})
        self.assertEqual(st, 403)

    def test_check_overdue_endpoint_and_rbac(self) -> None:
        owner, _, viewer, wh1_id, _ = self._setup_owner_and_users()

        # No overdue loans -> 200, overdue_count=0, sent=False
        st, res = owner.json("POST", "/api/integrations/webhooks/check-overdue", {})
        self.assertEqual(st, 200)
        self.assertEqual(res["overdue_count"], 0)
        self.assertFalse(res["sent"])

        # Seed a returned overdue loan (should be excluded) and an active overdue loan
        yesterday = (datetime.date.today() - datetime.timedelta(days=2)).isoformat()
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn = db.get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO loans (
                    warehouse_id, item_type, item_id, quantity, recipient_or_location,
                    loan_date, expected_return_date, status, notes, created_at
                ) VALUES (?, 'part', 'P-RET', 1, 'Alice', ?, ?, 'Returned', '', ?)
                """,
                (wh1_id, yesterday, yesterday, now_iso),
            )
            conn.commit()
        finally:
            conn.close()

        st, res_ret = owner.json("POST", "/api/integrations/webhooks/check-overdue", {})
        self.assertEqual(st, 200)
        self.assertEqual(res_ret["overdue_count"], 0)
        self.assertFalse(res_ret["sent"])

        conn = db.get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO loans (
                    warehouse_id, item_type, item_id, quantity, recipient_or_location,
                    loan_date, expected_return_date, status, notes, created_at
                ) VALUES (?, 'part', 'P-OVR', 2, 'Bob', ?, ?, 'On Loan', '', ?)
                """,
                (wh1_id, yesterday, yesterday, now_iso),
            )
            conn.commit()
        finally:
            conn.close()

        # Overdue loan exists but no webhook configured -> 400
        st, _ = owner.json("POST", "/api/integrations/webhooks/check-overdue", {})
        self.assertEqual(st, 400)

        # Configure Telegram webhook
        st, _ = owner.json(
            "PUT",
            "/api/settings",
            {
                "webhooks_enabled": True,
                "telegram_bot_token": VALID_TG_TOKEN,
                "telegram_chat_id": VALID_TG_CHAT_ID,
            },
        )
        self.assertEqual(st, 200)

        fake_res = {"sent": True, "channels": [{"channel": "telegram", "ok": True, "error": ""}]}
        with mock.patch(
            "integrations.dispatch_warehouse_notification", return_value=fake_res
        ) as m_dispatch:
            st, res_ovr = owner.json("POST", "/api/integrations/webhooks/check-overdue", {})
            self.assertEqual(st, 200)
            self.assertEqual(res_ovr["overdue_count"], 1)
            self.assertTrue(res_ovr["sent"])
            self.assertEqual(m_dispatch.call_count, 1)
            self.assertEqual(m_dispatch.call_args.kwargs.get("event_type"), "loan_overdue")
            self.assertIn("P-OVR", m_dispatch.call_args.args[2])
            self.assertNotIn("P-RET", m_dispatch.call_args.args[2])

        # Viewer forbidden -> 403
        st, _ = viewer.json("POST", "/api/integrations/webhooks/check-overdue", {})
        self.assertEqual(st, 403)

    def test_multi_warehouse_webhook_isolation(self) -> None:
        owner, _, _, wh1_id, wh2_id = self._setup_owner_and_users()

        # Configure WH1
        st, _ = owner.json(
            "PUT",
            "/api/settings",
            {
                "webhooks_enabled": True,
                "discord_webhook_url": VALID_DISCORD_URL,
                "telegram_bot_token": VALID_TG_TOKEN,
                "telegram_chat_id": VALID_TG_CHAT_ID,
            },
        )
        self.assertEqual(st, 200)

        # Switch to WH2 -> secrets must NOT leak
        st, _ = owner.json("POST", f"/api/warehouses/{wh2_id}/switch", {})
        self.assertEqual(st, 200)
        st, s2 = owner.json("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertFalse(s2["has_discord_webhook"])
        self.assertFalse(s2["has_telegram_bot_token"])
        self.assertEqual(s2["telegram_chat_id"], "")

        # WH2 test endpoint sees unconfigured -> 400
        st, _ = owner.json("POST", "/api/integrations/webhooks/test", {})
        self.assertEqual(st, 400)

        # Switch back to WH1 -> WH1 settings intact
        st, _ = owner.json("POST", f"/api/warehouses/{wh1_id}/switch", {})
        self.assertEqual(st, 200)
        st, s1 = owner.json("GET", "/api/settings")
        self.assertEqual(st, 200)
        self.assertTrue(s1["has_discord_webhook"])
        self.assertTrue(s1["has_telegram_bot_token"])
        self.assertEqual(s1["telegram_chat_id"], VALID_TG_CHAT_ID)

    def test_missing_part_creation_triggers_webhook_only_when_enabled(self) -> None:
        c = self.new_client()
        event = threading.Event()

        # Disabled by default -> should NOT trigger dispatch
        st, _ = c.json(
            "PUT",
            "/api/settings",
            {
                "webhooks_enabled": False,
                "webhook_on_missing": True,
                "discord_webhook_url": VALID_DISCORD_URL,
            },
        )
        self.assertEqual(st, 200)

        with mock.patch("integrations.dispatch_warehouse_notification") as m_dispatch:
            st, _ = c.json(
                "POST",
                "/api/missing",
                {"part_name": "Silent Missing Brick", "missing_quantity": 1},
            )
            self.assertEqual(st, 201)
            event.wait(timeout=0.15)
            self.assertEqual(m_dispatch.call_count, 0)

        # Enable both flags -> should trigger dispatch on daemon thread
        st, _ = c.json(
            "PUT",
            "/api/settings",
            {
                "webhooks_enabled": True,
                "webhook_on_missing": True,
                "discord_webhook_url": VALID_DISCORD_URL,
            },
        )
        self.assertEqual(st, 200)

        captured: list[tuple[Any, ...]] = []

        def fake_dispatch(*args: Any, **kwargs: Any) -> dict[str, Any]:
            captured.append((args, kwargs))
            event.set()
            return {"sent": True, "channels": [{"channel": "discord", "ok": True, "error": ""}]}

        with mock.patch(
            "integrations.dispatch_warehouse_notification", side_effect=fake_dispatch
        ):
            st, created = c.json(
                "POST",
                "/api/missing",
                {"part_name": "Loud Missing Brick", "missing_quantity": 3},
            )
            self.assertEqual(st, 201)
            self.assertTrue(event.wait(timeout=3.0), "Expected missing-part webhook dispatch")
            self.assertEqual(len(captured), 1)
            args, kwargs = captured[0]
            self.assertEqual(kwargs.get("event_type"), "missing")
            self.assertEqual(args[0].get("discord_webhook_url"), VALID_DISCORD_URL)
            self.assertIn(created["missing_id"], args[2])
            self.assertIn("Loud Missing Brick", args[2])


if __name__ == "__main__":
    unittest.main()
