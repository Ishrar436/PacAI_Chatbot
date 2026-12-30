"""The tools the AI uses: fees, comparisons, what-if and costs."""

import copy
import unittest

from App import tools
from Tests.helpers import MASTERS, STUDENT


ME = {
    **MASTERS, **STUDENT, "cgpa": 3.0,
    "english_score": 6.0, "english_lowest": 5.5,
}


class Fees(unittest.TestCase):
    def fee(self, **row):
        return tools.comparable_fee(
            {"country": "Canada", "duration": "16 mo", **row}
        )

    def test_yearly_fee(self):
        self.assertEqual(
            self.fee(tuition_amount=100, tuition_basis="Per year"),
            (100, "year"),
        )

    def test_whole_program_becomes_yearly_estimate(self):
        self.assertEqual(
            self.fee(tuition_amount=40000, tuition_basis="Full program"),
            (30000, "year (estimate)"),
        )
        self.assertEqual(
            self.fee(tuition_amount=40000, tuition_basis="Full program",
                     duration="12 mo")[0],
            40000,
        )

    def test_unclear_fee_is_not_compared(self):
        self.assertIsNone(
            self.fee(tuition_amount=1,
                     tuition_basis="See quoted fee wording")[0]
        )


class Search(unittest.TestCase):
    def amounts(self, found):
        return [
            float(p["fee_to_compare"].split()[1].replace(",", ""))
            for p in found["programs"]
        ]

    def test_cheapest_first(self):
        fees = self.amounts(
            tools.search_programs(ME, subject="CSE", cheapest_first=True)
        )
        self.assertTrue(fees)
        self.assertEqual(fees, sorted(fees))

    def test_budget(self):
        found = tools.search_programs(ME, subject="CSE", max_fee=25000)
        self.assertTrue(found["matches"])
        self.assertLessEqual(max(self.amounts(found)), 25000)
        self.assertFalse(found["programs"][0]["student_scores_are_enough"])
        self.assertEqual(
            tools.search_programs(ME, subject="CSE", max_fee=100)["matches"],
            0,
        )

    def test_intake(self):
        found = tools.search_programs(ME, subject="MBA", intake="May")
        self.assertTrue(found["matches"])

    def test_country_without_data(self):
        self.assertIn("error", tools.search_programs(ME, country="Germany"))

    def test_university_names(self):
        for written, name in (
            ("Trent", "Trent University"),
            ("TMU", "Toronto Metropolitan University"),
            ("UNB", "University of New Brunswick"),
            ("University of Victoria", "University of Victoria"),
            ("Lakehead University", "Lakehead University"),
        ):
            with self.subTest(written=written):
                self.assertIn(name, tools.find_universities(written))

    def test_compare(self):
        found = tools.compare_universities(
            ME, ["Trent", "Lakehead", "Harvard"], subject="CSE"
        )
        self.assertEqual(len(found["universities"]), 2)
        self.assertEqual(found["not_in_our_list"], ["Harvard"])

    def test_wellington_has_no_canadian_scholarship(self):
        found = tools.university_info({}, "Victoria Wellington", "bachelors")
        self.assertNotIn("bachelors_scholarships", found["universities"][0])


class WhatIf(unittest.TestCase):
    def test_better_ielts_does_not_change_the_student(self):
        before = copy.deepcopy(ME)
        found = tools.run_tool("check_what_if", {"english_score": 7}, ME)
        self.assertEqual(found["result"], "Eligible")
        self.assertTrue(found["assumptions"])
        self.assertEqual(ME, before)

    def test_lower_cgpa(self):
        self.assertEqual(
            tools.check_what_if(ME, cgpa=2.5)["result"], "Not eligible"
        )

    def test_asks_instead_of_guessing(self):
        self.assertIn(
            "error",
            tools.check_what_if(ME, english_test="PTE", english_score=65),
        )
        self.assertTrue(
            tools.check_what_if(
                {"level": "masters"}, english_test="IELTS", english_score=7
            )["cannot_check_yet"]
        )


class Costs(unittest.TestCase):
    def test_bank_estimates(self):
        for family, expected in (
            ({}, "40 lakh"),
            ({"with_spouse": True}, "60 lakh"),
            ({"with_spouse": True, "children": 1}, "70 lakh"),
            ({"children": 2}, "no estimate"),
        ):
            with self.subTest(family=family):
                self.assertIn(
                    expected,
                    " ".join(
                        tools.estimate_costs(ME, **family)["bank_total"]
                        .replace("have no\n", "have no ").split()
                    ),
                )

    def test_bachelors(self):
        self.assertIn(
            "60 lakh",
            tools.estimate_costs({"level": "bachelors"})["bank_total"],
        )

    def test_scholarships_exist(self):
        for level in ("masters", "bachelors"):
            self.assertTrue(
                tools.list_scholarships({}, level)["universities"]
            )

    def test_tool_mistake_does_not_break_the_chat(self):
        self.assertIn(
            "error", tools.run_tool("search_programs", {"zzz": 1}, ME)
        )
