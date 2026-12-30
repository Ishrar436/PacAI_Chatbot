"""Shared by the tests. Gemini is replaced, so no test needs internet."""

import unittest
from unittest import mock
from uuid import NAMESPACE_DNS, uuid4, uuid5

from fastapi.testclient import TestClient

from App import chatbot, leads, main, protection


LOGIN = ("counsellor", "test-only-pass")
OUR_PAGE = {"X-Pac-AI": "1"}

# A made-up Master's student who is eligible for Canada
STUDENT = {
    "full_name": "Test Student", "phone": "01712345678",
    "bachelors_institution": "NSU", "bachelors_major": "CSE",
    "graduation_year": 2025, "cgpa": 3.4, "has_worked_or_studied": True,
    "english_test": "IELTS", "english_score": 7.0, "english_lowest": 6.5,
}
MASTERS = {"level": "masters", "target_country": "Canada"}

# A made-up Bachelor's student who is eligible for Canada
HSC_STUDENT = {
    "level": "bachelors", "target_country": "Canada",
    "full_name": "Test Student", "phone": "01812345678",
    "ssc_institution": "Test School", "ssc_gpa": 5.0, "ssc_year": 2023,
    "hsc_institution": "Test College", "hsc_group": "Science",
    "hsc_gpa": 5.0, "hsc_year": 2025, "currently_enrolled": False,
    "preferred_subject": "Computer Science",
    "english_test": "IELTS", "english_score": 7.0, "english_lowest": 6.5,
}


class ChatTest(unittest.TestCase):
    """Starts every test with no students and no used-up limits."""

    def setUp(self):
        with leads._connect() as db:
            db.execute("DELETE FROM students")
            db.execute("DELETE FROM do_not_save")

        for limiter in (
            protection.per_chat, protection.per_ip, protection.per_ip_day,
            protection.everyone, protection.wrong_passwords,
            protection.open_chat, protection.drafts,
        ):
            limiter.clear()

        self.found = {}
        self.run_id = uuid4()
        self.web = TestClient(main.app)

        for name, fake in (
            ("read_details", lambda *_: dict(self.found)),
            ("answer_question", lambda *_: "ANSWER"),
        ):
            patch = mock.patch.object(chatbot, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def chat_id(self, name):
        return str(uuid5(NAMESPACE_DNS, f"{self.run_id}{name}"))

    def post(self, name, message="hi", **found):
        """Send a message. found is what Gemini would read in it."""

        self.found = found
        return self.web.post(
            "/chat",
            json={"session_id": self.chat_id(name), "message": message},
        )

    def say(self, name, message="hi", **found):
        response = self.post(name, message, **found)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["reply"]
