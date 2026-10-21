#!/usr/bin/env python3
"""Validate v4 specifications without touching v3.

Human-only validation is available before expansion. Full validation requires
the manually generated AI_written.md files.
"""

import argparse

from specs import validate as validator


DOMAINS = ("deskflow", "pocketflow", "retaildesk")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("domains", nargs="*", choices=DOMAINS)
    parser.add_argument("--human-only", action="store_true")
    args = parser.parse_args()
    selected = args.domains or list(DOMAINS)
    if not args.human_only:
        return validator.main(selected)

    lib = validator.library()
    bad = 0
    for domain in selected:
        result = validator.check_human(domain, lib)
        print(f"{domain}: {len(result['types'])} task types, {result['total']} tasks")
        for failure in result["fails"]:
            print(f"  FAIL {failure}")
        for note in result["notes"]:
            print(f"  note {note}")
        bad += len(result["fails"])
    print("human specifications valid" if not bad else f"{bad} human-spec problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
