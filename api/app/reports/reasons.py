"""Which denials say that someone does not qualify, and which that nobody could tell (#332).

Both federal reports split denials this way. FNS-366B's denials are only those "denied due to
ineligibility" (instructions, 08/25/2022). CMS separates "ineligibility established" from
"eligibility cannot be established": "applicants failed to complete or return renewal forms or
other required documentation" (Performance Indicators Data Dictionary, June 2026, 10b and 10c).

Every reason code a rule declares is in exactly one of these sets; a test enforces it.
"""

from collections.abc import Iterable

# What was needed to decide never came.
PROCEDURAL = frozenset(
    {
        "ABD-INCOME-NOT-COMPATIBLE",
        "ABD-RESOURCES-NOT-COMPATIBLE",
        "MAGI-CE-NOT-ANSWERED",
        # Before benefit month July 2027: which of the two it was is not recorded (#364).
        "MAGI-CE-NOT-SHOWN",
        "MAGI-INCOME-NOT-COMPATIBLE",
        "MAGI-INCOME-NOT-VERIFIED",
        "MAGI-STATUS-NOT-VERIFIED",
        "MEDICAID-RENEWAL-NOT-ANSWERED",
        "SNAP-INTERVIEW-MISSED",
        "SNAP-NOT-VERIFIED",
        "SNAP-PROOF-NOT-GIVEN",
    }
)
# Says only that each person has a reason of their own, which comes with it.
SUMMARY = frozenset({"SNAP-HH-NO-ELIGIBLE-MEMBER"})
# A requirement was not met, on what is known. Refusing a Social Security number is one: whoever
# refuses is ineligible (7 CFR 273.6(c)). So is choosing not to give an immigration status, and
# so is a confirmed death (42 CFR 431.213(a), #52).
ESTABLISHED = frozenset(
    {
        "ABD-RES-OVER",
        "LTSS-IN-PENALTY",
        "LTSS-INCOME-OVER",
        "LTSS-NO-LEVEL-OF-CARE",
        "LTSS-NOT-THIS-MONTH",
        "LTSS-TRANSFER-PENALTY",
        "MAGI-CE-NOT-MET",
        "MAGI-FIVE-YEAR-WAIT",
        "MAGI-IMMIGRATION-STATUS",
        "MAGI-INCOME-OVER",
        "MAGI-NO-GROUP",
        "MAGI-RETRO-NO-SERVICES",
        "MAGI-RETRO-NOT-AVAILABLE",
        "MAGI-RETRO-TOO-EARLY",
        "MEDICAID-DECEASED",
        "MSP-INCOME-OVER",
        "MSP-NO-MEDICARE",
        "MSP-NOT-THIS-MONTH",
        "MSP-OTHER-MEDICAID",
        "MSP-QI-CLOSED",
        "SNAP-ABAWD-TIME-LIMIT",
        "SNAP-DISQ-FELONY",
        "SNAP-DISQ-FLEEING",
        "SNAP-DISQ-IPV",
        "SNAP-DISQ-WORK",
        "SNAP-GROSS-OVER",
        "SNAP-HH-BOARDER",
        "SNAP-HH-RESIDENCE",
        "SNAP-IN-ANOTHER-HOUSEHOLD",
        "SNAP-LPR-NO-CONDITION",
        "SNAP-NET-OVER",
        "SNAP-NO-BENEFIT",
        "SNAP-RESOURCES-OVER",
        "SNAP-SSN-REFUSED",
        "SNAP-STATUS-INELIGIBLE",
        "SNAP-STATUS-NOT-GIVEN",
        "SNAP-STUDENT-INELIGIBLE",
    }
)


def procedural(codes: Iterable[str]) -> bool:
    """Whether a denial rests only on what never came. One established reason is enough to
    establish that someone does not qualify."""
    own = set(codes) - SUMMARY
    return bool(own) and own <= PROCEDURAL
