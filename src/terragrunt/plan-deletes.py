#!/usr/bin/env python3
"""Prints the addresses a saved plan deletes or replaces, one per line.

Reads `terraform show -json <plan>` on stdin. The apply guard
(apply-guard.sh) refuses a plan with any of them unless the destroys were
approved. Exit 0 with nothing printed: the plan deletes nothing.
"""
import json
import sys


def deletes(plan: dict) -> list:
    """Addresses whose change includes a delete (a destroy or a replace)."""
    out = []
    for rc in plan.get("resource_changes") or []:
        actions = (rc.get("change") or {}).get("actions") or []
        if "delete" in actions:
            out.append(rc.get("address", "?"))
    return out


def main() -> int:
    try:
        plan = json.load(sys.stdin)
    except json.JSONDecodeError as e:
        print(f"plan-deletes: not a JSON plan ({e})", file=sys.stderr)
        return 2
    for address in deletes(plan):
        print(address)
    return 0


if __name__ == "__main__":
    sys.exit(main())
