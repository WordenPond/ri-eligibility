"""``python -m app.manual build OUT``: write the policy manual site into the folder OUT."""

import sys
from pathlib import Path

from app.core.config import get_settings
from app.golden import load_cases
from app.manual import render_site
from app.params import load_tree
from app.rules import REGISTRY, load_rules


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "build":
        print("usage: python -m app.manual build OUT", file=sys.stderr)
        return 2
    load_rules()
    site = render_site(load_tree(), REGISTRY, load_cases(), get_settings().release_ref)
    out = Path(argv[1])
    for path, content in site.pages.items():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    print(f"manual: {len(site.pages)} files written to {out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
