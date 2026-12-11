"""Built-in fact types. Import this module to register them on :data:`REGISTRY`.

Facts that are queried heavily or used across programs get typed tables instead
(income, resources, immigration status, ...: #14, #15). These are the generic ones.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.facts.classification import DataClass, classified
from app.facts.registry import REGISTRY


@REGISTRY.fact_type(
    "pregnancy",
    1,
    "Pregnancy. A pregnant woman's MAGI household counts her plus the number of children "
    "expected (42 CFR 435.603(b)).",
)
class PregnancyV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_due_date: date = classified(DataClass.PHI)
    number_expected: int = classified(DataClass.PHI, default=1, ge=1, le=8)


@REGISTRY.fact_type(
    "student_status",
    1,
    "School enrollment. Used by SNAP student eligibility (7 CFR 273.5) and the MAGI "
    "full-time-student age option (42 CFR 435.603(f)(3)(iv)).",
)
class StudentStatusV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["secondary", "post_secondary"] = classified(DataClass.PII)
    enrollment: Literal["full_time", "half_time", "less_than_half_time"] = classified(DataClass.PII)
    school_name: str | None = classified(DataClass.PII, default=None, max_length=200)
