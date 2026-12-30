"""Continuing a chat, the call list, reminders and drafts."""

import json
import os
import re
import sqlite3
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import TestCase, mock

from App import chatbot, followups, leads
from Tests.helpers import LOGIN, MASTERS, OUR_PAGE, STUDENT, ChatTest


TODAY = date(2027, 4, 5)
NO_TEST = {
    k: v for k, v in STUDENT.items()
    if k not in ("english_score", "english_lowest")
} | {"english_test": "Not taken", "english_plan": True}


def student(**changes):
    return {
        "phone": "01712345678", "follow_up": "New", "wants_counsellor": 0,
        "result": chatbot.ELIGIBLE, "updated_at": "2027-04-05T04:00:00+00:00",
        "next_call": None, "asked_at": None, "handled_at": None,
        "profile": {}, **changes,
    }


class CallList(TestCase):
    def check(self, expected, **changes):
        found = [
            reason for _, reason
            in followups.reasons_to_call(student(**changes), TODAY)
        ]
        self.assertEqual(found, expected)

    def test_new_students(self):
        self.check(["Eligible, not called yet"])
        self.check([], phone=None)
        self.check([], follow_up="Closed")
        self.check(
            ["Asked for a counsellor", "Eligible, not called yet"],
            wants_counsellor=1,
        )

    def test_stopped_half_way(self):
        half = {"result": chatbot.COLLECTING}
        self.check([], **half)  # may still be writing
        self.check(
            ["Stopped before giving all details"],
            updated_at="2027-04-03T04:00:00+00:00", **half,
        )

    def test_reminder(self):
        called = {
            "follow_up": "Contacted",
            "handled_at": "2027-04-05T05:00:00+00:00",
        }
        self.check([], next_call="2027-04-06", **called)
        self.check(["Reminder for today"], next_call="2027-04-05", **called)
        self.check(
            ["Reminder was for 1 Apr"], next_call="2027-04-01", **called
        )
        self.check([], next_call="2027-04-06")  # a new student can wait too

    def test_student_does_something_after_the_call(self):
        called = {
            "follow_up": "Contacted", "next_call": "2027-05-01",
            "handled_at": "2027-04-04T05:00:00+00:00",
        }
        self.check(["Wrote in the chat after your last update"], **called)
        self.check(
            ["Asked for a counsellor",
             "Wrote in the chat after your last update"],
            wants_counsellor=1, asked_at="2027-04-05T04:00:00+00:00",
            **called,
        )
        self.check(
            ["Asked for a counsellor again"], follow_up="Closed",
            wants_counsellor=1, asked_at="2027-04-05T04:00:00+00:00",
            handled_at="2027-04-04T05:00:00+00:00",
        )

    def test_planned_test(self):
        plan = {
            "result": chatbot.NEEDS_ENGLISH, "follow_up": "Contacted",
            "updated_at": "2027-02-01T04:00:00+00:00",
        }
        reason = "Planned an English test in March. Ask for the score"
        march = {"profile": {"test_month": "2027-03"}}
        self.check([reason], handled_at="2027-03-28T04:00:00+00:00",
                   **march, **plan)
        self.check([], handled_at="2027-04-02T04:00:00+00:00",
                   **march, **plan)
        self.check([], handled_at="2027-03-28T04:00:00+00:00",
                   profile={"test_month": "2027-04"}, **plan)

    def test_quiet_for_two_weeks(self):
        self.check(
            ["No update since 20 Mar"], follow_up="Contacted",
            handled_at="2027-03-20T04:00:00+00:00",
            updated_at="2027-03-19T04:00:00+00:00",
        )

    def test_the_day_is_the_day_in_dhaka(self):
        self.assertEqual(
            followups._day("2027-04-04T19:00:00+00:00"), TODAY
        )

    def test_facts(self):
        self.assertEqual(
            followups.short_facts({**MASTERS, **STUDENT}), "CGPA 3.4, IELTS 7"
        )
        self.assertEqual(
            followups.short_facts(
                {"english_test": "Not taken", "test_month": "2027-03"}
            ),
            "no English test, test planned Mar 2027",
        )


class CounsellorFollowUp(ChatTest):
    def setUp(self):
        super().setUp()
        self.say("a", **MASTERS)
        self.say("a", "my number is 01712345678", **STUDENT)
        self.id = leads.list_students()[0]["id"]
        self.address = f"/counsellor/students/{self.id}"

    def row(self):
        data = self.web.get("/counsellor/students", auth=LOGIN).json()
        self.assertEqual(data["today"], str(leads.today()))
        return data["students"][0]

    def save(self, **change):
        return self.web.put(
            self.address, auth=LOGIN, headers=OUR_PAGE, json=change
        ).status_code

    def test_from_new_to_reminder(self):
        row = self.row()
        self.assertEqual(row["reasons"], ["Eligible, not called yet"])
        self.assertNotIn("profile", row)

        tomorrow = str(leads.today() + timedelta(days=1))
        self.assertEqual(
            self.save(follow_up="Contacted", next_call=tomorrow), 200
        )
        self.assertEqual(self.row()["reasons"], [])
        self.assertEqual(self.row()["next_call"], tomorrow)

        self.save(follow_up="Contacted", next_call=str(leads.today()))
        self.assertEqual(self.row()["reasons"], ["Reminder for today"])
        self.assertEqual(
            self.save(follow_up="Contacted", next_call="soon"), 422
        )

    def test_asking_again_after_a_call(self):
        self.save(follow_up="Contacted")
        self.assertEqual(self.row()["reasons"], [])
        with mock.patch.object(
            leads, "utc_now", lambda: "2099-01-01T00:00:00.000+00:00"
        ):
            self.say("a", wants_counsellor=True)
        self.assertEqual(self.row()["reasons"][0], "Asked for a counsellor")

    def draft(self, **kwargs):
        return self.web.post(
            self.address + "/draft", auth=LOGIN, json={}, **kwargs
        )

    def test_draft(self):
        sent = []

        def gemini(contents, **config):
            sent.append(contents + config["system_instruction"])
            return SimpleNamespace(text=json.dumps(
                {"summary": ["- Wants CSE", " "], "message": " Hello "}
            ))

        with mock.patch.object(followups, "_gemini", gemini):
            self.assertEqual(self.draft().status_code, 403)
            answer = self.draft(headers=OUR_PAGE)

        self.assertEqual(
            answer.json(), {"summary": ["Wants CSE"], "message": "Hello"}
        )
        self.assertIn("Eligible, not called yet", sent[0])
        self.assertIsNone(re.search("1712345678", sent[0]))

    def test_draft_in_the_wrong_language(self):
        def gemini(replies):
            return lambda *a, **k: SimpleNamespace(text=json.dumps(
                {"summary": [], "message": replies.pop(0)}
            ))

        with mock.patch.object(followups, "_gemini", gemini(["হ্যালো", "Hi"])):
            answer = self.draft(headers=OUR_PAGE)
        self.assertEqual(answer.json()["message"], "Hi")

        with mock.patch.object(followups, "_gemini", gemini(["হ্যালো"] * 2)):
            self.assertEqual(self.draft(headers=OUR_PAGE).status_code, 502)

    def test_draft_when_gemini_is_down(self):
        with mock.patch.object(followups, "_gemini", side_effect=OSError):
            self.assertEqual(self.draft(headers=OUR_PAGE).status_code, 502)


class ContinueChat(ChatTest):
    def earlier(self, name):
        return self.web.post(
            "/chat/saved", json={"session_id": self.chat_id(name)}
        ).json()

    def test_saved_chat(self):
        self.say("a", "Master's please", **MASTERS)
        self.assertEqual(len(self.earlier("a")["messages"]), 2)

        self.say("a", "my details", **STUDENT)
        chatbot.forget_session(self.chat_id("a"))  # as after a restart
        chat = self.earlier("a")
        self.assertEqual(chat["name"], "Test")
        self.assertEqual(
            [m["text"] for m in chat["messages"] if m["role"] == "user"],
            ["Master's please", "my details"],
        )
        self.assertNotIn("phone", chat)

    def test_nothing_to_continue(self):
        self.assertEqual(self.earlier("x"), {"status": "none"})
        self.assertNotIn(self.chat_id("x"), chatbot.session_state)

    def test_private_chat_shows_nothing(self):
        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        self.say("a", do_not_save=True)
        self.assertEqual(self.earlier("a"), {"status": "private"})

    def test_asks_for_the_new_score(self):
        self.say("a", **MASTERS)
        self.say("a", **NO_TEST)
        self.assertIn("new English score", self.earlier("a")["welcome"])


class TestMonth(TestCase):
    def save(self, **found):
        profile = {**MASTERS, **NO_TEST}
        with mock.patch.object(leads, "today", lambda: date(2026, 12, 30)):
            chatbot.save_details(profile, found)
        return profile

    def test_month(self):
        self.assertEqual(self.save(test_month="2027-03")["test_month"],
                         "2027-03")
        for wrong in ("2026-11", "2031-01", "March", "2027-13"):
            self.assertNotIn("test_month", self.save(test_month=wrong))

    def test_month_ends_with_a_score(self):
        profile = self.save(test_month="2027-03")
        chatbot.save_details(profile, {
            "english_test": "IELTS", "english_score": 7.0,
            "english_lowest": 6.5,
        })
        self.assertNotIn("test_month", profile)


class OldDatabase(ChatTest):
    def test_gets_the_new_columns(self):
        file = os.path.join(os.path.dirname(leads.database_path()), "old.db")
        old = sqlite3.connect(file)
        old.executescript(
            leads.TABLES.replace(
                ",\n    next_call TEXT,\n    asked_at TEXT,"
                "\n    handled_at TEXT", ""
            )
        )
        old.execute(
            "INSERT INTO students (session_id, created_at, updated_at, name,"
            " phone, result, profile, state) VALUES ('s', '2026-12-01T00:00:"
            "00+00:00', '2026-12-01T00:00:00+00:00', 'Old', '01712345678',"
            " 'Eligible', '{}', '{}')"
        )
        old.commit()
        old.close()

        with mock.patch.dict(os.environ, {"PAC_AI_DB": file}):
            leads.prepare()
            found = leads.list_students()[0]
        self.assertEqual(found["name"], "Old")
        self.assertIsNone(found["next_call"])
