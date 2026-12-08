import unittest
from datetime import date

import testing  # noqa: F401
from services.eligibility import (AgeRule, EligibilityChecker, EligibilityRule, IndigencyRule,
                                  NoOtherPensionRule, ResidencyRule, build_checker)
from testing import make_senior

TODAY = date(2026, 12, 8)


class TestRules(unittest.TestCase):
    def test_every_rule_overrides_check(self):
        for rule in (AgeRule(), ResidencyRule({"a"}), NoOtherPensionRule(), IndigencyRule(3000)):
            self.assertIsInstance(rule, EligibilityRule)
            self.assertIsNot(type(rule).check, EligibilityRule.check)

    def test_base_rule_is_abstract(self):
        with self.assertRaises(NotImplementedError):
            EligibilityRule().check(make_senior(), TODAY)

    def test_age_boundary(self):
        rule = AgeRule(60)
        self.assertIsNone(rule.check(make_senior(birthdate=date(1966, 12, 8)), TODAY))   # turns 60 today
        self.assertIn("below 60", rule.check(make_senior(birthdate=date(1966, 12, 9)), TODAY))

    def test_residency(self):
        rule = ResidencyRule({"015522028"})
        self.assertIsNone(rule.check(make_senior(), TODAY))
        self.assertIsNotNone(rule.check(make_senior(barangay_code="999"), TODAY))

    def test_other_pension(self):
        self.assertIsNotNone(NoOtherPensionRule().check(make_senior(has_other_pension=True), TODAY))

    def test_income_boundary(self):
        rule = IndigencyRule(3000)
        self.assertIsNone(rule.check(make_senior(monthly_income=3000), TODAY))
        self.assertIsNotNone(rule.check(make_senior(monthly_income=3000.01), TODAY))


class TestChecker(unittest.TestCase):
    def setUp(self):
        self.checker = build_checker({"MIN_AGE": 60, "INDIGENCY_INCOME_LIMIT": 3000}, {"015522028"})

    def test_collects_all_reasons(self):
        senior = make_senior(birthdate=date(1970, 1, 1), has_other_pension=True)
        ok, reasons = self.checker.evaluate(senior, TODAY)
        self.assertFalse(ok)
        self.assertEqual(len(reasons), 2)

    def test_apply_sets_status(self):
        senior = self.checker.apply(make_senior(), TODAY)
        self.assertEqual(senior.status, "eligible")
        senior = self.checker.apply(make_senior(monthly_income=9000), TODAY)
        self.assertEqual(senior.status, "ineligible")
        self.assertIn("above", senior.status_reason)

    def test_inactive_is_left_alone(self):
        senior = make_senior()
        senior.mark("inactive", "Deceased")
        self.checker.apply(senior, TODAY)
        self.assertEqual(senior.status, "inactive")

    def test_custom_rule_plugs_in(self):
        class NoOneRule(EligibilityRule):
            def check(self, beneficiary, today):
                return "closed"
        self.assertFalse(EligibilityChecker([NoOneRule()]).evaluate(make_senior(), TODAY)[0])


if __name__ == "__main__":
    unittest.main()
