"""Eligibility rules for the social pension (RA 11916 criteria as applied by
the LGU). Every rule shares one interface, check(), and each subclass
overrides it: the checker loops over the rules without knowing which is which
(polymorphism). Adding a rule means adding a class, not editing the loop."""
from datetime import date

from models.beneficiary import Beneficiary


class EligibilityRule:
    code = "base"
    description = "Base rule"

    def check(self, beneficiary: Beneficiary, today: date) -> str | None:
        """Return None when the rule passes, or the reason it fails."""
        raise NotImplementedError


class AgeRule(EligibilityRule):
    code = "age"
    description = "At least 60 years old"

    def __init__(self, min_age: int = 60):
        self.min_age = min_age

    def check(self, beneficiary, today):
        age = beneficiary.age(today)
        if age < self.min_age:
            return f"Age {age} is below {self.min_age}"
        return None


class ResidencyRule(EligibilityRule):
    code = "residency"
    description = "Lives in a barangay of this municipality (PSGC)"

    def __init__(self, barangay_codes: set[str]):
        self.barangay_codes = set(barangay_codes)

    def check(self, beneficiary, today):
        if beneficiary.barangay_code not in self.barangay_codes:
            return "Barangay is not in this municipality's PSGC list"
        return None


class NoOtherPensionRule(EligibilityRule):
    code = "no_pension"
    description = "Receives no SSS, GSIS, AFPMBAI or other pension"

    def check(self, beneficiary, today):
        if beneficiary.has_other_pension:
            return "Already receives another pension"
        return None


class IndigencyRule(EligibilityRule):
    code = "indigency"
    description = "Monthly income at or below the LGU indigency limit"

    def __init__(self, income_limit: float):
        self.income_limit = income_limit

    def check(self, beneficiary, today):
        if beneficiary.monthly_income > self.income_limit:
            return (f"Monthly income PHP {beneficiary.monthly_income:,.2f} is above "
                    f"the PHP {self.income_limit:,.2f} limit")
        return None


class EligibilityChecker:
    def __init__(self, rules: list[EligibilityRule]):
        self.rules = rules

    def evaluate(self, beneficiary: Beneficiary, today: date | None = None) -> tuple[bool, list[str]]:
        today = today or date.today()
        reasons = []
        for rule in self.rules:
            reason = rule.check(beneficiary, today)
            if reason:
                reasons.append(reason)
        return (not reasons), reasons

    def apply(self, beneficiary: Beneficiary, today: date | None = None) -> Beneficiary:
        """Set the beneficiary's status from the rules. Inactive records
        (deceased, transferred) are left alone: staff decide those."""
        if beneficiary.status == "inactive":
            return beneficiary
        ok, reasons = self.evaluate(beneficiary, today)
        beneficiary.mark("eligible" if ok else "ineligible", "; ".join(reasons))
        return beneficiary


def build_checker(config, barangay_codes: set[str]) -> EligibilityChecker:
    return EligibilityChecker([
        AgeRule(int(config["MIN_AGE"])),
        ResidencyRule(barangay_codes),
        NoOtherPensionRule(),
        IndigencyRule(float(config["INDIGENCY_INCOME_LIMIT"])),
    ])
