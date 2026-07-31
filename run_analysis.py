"""CLI entry point used to run the analysis pipeline without Streamlit."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from src.config import load_config
from src.pipeline import analyse, requests_to_dicts


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Lab Coach monitor pipeline.")
    parser.add_argument(
        "--input",
        default="DATA channel..json",
        help="Path to the Discord export JSON file.",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to the YAML config.",
    )
    parser.add_argument(
        "--output",
        help="Optional CSV output path. Without it, the script prints a summary only.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="How many top missed requests to show in the summary.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    parsed, requests, debug = analyse(args.input, config)

    counts = Counter(r.status for r in requests)
    print(f"Loaded {debug['message_count']} messages ({debug['skipped_message_count']} skipped).")
    print(f"Detected {debug['candidate_count']} candidate requests.")
    print(f"Lab Coach accounts: {debug['lab_coach_count']}.")
    print("Status breakdown:")
    for status, count in sorted(counts.items()):
        print(f"  - {status}: {count}")

    missed = sorted(
        (r for r in requests if r.status == "missed"),
        key=lambda r: r.created_at,
    )
    print(f"\nFirst {min(args.limit, len(missed))} missed requests (earliest first):")
    for req in missed[: args.limit]:
        print(
            f"  - {req.created_at.isoformat()} | {req.requester.display_name} | "
            f"conf={req.confidence:.2f} | {req.root_content[:80]}"
        )

    if args.output:
        import csv

        rows = requests_to_dicts(requests)
        if rows:
            keys = list(rows[0].keys())
            with open(args.output, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=keys)
                writer.writeheader()
                for row in rows:
                    writer.writerow(row)
            print(f"\nWrote CSV to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
