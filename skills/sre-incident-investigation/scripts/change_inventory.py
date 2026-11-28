#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

TIME_FORMAT = "%Y-%m-%dT%H:%MZ"
ROW_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
STAMP_FORMAT = "%Y%m%dT%H%MZ"
K8S_TIME_FORMATS = ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ")
CHANGE_REASONS = ("ScalingReplicaSet", "SuccessfulRescale")
REVISION_ANNOTATION = "deployment.kubernetes.io/revision"
MESSAGE_LIMIT = 200
KUBECTL_TIMEOUT = 120
QUERIES = (
    ("replicasets", ("get", "replicasets", "-o", "json")),
    ("controllerrevisions", ("get", "controllerrevisions", "-o", "json")),
    ("events", ("get", "events", "-o", "json")),
    (
        "managed",
        (
            "get",
            "configmaps,deployments,statefulsets,daemonsets",
            "--show-managed-fields",
            "-o",
            "json",
        ),
    ),
)


def parse_time(text: str) -> datetime:
    try:
        return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DDTHH:MMZ: {text}") from error


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="List read-only Kubernetes changes in a time window as incident evidence."
    )
    parser.add_argument("--context", required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--since", required=True, type=parse_time)
    parser.add_argument("--until", required=True, type=parse_time)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--kubectl", default="kubectl")
    return parser.parse_args(argv)


def parse_k8s_time(text: str | None) -> datetime | None:
    for fmt in K8S_TIME_FORMATS:
        try:
            return datetime.strptime(text or "", fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def kubectl_command(kubectl: str, context: str, namespace: str, args: tuple[str, ...]) -> list[str]:
    return [kubectl, "--context", context, "-n", namespace, *args]


def run_kubectl(command: list[str]) -> dict:
    out = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True,
        timeout=KUBECTL_TIMEOUT,
    ).stdout
    return json.loads(out)


def owner_name(metadata: dict, kind: str) -> str:
    owners = metadata.get("ownerReferences") or []
    if owners:
        return f"{owners[0]['kind'].lower()}/{owners[0]['name']}"
    return f"{kind.lower()}/{metadata.get('name', '?')}"


def container_images(template: dict) -> str:
    containers = (template.get("spec") or {}).get("containers") or []
    return ", ".join(container.get("image", "?") for container in containers) or "-"


def revision_rows(items: list[dict], kind: str) -> list[dict]:
    rows = []
    for item in items:
        metadata = item.get("metadata") or {}
        created = parse_k8s_time(metadata.get("creationTimestamp"))
        if created is None:
            continue
        if kind == "ReplicaSet":
            revision = (metadata.get("annotations") or {}).get(REVISION_ANNOTATION, "?")
            template = (item.get("spec") or {}).get("template") or {}
        else:
            revision = item.get("revision", "?")
            template = ((item.get("data") or {}).get("spec") or {}).get("template") or {}
        rows.append(
            {
                "time": created,
                "kind": kind,
                "object": owner_name(metadata, kind),
                "change": f"revision {revision}",
                "detail": container_images(template),
            }
        )
    return rows


def event_time(event: dict) -> datetime | None:
    candidates = (
        event.get("lastTimestamp"),
        event.get("eventTime"),
        (event.get("series") or {}).get("lastObservedTime"),
        event.get("firstTimestamp"),
        (event.get("metadata") or {}).get("creationTimestamp"),
    )
    return next(filter(None, map(parse_k8s_time, candidates)), None)


def event_rows(items: list[dict]) -> list[dict]:
    rows = []
    for event in items:
        kind, reason = event.get("type", "?"), event.get("reason", "?")
        stamp = event_time(event)
        if stamp is None or (kind != "Warning" and reason not in CHANGE_REASONS):
            continue
        involved = event.get("involvedObject") or {}
        message = " ".join((event.get("message") or "").split())[:MESSAGE_LIMIT]
        count = event.get("count") or 1
        rows.append(
            {
                "time": stamp,
                "kind": "Event",
                "object": f"{involved.get('kind', '?').lower()}/{involved.get('name', '?')}",
                "change": f"{kind} {reason}",
                "detail": f"{message} (x{count})" if count > 1 else message or "-",
            }
        )
    return rows


def managed_rows(items: list[dict]) -> list[dict]:
    rows = []
    for item in items:
        metadata = item.get("metadata") or {}
        kind = item.get("kind", "?")
        for field in metadata.get("managedFields") or []:
            stamp = parse_k8s_time(field.get("time"))
            if stamp is None:
                continue
            rows.append(
                {
                    "time": stamp,
                    "kind": kind,
                    "object": f"{kind.lower()}/{metadata.get('name', '?')}",
                    "change": f"{field.get('operation', '?')} by {field.get('manager', '?')}",
                    "detail": field.get("subresource") or "-",
                }
            )
    return rows


def latest_before(rows: list[dict], since: datetime) -> list[dict]:
    latest: dict[str, dict] = {}
    for row in rows:
        known = latest.get(row["object"])
        if row["time"] < since and (known is None or row["time"] > known["time"]):
            latest[row["object"]] = row
    return [{**row, "change": f"{row['change']} (before window)"} for row in latest.values()]


def select_window(
    revisions: list[dict], others: list[dict], since: datetime, until: datetime
) -> list[dict]:
    rows = [row for row in revisions + others if since <= row["time"] <= until]
    rows += latest_before(revisions, since)
    return sorted(rows, key=lambda row: (row["time"], row["object"]))


def render(commands: list[list[str]], rows: list[dict], since: datetime, until: datetime) -> str:
    lines = [f"CHANGE INVENTORY {since.strftime(TIME_FORMAT)}..{until.strftime(TIME_FORMAT)}"]
    lines += [f"$ {' '.join(command)}" for command in commands]
    lines += ["", "time | kind | object | change | detail"]
    lines += [
        f"{row['time'].strftime(ROW_TIME_FORMAT)} | {row['kind']} | {row['object']} | "
        f"{row['change']} | {row['detail']}"
        for row in rows
    ]
    return "\n".join(lines) + "\n"


def output_path(out: Path, since: datetime, until: datetime) -> Path:
    return out / f"change-inventory-{since.strftime(STAMP_FORMAT)}-{until.strftime(STAMP_FORMAT)}.txt"


def failure_text(error: Exception) -> str:
    stderr = getattr(error, "stderr", None)
    return f"{error}: {stderr.strip()}" if isinstance(stderr, str) and stderr.strip() else str(error)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.since > args.until:
        print("invalid: --since must not be later than --until", file=sys.stderr)
        return 2
    commands = []
    results = {}
    for name, query in QUERIES:
        command = kubectl_command(args.kubectl, args.context, args.namespace, query)
        commands.append(command)
        try:
            results[name] = run_kubectl(command).get("items") or []
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as error:
            print(f"kubectl failed: {failure_text(error)}", file=sys.stderr)
            return 2
    revisions = revision_rows(results["replicasets"], "ReplicaSet")
    revisions += revision_rows(results["controllerrevisions"], "ControllerRevision")
    others = event_rows(results["events"]) + managed_rows(results["managed"])
    rows = select_window(revisions, others, args.since, args.until)
    args.out.mkdir(parents=True, exist_ok=True)
    path = output_path(args.out, args.since, args.until)
    path.write_text(render(commands, rows, args.since, args.until), encoding="utf-8")
    print(f"{path}\nrows: {len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
