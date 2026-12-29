"""Everything the Medicaid decision pages can show from the rules (#254): the programs counted by
the SSI method, which are the Medicare Savings Programs (``msp.application``), Medicaid for elders
and adults with disabilities (``abd.ead_application``) and long-term services and supports
(``ltss.application``), and MAGI Medicaid (``magi.application``, #48). They share one page
(``SsiResult.tsx``) and its explanation. The tokens are those of their golden cases, and the reason
codes of every rule those cases reach. The rules ``magi.application`` applies have golden cases of
their own, which show what its cases don't reach. See ``app.rules.vocabulary``.

``python -m app.rules.programs.ssi_vocabulary`` prints the list as JSON; ``--sha`` prints a hash of
it. ``make snap-words`` writes both, with SNAP's, for the two test containers.
"""

import sys
from typing import get_args

from app.models.status import ImmigrationStatus
from app.rules.programs.magi.community_engagement import Enrolled, Exclusion, Hardship
from app.rules.vocabulary import Vocabulary

MAGI = (
    "magi.application",
    "magi.community_engagement",
    "magi.community_engagement_noncompliance",
    "magi.coverage_group",
    "magi.household",
    "magi.household_income",
    "magi.immigration_status",
    "magi.income_compatibility",
    "magi.income_reconciliation",
    "magi.reasonable_opportunity",
)
SSI = Vocabulary(
    ("msp.application", "abd.ead_application", "ltss.application", *MAGI),
    also={
        "steps": [e.value for e in Exclusion],
        "names": [f"excluded_{e.value}" for e in Exclusion],
        "choices": [
            *(e.value for e in Exclusion),
            *(h.value for h in Hardship),
            *(s.value for s in ImmigrationStatus),
            *get_args(Enrolled),
        ],
    },
)

page_tokens = SSI.page_tokens
canonical_json = SSI.canonical_json
digest = SSI.digest
main = SSI.main

if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
