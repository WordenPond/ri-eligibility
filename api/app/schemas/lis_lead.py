"""An Extra Help (Part D Low-Income Subsidy) lead from SSA, as this system takes it in (#215):
docs/architecture/lis-leads.md.

SSA sends the State the data of every Extra Help application it decides, unless the person
objected, and that starts an application for the Medicare Savings Programs (Social Security Act
1935(a)(4), 1144(c); 210-RICR-40-05-1 section 1.7.3(A)(2)). The fields and what they mean are
SSA's: CMS SMDL #10-003, Appendix A (2010), and SSA's "LIS Data For MSP" (2025). Their byte
positions and number encoding are in the State's agreement with SSA, which isn't public, so the
State's file transfer turns each record into this, one JSON object a line.

Only what a decision uses is taken. The address, phone, Medicare claim number, sex, burial
answer, and SSA's own subsidy figures are refused rather than stored.
"""

from decimal import Decimal
from typing import Literal, Self

from pydantic import Field, SecretStr, StrictBool, ValidationError, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.schemas.snap_application import Amount, IsoDate, Name, _Model, _Problem

DenialReason = Literal["NAB", "FTC", "RES", "INC"]


class LeadPerson(_Model):
    """The applicant, or their spouse who lives with them: SSA's record of the person."""

    ssn: SecretStr
    given_name: Name
    middle_name: Name | None = None
    family_name: Name
    suffix: Name | None = None
    birth_date: IsoDate


class LisLead(_Model):
    """One SSA record. Dates are SSA's ``MMDDCCYY`` as ISO dates; amounts are gross, before any
    SSI exclusion. Unearned income and resources are those of the applicant and their spouse
    together, unearned income for a month. Wages and self-employment are each person's, for a
    year (SMDL #10-003, Appendix A)."""

    applicant: LeadPerson
    spouse: LeadPerson | None
    application_date: IsoDate  # of the Extra Help application: the date the MSP one is filed
    subsidy_approved: StrictBool
    decided_on: IsoDate
    denial_reasons: list[DenialReason] = Field(max_length=4)
    stopped_at_question_3: StrictBool  # resources over the Extra Help limit: nothing more asked
    bank_accounts: Amount
    investments: Amount
    cash: Amount
    real_estate: Amount  # other than the home
    social_security: Amount
    railroad_retirement: Amount
    veterans_benefits: Amount
    pensions_and_annuities: Amount
    other_unearned: Amount
    wages: Amount
    spouse_wages: Amount
    self_employment: Amount
    spouse_self_employment: Amount
    self_employment_loss: Amount
    spouse_self_employment_loss: Amount

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        problems = list(self._problems())
        if problems:
            raise ValidationError.from_exception_data(
                type(self).__name__,
                [
                    InitErrorDetails(type=PydanticCustomError(code, message), loc=loc, input=None)
                    for code, loc, message in problems
                ],
                hide_input=True,
            )
        return self

    @property
    def figures_reported(self) -> bool:
        """Whether SSA had the income and resources: not when the person stopped at question 3
        or was denied for not giving SSA what it asked for (FTC)."""
        return not self.stopped_at_question_3 and "FTC" not in self.denial_reasons

    @property
    def without_medicare(self) -> bool:
        """SSA found the person has no Part A or Part B (NAB)."""
        return "NAB" in self.denial_reasons

    def _problems(self) -> list[_Problem]:
        found: list[_Problem] = []
        if self.decided_on < self.application_date:
            found.append(("decided_before_filed", ("decided_on",), "Before the application date"))
        if self.subsidy_approved == bool(self.denial_reasons):
            message = "A denial, and only a denial, has reasons"
            found.append(("answers_conflict", ("denial_reasons",), message))
        if len(set(self.denial_reasons)) != len(self.denial_reasons):
            found.append(("duplicate", ("denial_reasons",), "Each reason once"))
        people = [("applicant", self.applicant)]
        if self.spouse is not None:
            people.append(("spouse", self.spouse))
            same = self.spouse.ssn.get_secret_value() == self.applicant.ssn.get_secret_value()
            if same:
                found.append(("same_person", ("spouse", "ssn"), "The spouse has their own number"))
        for where, person in people:
            if person.birth_date > self.application_date:
                message = "Born after the application date"
                found.append(("birth_after_application", (where, "birth_date"), message))
        if self.spouse is None:
            for name in ("spouse_wages", "spouse_self_employment", "spouse_self_employment_loss"):
                if Decimal(getattr(self, name)):
                    found.append(("no_spouse", (name,), "There is no spouse on the record"))
        return found
