"""Eligibility rules. If a rule changes on purpose, change it here too."""

import unittest
from datetime import date

from App import chatbot
from App.eligibility import check_masters_graduation
from Tests.helpers import HSC_STUDENT, MASTERS, STUDENT


def result(student, **changes):
    return chatbot.check_eligibility({**student, **changes})[0]


class Masters(unittest.TestCase):
    student = {**MASTERS, **STUDENT}

    def test_eligible(self):
        self.assertEqual(result(self.student), chatbot.ELIGIBLE)

    def test_low_cgpa(self):
        self.assertEqual(
            result(self.student, cgpa=2.0), chatbot.NOT_ELIGIBLE
        )

    def test_not_eligible_suggests_other_countries(self):
        text = chatbot.check_eligibility({**self.student, "cgpa": 2.0})[1]
        self.assertTrue("New Zealand" in text or "Germany" in text, text)

    def test_low_ielts_must_retake(self):
        status, text = chatbot.check_eligibility(
            {**self.student, "english_score": 5.5, "english_lowest": 5.0}
        )
        self.assertEqual(status, chatbot.NEEDS_ENGLISH)
        self.assertIn("again", text)

    def test_other_country_needs_counsellor(self):
        self.assertEqual(
            result(self.student, target_country="Malaysia"),
            chatbot.TO_CONFIRM,
        )

    def test_gap_after_graduation(self):
        def gap(year, month, worked, today):
            return check_masters_graduation(
                year, None, worked, None, month, today
            )["status"]

        january = date(2027, 1, 1)
        august = date(2027, 8, 1)

        for case, expected in (
            ((2025, None, False, date(2026, 12, 30)), "gap_review"),
            ((2026, None, False, january), "ask_month"),
            ((2026, 2, False, january), "gap_review"),
            ((2026, 11, False, january), "continue"),
            ((2026, None, False, august), "gap_review"),
            ((2026, None, None, january), "ask_job"),
            ((2024, None, True, january), "continue"),
        ):
            with self.subTest(case=case):
                self.assertEqual(gap(*case), expected)


class Bachelors(unittest.TestCase):
    def test_hsc_2025(self):
        self.assertEqual(result(HSC_STUDENT), chatbot.ELIGIBLE)

    def test_hsc_2024_not_at_university(self):
        self.assertEqual(
            result(HSC_STUDENT, hsc_year=2024), chatbot.ELIGIBLE
        )

    def test_hsc_2024_at_university(self):
        self.assertEqual(
            result(HSC_STUDENT, hsc_year=2024, currently_enrolled=True),
            chatbot.NEEDS_REVIEW,
        )

    def test_hsc_2023(self):
        self.assertEqual(
            result(HSC_STUDENT, hsc_year=2023), chatbot.NOT_ELIGIBLE
        )
