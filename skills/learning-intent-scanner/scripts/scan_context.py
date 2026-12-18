#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SEPARATOR_RE = re.compile(r"^={40,}\s*$")
TICKET_KEY_RE = re.compile(r"^TICKET:\s*(\S+)", re.MULTILINE)
TICKET_SUMMARY_RE = re.compile(r"^\s*Summary:\s*(.+)$", re.MULTILINE)
REPORT_SECTION_RE = re.compile(r"^##\s+(\d+)\.\s+(.+)$", re.MULTILINE)
META_BULLET_RE = re.compile(r"^-\s+([^:]+):\s*(.*)$")

ACTIVE_OUTAGE_STATUSES = {"investigating", "mitigating", "recurring"}
SAFE_STABILIZED_STATUSES = {"recovered", "monitoring", "resolved"}


def resolve_worklog_path(root: Path, target: str) -> tuple[Path, bool]:
    direct = Path(target)
    if direct.is_file():
        in_done = "done" in direct.resolve().parts
        return direct.resolve(), not in_done

    rel = root / target
    if rel.is_file():
        in_done = "done" in rel.resolve().parts
        return rel.resolve(), not in_done

    key = target.strip().upper()
    worklog_dir = root / "worklog"
    if worklog_dir.is_dir():
        active_matches = sorted(
            p
            for p in worklog_dir.glob(f"*_{key}*.log")
            if not p.name.endswith("_jira.log") and not p.name.endswith("_raw.log")
        )
        if active_matches:
            return active_matches[-1].resolve(), True

        done_dir = worklog_dir / "done"
        if done_dir.is_dir():
            done_matches = sorted(
                p
                for p in done_dir.glob(f"*_{key}*.log")
                if not p.name.endswith("_jira.log") and not p.name.endswith("_raw.log")
            )
            if done_matches:
                return done_matches[-1].resolve(), False

    raise FileNotFoundError(f"worklog not found for target: {target}")


def extract_worklog_sections(text: str) -> dict[str, str]:
    lines = text.splitlines()
    sections: dict[str, str] = {}
    idx = 0
    total = len(lines)
    current_name: str | None = None
    buffer: list[str] = []

    while idx < total:
        if SEPARATOR_RE.match(lines[idx].strip()):
            header_lines: list[str] = []
            end_idx = idx + 1
            while end_idx < total and not SEPARATOR_RE.match(lines[end_idx].strip()):
                header_lines.append(lines[end_idx])
                end_idx += 1
            if end_idx < total and header_lines:
                if current_name is not None:
                    sections[current_name] = "\n".join(buffer).strip()
                    buffer = []
                joined_header = "\n".join(header_lines).strip()
                if joined_header.lstrip().startswith("TICKET:"):
                    sections["TICKET"] = joined_header
                    current_name = None
                else:
                    current_name = joined_header.strip()
                idx = end_idx + 1
                continue
        if current_name is not None:
            buffer.append(lines[idx])
        idx += 1

    if current_name is not None:
        sections[current_name] = "\n".join(buffer).strip()
    return sections


def summarize_worklog(path: Path, active_r29: bool) -> dict:
    text = path.read_text(encoding="utf-8")
    sections = extract_worklog_sections(text)
    ticket_block = sections.get("TICKET", "")
    key_match = TICKET_KEY_RE.search(ticket_block)
    summary_match = TICKET_SUMMARY_RE.search(ticket_block)

    repos = [
        line.strip()
        for line in sections.get("REFERENCED REPOSITORIES", "").splitlines()
        if line.strip()
    ]
    findings = [
        line.strip()
        for line in sections.get("FINDINGS", "").splitlines()
        if line.strip()
    ][:12]
    actions = [
        line.strip()
        for line in sections.get("PROPOSED ACTIONS", "").splitlines()
        if line.strip().startswith("[")
    ]

    return {
        "kind": "worklog",
        "allowed": True,
        "path": str(path),
        "ticket_key": key_match.group(1).strip() if key_match else path.stem,
        "active_r29": active_r29,
        "status": sections.get("STATUS", "").strip(),
        "summary": summary_match.group(1).strip() if summary_match else "",
        "referenced_repositories": repos,
        "findings_lines": findings,
        "proposed_actions": actions,
    }


def resolve_incident_dir(root: Path, target: str) -> Path:
    direct = Path(target)
    if direct.is_file() and direct.name == "report.md":
        return direct.parent.resolve()
    if direct.is_dir() and (direct / "report.md").is_file():
        return direct.resolve()

    rel = root / target
    if rel.is_file() and rel.name == "report.md":
        return rel.parent.resolve()
    if rel.is_dir() and (rel / "report.md").is_file():
        return rel.resolve()

    inc = root / "incidents" / target.strip()
    if inc.is_dir() and (inc / "report.md").is_file():
        return inc.resolve()

    raise FileNotFoundError(f"incident report.md not found for target: {target}")


def parse_incident_report(text: str) -> tuple[dict[str, str], dict[str, str]]:
    matches = list(REPORT_SECTION_RE.finditer(text))
    sections: dict[str, str] = {}
    for pos, match in enumerate(matches):
        sec_num = match.group(1)
        start = match.end()
        end = matches[pos + 1].start() if pos + 1 < len(matches) else len(text)
        sections[sec_num] = text[start:end].strip()

    meta: dict[str, str] = {}
    for raw_line in sections.get("1", "").splitlines():
        bullet = META_BULLET_RE.match(raw_line.strip())
        if bullet:
            meta[bullet.group(1).strip()] = bullet.group(2).strip()
    return meta, sections


def check_outage_circuit_breaker(meta: dict[str, str]) -> tuple[bool, str]:
    raw_status = meta.get("Status", "").strip().lower()
    status_token = raw_status.split()[0].strip(",;") if raw_status else ""
    report_state = meta.get("Report state", "").strip().upper().split()[0] if meta.get("Report state") else ""

    if status_token in ACTIVE_OUTAGE_STATUSES:
        return (
            False,
            f"active production incident status '{status_token}' blocks learning; defer to sre-incident-investigation",
        )
    if status_token in SAFE_STABILIZED_STATUSES or report_state == "VERIFIED":
        return True, "incident stabilized"
    return (
        False,
        f"unstabilized incident state (status='{status_token or 'unknown'}', report_state='{report_state or 'unknown'}'); defer to sre-incident-investigation",
    )


def summarize_incident(incident_dir: Path, mode: str) -> dict:
    report_path = incident_dir / "report.md"
    report_text = report_path.read_text(encoding="utf-8")
    meta, sections = parse_incident_report(report_text)
    allowed, reason = check_outage_circuit_breaker(meta)

    if not allowed:
        return {
            "kind": "incident",
            "incident_key": incident_dir.name,
            "mode": mode,
            "allowed": False,
            "defer_to": "sre-incident-investigation",
            "reason": reason,
        }

    evidence_dir = incident_dir / "evidence"
    evidence_files = (
        sorted(
            p.relative_to(incident_dir).as_posix()
            for p in evidence_dir.rglob("*")
            if p.is_file()
        )
        if evidence_dir.is_dir()
        else []
    )

    if mode == "replay":
        timeline_lines = [
            line.strip()
            for line in sections.get("3", "").splitlines()
            if line.strip().startswith("|") and not line.strip().startswith("|---")
        ]
        initial_timeline = timeline_lines[:2]
        return {
            "kind": "incident",
            "incident_key": incident_dir.name,
            "mode": "replay",
            "allowed": True,
            "masked_sections": ["5", "6", "7", "postmortem.md"],
            "service_environment": meta.get("Affected service/environment", ""),
            "impact": meta.get("User/business impact", ""),
            "outage_start_utc": meta.get("Outage start (UTC)", ""),
            "detected_utc": meta.get("Detected (UTC)", ""),
            "architecture": sections.get("2", ""),
            "initial_timeline": initial_timeline,
            "evidence_files": evidence_files,
        }

    postmortem_path = incident_dir / "postmortem.md"
    postmortem_text = (
        postmortem_path.read_text(encoding="utf-8").strip()
        if postmortem_path.is_file()
        else ""
    )
    return {
        "kind": "incident",
        "incident_key": incident_dir.name,
        "mode": "scan",
        "allowed": True,
        "report_state": meta.get("Report state", ""),
        "status": meta.get("Status", ""),
        "service_environment": meta.get("Affected service/environment", ""),
        "impact": meta.get("User/business impact", ""),
        "architecture": sections.get("2", ""),
        "root_cause_assessment": sections.get("6", ""),
        "remediation": sections.get("7", ""),
        "postmortem": postmortem_text,
        "evidence_files": evidence_files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only worklog and incident context preloader for learning-intent-scanner."
    )
    parser.add_argument("--workspace-root", default=".")
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--worklog")
    target_group.add_argument("--incident")
    parser.add_argument("--mode", choices=("scan", "replay"), default="scan")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.workspace_root).expanduser().resolve()
    try:
        if args.worklog:
            w_path, active_r29 = resolve_worklog_path(root, args.worklog)
            payload = summarize_worklog(w_path, active_r29)
        else:
            inc_dir = resolve_incident_dir(root, args.incident)
            payload = summarize_incident(inc_dir, args.mode)
    except FileNotFoundError as err:
        print(f"scan_context: {err}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if not payload.get("allowed", False):
            print(f"BLOCKED: {payload['reason']} (defer_to={payload['defer_to']})", file=sys.stderr)
        elif payload["kind"] == "worklog":
            print(
                f"WORKLOG {payload['ticket_key']} (active_r29={payload['active_r29']}): {payload['summary']}"
            )
        else:
            print(
                f"INCIDENT {payload['incident_key']} (mode={payload['mode']}): {payload['service_environment']}"
            )

    return 0 if payload.get("allowed", False) else 3


if __name__ == "__main__":
    sys.exit(main())
