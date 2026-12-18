"""Everything the decision pages of the programs counted by the SSI method can show from the rules
(#254): the Medicare Savings Programs (``msp.application``), Medicaid for elders and adults with
disabilities (``abd.ead_application``) and long-term services and supports (``ltss.application``).
They share one page (``SsiResult.tsx``) and its explanation. The tokens are those of their golden
cases, and the reason codes of every rule those cases reach. See ``app.rules.vocabulary``.

``python -m app.rules.programs.ssi_vocabulary`` prints the list as JSON; ``--sha`` prints a hash of
it. ``make snap-words`` writes both, with SNAP's, for the two test containers.
"""

import sys

from app.rules.vocabulary import Vocabulary

SSI = Vocabulary(("msp.application", "abd.ead_application", "ltss.application"))

page_tokens = SSI.page_tokens
canonical_json = SSI.canonical_json
digest = SSI.digest
main = SSI.main

if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
