#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

HEADER = re.compile(r"^--- (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}) ---$")
INCIDENT = re.compile(
    r"^INCIDENT (\S+) \| ([^|]+?) \| ([^|]+?)(?: \| Ticket: (\S+))?\s*$"
)
MODE = re.compile(r"^Mode: (\S+)")
STATUS = re.compile(r"^Status: (\S+)")
IMPACT = re.compile(r"^Impact: (.*)$")
HYPOTHESIS = re.compile(r"^H\d+\w* ")
ROOT_CAUSE = re.compile(r"^ROOT CAUSE: (.*)$")
OPEN_ACTION = re.compile(r"^- .*State: (proposed|approved)\s*$")
REPORT_ROOT_CAUSE = re.compile(r"^- Root cause \(([^)]*)\): (.*)$")
SUMMARY_LIMIT = 120


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Index SRE.log incidents and search for similar ones."
    )
    parser.add_argument("--log", default=Path("SRE.log"), type=Path)
    parser.add_argument("--incidents", default=Path("incidents"), type=Path)
    parser.add_argument("--grep")
    parser.add_argument("--service")
    parser.add_argument("--exclude")
    parser.add_argument("--stats", action="store_true")
    return parser.parse_args(argv)


def split_entries(text: str) -> list[tuple[str, list[str]]]:
    entries = []
    for line in text.splitlines():
        match = HEADER.match(line)
        if match:
            entries.append((match.group(1), []))
        elif entries:
            entries[-1][1].append(line)
    return entries


def first_group(pattern: re.Pattern, lines: list[str]) -> str | None:
    match = next(filter(None, map(pattern.match, lines)), None)
    return match.group(1) if match else None


def open_actions(lines: list[str]) -> int:
    count = 0
    in_actions = False
    for line in lines:
        if line.startswith("ACTIONS:"):
            in_actions = True
        elif line.startswith("OPEN QUESTIONS:"):
            in_actions = False
        elif in_actions and OPEN_ACTION.match(line):
            count += 1
    return count


def parse_entry(header: str, lines: list[str]) -> dict | None:
    incident = next(filter(None, map(INCIDENT.match, lines)), None)
    if not incident:
        return None
    key, environment, service, ticket = incident.groups()
    root_cause = first_group(ROOT_CAUSE, lines)
    searchable = [incident.group(0), first_group(IMPACT, lines) or "", root_cause or ""]
    searchable += [line for line in lines if HYPOTHESIS.match(line)]
    return {
        "key": key,
        "header": header,
        "environment": environment.strip(),
        "service": service.strip(),
        "ticket": ticket,
        "mode": first_group(MODE, lines) or "unknown",
        "status": first_group(STATUS, lines) or "unknown",
        "root_cause": root_cause,
        "open_actions": open_actions(lines),
        "text": "\n".join(searchable),
    }


def merge_entry(incidents: dict[str, dict], entry: dict) -> None:
    current = incidents.get(entry["key"])
    if current is None:
        incidents[entry["key"]] = {
            **entry,
            "first": entry["header"],
            "last": entry["header"],
            "entries": 1,
            "statuses": [entry["status"]],
        }
        return
    current["entries"] += 1
    current["text"] += "\n" + entry["text"]
    current["first"] = min(current["first"], entry["header"])
    if entry["status"] not in current["statuses"]:
        current["statuses"].append(entry["status"])
    if entry["header"] >= current["last"]:
        current.update(
            {
                field: entry[field]
                for field in ("environment", "service", "mode", "status", "root_cause", "open_actions")
            }
        )
        current["ticket"] = entry["ticket"] or current["ticket"]
        current["last"] = entry["header"]


def report_root_cause(incidents_dir: Path, key: str) -> str | None:
    path = incidents_dir / key / "report.md"
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = REPORT_ROOT_CAUSE.match(line)
        if match:
            return f"{match.group(1)} — {match.group(2)}"
    return None


def build_index(text: str, incidents_dir: Path) -> list[dict]:
    incidents: dict[str, dict] = {}
    for header, lines in split_entries(text):
        entry = parse_entry(header, lines)
        if entry:
            merge_entry(incidents, entry)
    for incident in incidents.values():
        incident["report_root_cause"] = report_root_cause(incidents_dir, incident["key"])
        if incident["report_root_cause"]:
            incident["text"] += "\n" + incident["report_root_cause"]
    return sorted(incidents.values(), key=lambda item: item["last"], reverse=True)


def matches(incident: dict, pattern: re.Pattern | None, service: str | None, exclude: str | None) -> bool:
    if exclude and incident["key"] == exclude:
        return False
    if service and service.lower() not in f"{incident['environment']} {incident['service']}".lower():
        return False
    return pattern is None or bool(pattern.search(incident["text"]))


def summary_line(incident: dict) -> str:
    cause = incident["report_root_cause"] or incident["root_cause"] or "none"
    return (
        f"{incident['key']} | {incident['environment']} | {incident['service']} | "
        f"ticket {incident['ticket'] or 'none'} | {incident['status']} | {incident['mode']} | "
        f"entries {incident['entries']} | {incident['first']}..{incident['last']} | "
        f"root cause: {cause[:SUMMARY_LIMIT]}"
    )


def counts(values: list[str]) -> str:
    return " ".join(f"{name}={count}" for name, count in sorted(Counter(values).items())) or "none"


def root_cause_label(incident: dict) -> str:
    return (incident["root_cause"] or "none").split(" — ")[0]


def render_stats(incidents: list[dict]) -> str:
    recurring = [item["key"] for item in incidents if "recurring" in item["statuses"]]
    return "\n".join(
        [
            f"incidents: {len(incidents)}",
            f"status: {counts([item['status'] for item in incidents])}",
            f"environment: {counts([item['environment'] for item in incidents])}",
            f"root cause: {counts([root_cause_label(item) for item in incidents])}",
            f"recurring: {', '.join(recurring) or 'none'}",
            f"open actions: {sum(item['open_actions'] for item in incidents)}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        text = args.log.read_text(encoding="utf-8", errors="replace")
        pattern = re.compile(args.grep, re.IGNORECASE) if args.grep else None
    except OSError as error:
        print(f"cannot read log: {error}", file=sys.stderr)
        return 2
    except re.error as error:
        print(f"invalid grep pattern: {error}", file=sys.stderr)
        return 2
    selected = [
        incident
        for incident in build_index(text, args.incidents)
        if matches(incident, pattern, args.service, args.exclude)
    ]
    if args.stats:
        print(render_stats(selected))
    elif selected:
        print("\n".join(map(summary_line, selected)))
    else:
        print("no incidents matched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
