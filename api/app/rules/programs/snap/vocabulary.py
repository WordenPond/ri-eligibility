"""Everything the SNAP decision pages can show from the rules (#135): the tokens of
``snap.eligibility``, and every reason code the SNAP rules declare. See ``app.rules.vocabulary``.

``python -m app.rules.programs.snap.vocabulary`` prints the list as JSON; ``--sha`` prints a hash
of it. ``make snap-words`` writes both for the two test containers (which share no files).
"""

import sys

from app.rules import Program
from app.rules.vocabulary import Vocabulary

SNAP_ELIGIBILITY = "snap.eligibility"
SNAP = Vocabulary((SNAP_ELIGIBILITY,), frozenset({Program.SNAP}))

page_tokens = SNAP.page_tokens
canonical_json = SNAP.canonical_json
digest = SNAP.digest
main = SNAP.main

if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
