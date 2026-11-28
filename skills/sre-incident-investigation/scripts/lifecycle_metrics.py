#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIELDS = ("Outage start", "Detected", "Mitigated", "Outage end", "Incident end")
LINE = re.compile(rf"^- ({'|'.join(FIELDS)}) \(UTC\): (\S+)$")
EXIT = re.compile(r"^- Exit criteria: (\S.*)$")
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%MZ"
PLACEHOLDERS = ("unknown", "pending")
EXIT_STATES = ("PLAN-READY", "PLAN-READY-WITH-CONDITIONS", "EXECUTING", "VERIFIED")
VERIFIED_FIELDS = FIELDS[1:]
DURATIONS = (
    ("time to detect", "Outage start", "Detected"),
    ("time to mitigate", "Detected", "Mitigated"),
    ("outage duration", "Outage start", "Outage end"),
    ("incident duration", "Detected", "Incident end"),
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute incident lifecycle durations from report section 1."
    )
    parser.add_argument("--report", required=True, type=Path)
    return parser.parse_args(argv)


def parse_value(text: str) -> datetime | str | None:
    if text in PLACEHOLDERS:
        return text
    try:
        return datetime.strptime(text, TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_lifecycle(lines: list[str]) -> tuple[dict[str, datetime | str], list[str]]:
    values: dict[str, datetime | str] = {}
    violations = []
    seen = set()
    for line in lines:
        match = LINE.match(line)
        if not match or match.group(1) in seen:
            continue
        field, raw = match.groups()
        seen.add(field)
        value = parse_value(raw)
        if value is None:
            violations.append(
                f"lifecycle '{field}' must be YYYY-MM-DDTHH:MMZ, unknown or pending"
            )
            continue
        values[field] = value
    violations += [
        f"section 1 must contain '- {field} (UTC): <YYYY-MM-DDTHH:MMZ|unknown|pending>'"
        for field in FIELDS
        if field not in seen
    ]
    return values, violations


def order_violations(values: dict[str, datetime | str]) -> list[str]:
    stamped = [
        (field, values[field])
        for field in FIELDS
        if isinstance(values.get(field), datetime)
    ]
    return [
        f"lifecycle '{later}' is earlier than '{earlier}'"
        for index, (earlier, start) in enumerate(stamped)
        for later, end in stamped[index + 1:]
        if end < start
    ]


def exit_violations(lines: list[str], state: str | None) -> list[str]:
    if state not in EXIT_STATES:
        return []
    match = next(filter(None, map(EXIT.match, lines)), None)
    if not match or match.group(1).strip() == "pending":
        return [
            "section 1 must contain '- Exit criteria: <SLI condition and stable "
            "window>' from PLAN-READY on"
        ]
    return []


def verified_violations(values: dict[str, datetime | str], state: str | None) -> list[str]:
    if state != "VERIFIED":
        return []
    return [
        f"VERIFIED requires a timestamp for '{field}'"
        for field in VERIFIED_FIELDS
        if values.get(field) in PLACEHOLDERS
    ]


def lifecycle_violations(lines: list[str], state: str | None) -> list[str]:
    values, violations = parse_lifecycle(lines)
    violations += order_violations(values)
    violations += exit_violations(lines, state)
    violations += verified_violations(values, state)
    return violations


def format_duration(delta: timedelta) -> str:
    hours, minutes = divmod(int(delta.total_seconds() // 60), 60)
    return f"{hours}h {minutes}m"


def durations(values: dict[str, datetime | str]) -> list[tuple[str, str]]:
    result = []
    for name, start, end in DURATIONS:
        first, last = values.get(start), values.get(end)
        if isinstance(first, datetime) and isinstance(last, datetime):
            result.append((name, format_duration(last - first)))
        else:
            result.append((name, "n/a"))
    return result


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        lines = args.report.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        print(f"cannot read report: {error}", file=sys.stderr)
        return 2
    values, violations = parse_lifecycle(lines)
    violations += order_violations(values)
    if violations:
        for violation in violations:
            print(f"invalid: {violation}", file=sys.stderr)
        return 2
    for name, value in durations(values):
        print(f"{name}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
