#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ASSESSMENT_TITLE = "# Test Assessment"
HEADER_FIELDS = ("Target", "Scope", "Environment & Version")
MODE_FIELD = "Verification mode"
VERIFICATION_MODES = ("CHANGE", "SYSTEM", "REGRESSION", "REPRODUCTION")
SECTIONS = (
    "Summary",
    "Architecture & Impact",
    "Risk & Coverage Matrix",
    "Execution Summary",
    "Findings",
    "Defect & Failure Analysis",
    "Remediation & Regression Guard",
    "Residual Risks & Limitations",
    "Recommendation",
)
MATRIX_HEADER = ("Capability", "Risk (I x L)", "Layers Executed", "Result", "Evidence / Notes")
RISK_VALUES = ("1", "2", "3", "4", "6", "9")
RESULT_VALUES = ("PASS", "FAIL", "NOT RUN")
RECOMMENDATIONS = ("PASS", "PASS WITH RISKS", "FAIL", "INCONCLUSIVE")
NEEDS_RATIONALE = ("PASS WITH RISKS", "INCONCLUSIVE")
HIGH_RISK = 6
DEFECT_FIELDS = (
    "Title",
    "Component / Version",
    "Environment",
    "Related Ticket / Incident",
    "Expected Result",
    "Actual Result",
)
SEVERITIES = ("Critical", "High", "Medium", "Low")
PRIORITIES = ("P0", "P1", "P2", "P3")
REPRODUCTION_RATE = re.compile(r"\b\d+/\d+\b")
ITEM = re.compile(r"^- \S")
STEP = re.compile(r"^\d+\. \S")
LABEL = re.compile(r"^[A-Z][^:]*:")
SECTION = re.compile(r"^## (.+?)\s*$")
SEPARATOR = re.compile(r"^:?-+:?$")
TRIGGER_LINE = re.compile(r"^- Trigger & Failing Layer: \S")
BLAST_LINE = re.compile(r"^- Blast Radius: \S")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check a QA Test Assessment and defect reports against the skill templates."
    )
    parser.add_argument("--assessment", type=Path)
    parser.add_argument("--defect", type=Path)
    return parser.parse_args(argv)


def field_value(lines: list[str], name: str) -> str | None:
    prefix = f"{name}:"
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return None


def table_rows(lines: list[str]) -> list[list[str]]:
    rows = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not all(SEPARATOR.match(cell) for cell in cells):
            rows.append(cells)
    return rows


def split_sections(lines: list[str]) -> tuple[list[str], list[str], dict[str, list[str]]]:
    header: list[str] = []
    order: list[str] = []
    bodies: dict[str, list[str]] = {}
    current = None
    for line in lines:
        match = SECTION.match(line)
        if match:
            current = match.group(1)
            order.append(current)
            bodies.setdefault(current, [])
        elif current is None:
            header.append(line)
        else:
            bodies[current].append(line)
    return header, order, bodies


def header_violations(header: list[str]) -> list[str]:
    content = [line for line in header if line.strip()]
    violations = []
    if not content or content[0].strip() != ASSESSMENT_TITLE:
        violations.append(f"the first line must be '{ASSESSMENT_TITLE}'")
    if field_value(header, "Mode") is not None:
        violations.append(f"use '{MODE_FIELD}:' instead of 'Mode:'")
    for name in HEADER_FIELDS:
        if not field_value(header, name):
            violations.append(f"header field '{name}:' is missing or empty")
    mode = field_value(header, MODE_FIELD)
    if not mode:
        violations.append(f"header field '{MODE_FIELD}:' is missing or empty")
    else:
        invalid = [value for value in (part.strip() for part in mode.split(",")) if value not in VERIFICATION_MODES]
        if invalid:
            violations.append(
                f"'{MODE_FIELD}:' values must be from {', '.join(VERIFICATION_MODES)}: {', '.join(invalid)}"
            )
    return violations


def order_violations(order: list[str]) -> list[str]:
    positions = [order.index(name) if name in order else None for name in SECTIONS]
    violations = [
        f"section '## {name}' is missing" for name, position in zip(SECTIONS, positions) if position is None
    ]
    present = [position for position in positions if position is not None]
    if present != sorted(present):
        violations.append(f"sections must appear in this order: {', '.join(SECTIONS)}")
    return violations


def matrix_rows(bodies: dict[str, list[str]]) -> tuple[list[list[str]], list[str]]:
    table = table_rows(bodies.get("Risk & Coverage Matrix", []))
    if not table or tuple(table[0]) != MATRIX_HEADER:
        return [], [f"the matrix header must be '| {' | '.join(MATRIX_HEADER)} |'"]
    rows = table[1:]
    if not rows:
        return [], ["the matrix needs at least one capability row"]
    violations = []
    valid = []
    for row in rows:
        if len(row) != len(MATRIX_HEADER):
            violations.append(f"matrix row '{row[0]}' must have {len(MATRIX_HEADER)} cells")
            continue
        if row[1] not in RISK_VALUES:
            violations.append(f"matrix row '{row[0]}' Risk must be one of {', '.join(RISK_VALUES)}")
        if row[3] not in RESULT_VALUES:
            violations.append(f"matrix row '{row[0]}' Result must be {' | '.join(RESULT_VALUES)}")
        valid.append(row)
    return valid, violations


def recommendation_value(bodies: dict[str, list[str]]) -> tuple[str | None, list[str]]:
    content = [line.strip() for line in bodies.get("Recommendation", []) if line.strip()]
    if not content or content[0] not in RECOMMENDATIONS:
        return None, [f"the recommendation must be one of {' | '.join(RECOMMENDATIONS)}"]
    value = content[0]
    if value in NEEDS_RATIONALE and not any(ITEM.match(line) for line in content[1:]):
        return value, [f"{value} needs at least one '- ' rationale line"]
    return value, []


def consistency_violations(
    recommendation: str | None, rows: list[list[str]], bodies: dict[str, list[str]]
) -> list[str]:
    violations = []
    if recommendation == "PASS":
        if any(row[3] == "FAIL" for row in rows):
            violations.append("PASS is not allowed while a matrix row is FAIL")
        if any(row[3] == "NOT RUN" and row[1] in RISK_VALUES and int(row[1]) >= HIGH_RISK for row in rows):
            violations.append(f"PASS is not allowed while a row with risk {HIGH_RISK} or higher is NOT RUN")
    if recommendation == "PASS WITH RISKS" and not any(
        line.strip() for line in bodies.get("Residual Risks & Limitations", [])
    ):
        violations.append("PASS WITH RISKS needs a non-empty 'Residual Risks & Limitations' section")
    return violations


def validate_assessment(text: str) -> tuple[str | None, list[str]]:
    header, order, bodies = split_sections(text.splitlines())
    violations = header_violations(header) + order_violations(order)
    rows, row_violations = matrix_rows(bodies)
    recommendation, recommendation_violations = recommendation_value(bodies)
    violations += row_violations + recommendation_violations
    violations += consistency_violations(recommendation, rows, bodies)
    return recommendation, violations


def split_defects(text: str) -> list[list[str]]:
    reports: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("Title:"):
            reports.append([])
        if reports:
            reports[-1].append(line)
    return reports


def block_items(lines: list[str], label: str) -> list[str] | None:
    if label not in lines:
        return None
    items = []
    for line in lines[lines.index(label) + 1:]:
        if not line.strip():
            continue
        if LABEL.match(line):
            break
        items.append(line.strip())
    return items


def defect_violations(lines: list[str]) -> list[str]:
    violations = [
        f"field '{name}:' is missing or empty" for name in DEFECT_FIELDS if not field_value(lines, name)
    ]
    if field_value(lines, "Severity") not in SEVERITIES:
        violations.append(f"Severity must be {' | '.join(SEVERITIES)}")
    if field_value(lines, "Priority") not in PRIORITIES:
        violations.append(f"Priority must be {' | '.join(PRIORITIES)}")
    if not REPRODUCTION_RATE.search(field_value(lines, "Reproduction Rate") or ""):
        violations.append("Reproduction Rate must contain '<n>/<m>'")
    for label, pattern, kind in (
        ("Preconditions:", ITEM, "'- ' item"),
        ("Reproduction Steps:", STEP, "numbered step"),
        ("Evidence:", ITEM, "'- ' item"),
        ("Recommended Remediation & Regression Guard:", ITEM, "'- ' item"),
    ):
        items = block_items(lines, label)
        if not items or not any(pattern.match(item) for item in items):
            violations.append(f"'{label}' needs at least one {kind}")
    analysis = block_items(lines, "Failure Analysis:") or []
    if not any(TRIGGER_LINE.match(item) for item in analysis):
        violations.append("'Failure Analysis:' needs '- Trigger & Failing Layer: <text>'")
    if not any(BLAST_LINE.match(item) for item in analysis):
        violations.append("'Failure Analysis:' needs '- Blast Radius: <text>'")
    return violations


def validate_defects(text: str) -> tuple[int, list[str]]:
    reports = split_defects(text)
    if not reports:
        return 0, ["no defect report starts with 'Title:'"]
    violations = [
        f"defect {number}: {violation}"
        for number, report in enumerate(reports, 1)
        for violation in defect_violations(report)
    ]
    return len(reports), violations


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.assessment is None and args.defect is None:
        print("invalid: pass --assessment and/or --defect", file=sys.stderr)
        return 2
    messages = []
    violations = []
    try:
        if args.assessment is not None:
            recommendation, found = validate_assessment(read_text(args.assessment))
            violations += found
            messages.append(f"assessment ok: {recommendation}")
        if args.defect is not None:
            count, found = validate_defects(read_text(args.defect))
            violations += found
            messages.append(f"defect ok: {count} reports")
    except (OSError, UnicodeDecodeError) as error:
        print(f"cannot read file: {error}", file=sys.stderr)
        return 2
    if violations:
        for violation in violations:
            print(f"invalid: {violation}", file=sys.stderr)
        return 2
    print("\n".join(messages))
    return 0


if __name__ == "__main__":
    sys.exit(main())
