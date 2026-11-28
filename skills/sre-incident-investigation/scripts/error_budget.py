#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys

WINDOW = re.compile(r"^(\d+)([dh])$")
UNIT_MINUTES = {"d": 1440, "h": 60}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute the SLO error budget consumed by an incident."
    )
    parser.add_argument("--slo", required=True, type=float)
    parser.add_argument("--window", default="30d")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bad-minutes", type=float)
    source.add_argument("--bad-events", type=int)
    parser.add_argument("--total-events", type=int)
    parser.add_argument("--window-events", type=int)
    return parser.parse_args(argv)


def parse_window(text: str) -> int:
    match = WINDOW.match(text)
    if not match or int(match.group(1)) == 0:
        raise ValueError(f"window must be <N>d or <N>h with N > 0: {text}")
    return int(match.group(1)) * UNIT_MINUTES[match.group(2)]


def input_violations(args: argparse.Namespace) -> list[str]:
    violations = []
    if not 0 < args.slo < 100:
        violations.append("slo must be between 0 and 100")
    try:
        parse_window(args.window)
    except ValueError as error:
        violations.append(str(error))
    if args.bad_minutes is not None:
        if args.bad_minutes < 0:
            violations.append("bad minutes must not be negative")
        return violations
    if args.total_events is None or args.total_events <= 0:
        violations.append("request-based budgets need --total-events greater than 0")
    elif args.bad_events < 0 or args.bad_events > args.total_events:
        violations.append("bad events must be between 0 and total events")
    elif args.window_events is not None and args.window_events < args.total_events:
        violations.append("window events must not be lower than total events")
    return violations


def time_budget(slo: float, window_minutes: int, bad_minutes: float) -> dict:
    budget = window_minutes * (1 - slo / 100)
    return {"budget": f"{budget:.1f} minutes", "consumed": bad_minutes / budget * 100}


def event_budget(slo: float, bad: int, total: int, window_total: int) -> dict:
    allowed = 1 - slo / 100
    budget = window_total * allowed
    return {
        "budget": f"{budget:.1f} events",
        "consumed": bad / budget * 100,
        "burn rate": (bad / total) / allowed,
    }


def render(slo: float, window: str, result: dict) -> str:
    consumed = result["consumed"]
    remaining = (
        f"{100 - consumed:.1f}%"
        if consumed <= 100
        else f"exhausted (over by {consumed - 100:.1f}%)"
    )
    lines = [
        f"slo: {slo:g}% over {window}",
        f"budget: {result['budget']}",
        f"consumed: {consumed:.1f}%",
        f"remaining: {remaining}",
    ]
    if "burn rate" in result:
        lines.append(f"burn rate: {result['burn rate']:.1f}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    violations = input_violations(args)
    if violations:
        for violation in violations:
            print(f"invalid: {violation}", file=sys.stderr)
        return 2
    if args.bad_minutes is not None:
        result = time_budget(args.slo, parse_window(args.window), args.bad_minutes)
    else:
        result = event_budget(
            args.slo,
            args.bad_events,
            args.total_events,
            args.window_events or args.total_events,
        )
    print(render(args.slo, args.window, result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
