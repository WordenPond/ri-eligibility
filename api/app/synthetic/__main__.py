"""CLI: python -m app.synthetic --seed N --out PATH [--copies K] [--reference-date YYYY-MM-DD]"""

import argparse
from datetime import date
from pathlib import Path

from app.synthetic.generator import generate


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic household fixtures.")
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--copies", type=int, default=1, help="copies of each archetype")
    parser.add_argument("--reference-date", type=date.fromisoformat, default=date(2027, 1, 1))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    fixtures = generate(args.seed, args.reference_date, args.copies)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(fixtures.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(fixtures.households)} households to {args.out}")


if __name__ == "__main__":
    main()
