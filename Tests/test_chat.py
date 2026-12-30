"""The conversation, and what is saved."""

import contextlib
import io
import re
from types import SimpleNamespace
from unittest import mock

from App import chatbot, leads
from Tests.helpers import MASTERS, STUDENT, ChatTest


class Conversation(ChatTest):
    def test_from_first_message_to_result(self):
        reply = self.say("a", **MASTERS)
        self.assertIn(chatbot.NOTICE, reply)
        self.assertEqual(leads.list_students(), [])

        self.say("a", **STUDENT)
        saved = leads.list_students()[0]
        self.assertEqual(saved["result"], chatbot.ELIGIBLE)
        self.assertEqual(len(leads.get_student(saved["id"])["messages"]), 4)

    def test_asks_only_for_what_is_missing(self):
        self.say("a", **MASTERS)
        given = {
            k: v for k, v in STUDENT.items() if k not in ("phone", "cgpa")
        }
        reply = self.say("a", **given)
        self.assertIn("phone", reply.lower())
        self.assertIn("CGPA", reply)
        self.assertNotIn("university name", reply.lower())

    def test_continues_after_a_restart(self):
        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        chatbot.forget_session(self.chat_id("a"))
        self.assertEqual(
            self.say("a", "fee?", asks_question=True), "ANSWER"
        )

    def test_new_score_is_checked_again(self):
        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        self.say("a", english_score=6.0, english_lowest=5.5)
        self.assertEqual(
            leads.list_students()[0]["result"], chatbot.NEEDS_ENGLISH
        )

    def test_new_score_and_question_in_one_message(self):
        self.say("a", **MASTERS)
        self.say(
            "a", **{**STUDENT, "english_score": 6.0, "english_lowest": 5.5}
        )
        reply = self.say(
            "a", asks_question=True, english_score=7.0, english_lowest=6.5
        )
        self.assertTrue(reply.endswith("ANSWER"))
        self.assertIn("eligible", reply)

    def test_what_if_is_not_saved(self):
        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        self.say("a", "What if I get IELTS 5?", asks_question=True,
                 english_score=5.0)
        profile = leads.get_student(leads.list_students()[0]["id"])["profile"]
        self.assertEqual(profile["english_score"], 7.0)

    def test_salam_is_returned_once(self):
        def answer(said, gemini_reply):
            fake = SimpleNamespace(function_calls=None, text=gemini_reply)
            with mock.patch.object(chatbot, "_gemini", lambda *a, **k: fake):
                return self.real_answer("x", said, {}, {})

        self.assertEqual(answer("fee?", "Wa Alaikum Assalam. Yes"), "Yes")
        self.assertEqual(
            answer("Assalamu alaikum", "Wa alaikum assalam. Yes"),
            "Wa Alaikum Assalam. Yes",
        )
        self.assertEqual(answer("fee?", "Was it X?"), "Was it X?")

    def setUp(self):
        self.real_answer = chatbot.answer_question
        super().setUp()


class Privacy(ChatTest):
    def test_do_not_save(self):
        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        self.assertTrue(leads.back_up() or leads._backups())
        self.say("a", do_not_save=True)
        self.assertEqual(leads.list_students(), [])

        # Not even after a restart
        chatbot.forget_session(self.chat_id("a"))
        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        self.assertEqual(leads.list_students(), [])

    def test_do_not_save_also_cleans_the_backup(self):
        for old in leads._backups():
            old.unlink()

        self.say("a", **MASTERS)
        self.say("a", **STUDENT)
        self.say("b", full_name="Stays", phone="01912345678", **MASTERS)
        self.assertTrue(leads.back_up())
        self.say("a", do_not_save=True)

        file = leads._backups()[-1]
        with mock.patch.dict("os.environ", {"PAC_AI_DB": str(file)}):
            self.assertEqual(
                [s["name"] for s in leads.list_students()], ["Stays"]
            )

    def test_honest_when_the_database_fails(self):
        with mock.patch.object(leads, "save_student", side_effect=OSError):
            reply = self.say("a", wants_counsellor=True)
        self.assertIn("could not pass", reply)

        with mock.patch.object(leads, "stop_saving", side_effect=OSError):
            reply = self.say("b", do_not_save=True)
        self.assertIn("could not remove", reply)

    def test_errors_in_the_log_have_no_student_details(self):
        log = io.StringIO()
        with mock.patch.object(
            chatbot, "read_details", side_effect=ValueError("01712345678")
        ), contextlib.redirect_stdout(log):
            self.assertEqual(self.post("a").status_code, 502)
        self.assertIsNone(re.search(r"\d{6}", log.getvalue()))


class WithoutGemini(ChatTest):
    """The simpler reading that is used when Gemini is down."""

    def test_simple_reading(self):
        read = chatbot._read_without_gemini
        self.assertTrue(
            read("q", "can I talk to a counsellor")["wants_counsellor"]
        )
        self.assertTrue(
            read("q", "please don't save my details")["do_not_save"]
        )
        self.assertEqual(
            read("q", "what if I get ielts 7"), {"asks_question": True}
        )
