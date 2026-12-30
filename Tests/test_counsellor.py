"""The counsellor page."""

import os
from io import BytesIO
from unittest import mock

from openpyxl import load_workbook

from App import chatbot, leads
from Tests.helpers import LOGIN, MASTERS, OUR_PAGE, STUDENT, ChatTest


class CounsellorPage(ChatTest):
    def setUp(self):
        super().setUp()
        self.say("a", **MASTERS)
        self.say("a", "<img src=x>", **{**STUDENT, "full_name": "=1+1"})
        self.id = leads.list_students()[0]["id"]
        self.address = f"/counsellor/students/{self.id}"

    def test_login_is_needed(self):
        for page in ("", "/students", f"/students/{self.id}", "/export"):
            with self.subTest(page=page):
                self.assertEqual(
                    self.web.get("/counsellor" + page).status_code, 401
                )
                self.assertEqual(
                    self.web.get("/counsellor" + page, auth=LOGIN)
                    .status_code, 200,
                )

    def test_closed_without_a_password(self):
        with mock.patch.dict(os.environ, {"COUNSELLOR_PASSWORD": ""}):
            page = self.web.get("/counsellor", auth=("counsellor", ""))
        self.assertEqual(page.status_code, 503)

    def test_password_guessing_is_stopped(self):
        wrong = ("counsellor", "wrong")
        for _ in range(10):
            self.assertEqual(
                self.web.get("/counsellor", auth=wrong).status_code, 401
            )
        self.assertEqual(
            self.web.get("/counsellor", auth=LOGIN).status_code, 429
        )

    def test_save_follow_up(self):
        change = {"follow_up": "Contacted", "notes": "Called"}
        self.assertEqual(
            self.web.put(self.address, auth=LOGIN, json=change).status_code,
            403,
        )
        self.assertEqual(
            self.web.put(self.address, auth=LOGIN, headers=OUR_PAGE,
                         json={"follow_up": "Zzz"}).status_code,
            422,
        )
        self.assertEqual(
            self.web.put(self.address, auth=LOGIN, headers=OUR_PAGE,
                         json=change).status_code,
            200,
        )

        # A new message must not remove the counsellor's notes
        self.say("a", cgpa=3.3)
        student = leads.get_student(self.id)
        self.assertEqual(student["notes"], "Called")
        self.assertEqual(student["follow_up"], "Contacted")

    def test_counsellor_requests_come_first(self):
        self.say("b", wants_counsellor=True)
        self.say("c", full_name="Newest", phone="+8801712345678")
        students = leads.list_students()
        self.assertEqual(students[0]["wants_counsellor"], 1)
        self.assertEqual(
            sum(bool(s["same_phone"]) for s in students), 2
        )

    def test_excel_export(self):
        file = self.web.get("/counsellor/export", auth=LOGIN).content
        name = load_workbook(BytesIO(file)).active["B2"]
        self.assertEqual((name.value, name.data_type), ("=1+1", "s"))

    def test_delete(self):
        for old in leads._backups():
            old.unlink()
        self.assertTrue(leads.back_up())
        self.assertEqual(
            self.web.delete(self.address, auth=LOGIN, headers=OUR_PAGE)
            .status_code, 200,
        )
        self.assertIsNone(leads.get_student(self.id))
        self.assertNotIn(self.chat_id("a"), chatbot.session_state)

        backup = str(leads._backups()[-1])
        with mock.patch.dict(os.environ, {"PAC_AI_DB": backup}):
            self.assertEqual(leads.list_students(), [])
