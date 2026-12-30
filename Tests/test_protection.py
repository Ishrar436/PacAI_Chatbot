"""Protection for the public website."""

import os
from datetime import date
from unittest import mock

from fastapi.testclient import TestClient

from App import chatbot, leads, main, protection
from Tests.helpers import MASTERS, STUDENT, ChatTest


class Limits(ChatTest):
    def test_one_chat(self):
        for _ in range(10):
            self.say("a")
        blocked = self.post("a")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("wait a minute", blocked.json()["detail"])
        self.say("b")  # another student can still write

    def test_whole_website(self):
        with mock.patch.object(protection.everyone, "limit", 2):
            self.say("a")
            self.say("b")
            blocked = self.post("c")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn(chatbot.CONTACT, blocked.json()["detail"])

    def test_limit_ends(self):
        limiter = protection.Limiter(1, 60)
        with mock.patch.object(protection.time, "monotonic") as clock:
            clock.return_value = 1000
            self.assertTrue(limiter.add("x"))
            self.assertFalse(limiter.add("x"))
            clock.return_value = 1061
            self.assertTrue(limiter.add("x"))

    def test_ip_address_cannot_be_faked(self):
        with mock.patch.object(protection.per_ip, "limit", 2):
            codes = [
                self.web.post(
                    "/chat", headers={"X-Forwarded-For": f"1.1.1.{n}"},
                    json={"session_id": self.chat_id(n), "message": "hi"},
                ).status_code for n in range(3)
            ]
        self.assertEqual(codes, [200, 200, 429])

    def test_bad_requests(self):
        long = {"session_id": self.chat_id("a"), "message": "x" * 4001}
        self.assertEqual(self.web.post("/chat", json=long).status_code, 422)
        guess = {"session_id": "1", "message": "hi"}
        self.assertEqual(self.web.post("/chat", json=guess).status_code, 422)
        self.assertEqual(
            self.web.post("/chat", content=b"x" * 200_000).status_code, 413
        )

    def test_old_chats_leave_memory(self):
        self.say("a")
        old = self.chat_id("a")
        chatbot._last_used[old] -= chatbot.FORGET_AFTER + 1
        self.say("b")
        self.assertNotIn(old, chatbot.session_state)
        self.assertNotIn(old, chatbot._chat_locks)


class Pages(ChatTest):
    def test_pages(self):
        for page in ("/", "/chat-ui", "/health", "/widget.js"):
            self.assertEqual(self.web.get(page).status_code, 200, page)
        for page in ("/docs", "/openapi.json", "/.env", "/App/main.py"):
            self.assertEqual(self.web.get(page).status_code, 404, page)

    def test_only_our_website_can_show_the_chat(self):
        sites = "https://example.com/, http://bad.com, https://x.com;y"
        with mock.patch.dict(os.environ, {"ALLOWED_SITES": sites}):
            chat = self.web.get("/chat-ui").headers
            staff = self.web.get("/counsellor").headers
        policy = "content-security-policy"
        self.assertTrue(
            chat[policy].endswith("frame-ancestors 'self' https://example.com")
        )
        self.assertTrue(staff[policy].endswith("frame-ancestors 'none'"))


class GoingLive(ChatTest):
    def start(self, **settings):
        with mock.patch.dict(
            os.environ, {"PAC_AI_LIVE": "yes", **settings}
        ), TestClient(main.app) as web:
            return web.get("/health").json()

    def test_does_not_start_with_something_missing(self):
        with self.assertRaises(RuntimeError) as problem:
            self.start(COUNSELLOR_PASSWORD="short", PAC_AI_DB="")
        for name in ("GEMINI_API_KEY", "COUNSELLOR_PASSWORD", "PAC_AI_DB"):
            self.assertIn(name, str(problem.exception))

    def test_starts_when_everything_is_set(self):
        self.assertTrue(self.start(GEMINI_API_KEY="made-up")["live"])


class Backups(ChatTest):
    def test_daily_backup(self):
        folder = leads.database_path().parent / "backups"
        for old in leads._backups():
            old.unlink()

        self.say("a", **MASTERS)
        self.say("a", **STUDENT)

        for day in range(1, 10):
            (folder / f"students-2026-01-{day:02}.db").write_bytes(b"")

        self.assertTrue(leads.back_up())
        self.assertFalse(leads.back_up())  # only one each day
        files = leads._backups()
        self.assertEqual(len(files), leads.BACKUPS_TO_KEEP)
        self.assertEqual(files[-1].stem, f"students-{date.today()}")

        with mock.patch.dict(os.environ, {"PAC_AI_DB": str(files[-1])}):
            self.assertEqual(
                leads.list_students()[0]["name"], STUDENT["full_name"]
            )
