#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FIX_CLAIM = re.compile(
    r"\b(fixed|removed|addressed|resolved|done|updated|changed|pushed|reverted)\b",
    re.IGNORECASE,
)
DECISIVE_STATES = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
BODY_LIMIT = 200
SHORT_SHA = 8


class GhError(RuntimeError):
    pass


def run_gh(args: list[str]) -> str:
    result = subprocess.run(
        ["gh", "api", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise GhError(lines[0] if lines else f"gh api exited {result.returncode}")
    return result.stdout


def get_json(path: str):
    return json.loads(run_gh([path]))


def get_paginated(path: str) -> list:
    separator = "&" if "?" in path else "?"
    pages = json.loads(run_gh(["--paginate", "--slurp", f"{path}{separator}per_page=100"]))
    items: list = []
    for page in pages:
        if isinstance(page, list):
            items.extend(page)
        else:
            items.append(page)
    return items


def fetch_snapshot(repo: str, pr: int) -> dict:
    base = f"repos/{repo}"
    return {
        "repo": repo,
        "pr": pr,
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pull": get_json(f"{base}/pulls/{pr}"),
        "commits": get_paginated(f"{base}/pulls/{pr}/commits"),
        "reviews": get_paginated(f"{base}/pulls/{pr}/reviews"),
        "review_comments": get_paginated(f"{base}/pulls/{pr}/comments"),
        "issue_comments": get_paginated(f"{base}/issues/{pr}/comments"),
    }


def login_of(item: dict) -> str:
    return (item.get("user") or {}).get("login") or "ghost"


def short(sha: str | None) -> str:
    return (sha or "")[:SHORT_SHA]


def one_line(text: str | None, limit: int = BODY_LIMIT) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def build_threads(review_comments: list[dict]) -> list[dict]:
    by_id = {comment["id"]: comment for comment in review_comments}

    def root_of(comment: dict) -> dict:
        seen = set()
        current = comment
        while current.get("in_reply_to_id") in by_id and current["id"] not in seen:
            seen.add(current["id"])
            current = by_id[current["in_reply_to_id"]]
        return current

    threads: dict[int, dict] = {}
    replies: dict[int, list[dict]] = {}
    for comment in sorted(review_comments, key=lambda c: c.get("created_at") or ""):
        root = root_of(comment)
        if root["id"] not in threads:
            threads[root["id"]] = {
                "root_id": root["id"],
                "path": root.get("path"),
                "original_line": root.get("original_line"),
                "line": root.get("line"),
                "original_commit": root.get("original_commit_id"),
                "current_commit": root.get("commit_id"),
                "outdated": root.get("line") is None,
                "author": login_of(root),
                "created_at": root.get("created_at"),
                "body": root.get("body") or "",
                "replies": [],
            }
            replies[root["id"]] = []
        if comment["id"] != root["id"]:
            replies[root["id"]].append(
                {
                    "id": comment["id"],
                    "author": login_of(comment),
                    "created_at": comment.get("created_at"),
                    "body": comment.get("body") or "",
                }
            )
    for root_id, thread in threads.items():
        thread["replies"] = replies[root_id]
    return sorted(threads.values(), key=lambda t: t.get("created_at") or "")


def head_commit_date(commits: list[dict], head_sha: str) -> str | None:
    for commit in commits:
        if commit.get("sha") == head_sha:
            return ((commit.get("commit") or {}).get("committer") or {}).get("date")
    return None


def find_fix_claims(threads: list[dict], head_sha: str, head_date: str | None) -> list[dict]:
    claims = []
    for thread in threads:
        for reply in thread["replies"]:
            if not FIX_CLAIM.search(reply["body"]):
                continue
            if head_date is None:
                status = "unknown-head-date"
            elif (reply["created_at"] or "") > head_date:
                status = "postdates-head"
            else:
                status = "predates-head"
            claims.append(
                {
                    "root_id": thread["root_id"],
                    "path": thread["path"],
                    "line": thread["line"] if thread["line"] is not None else thread["original_line"],
                    "reply_id": reply["id"],
                    "author": reply["author"],
                    "created_at": reply["created_at"],
                    "head": short(head_sha),
                    "status": status,
                    "body": reply["body"],
                }
            )
    return claims


def summarize_reviews(reviews: list[dict], commits: list[dict], head_sha: str) -> list[dict]:
    order = [commit.get("sha") for commit in commits]
    latest_decisive: dict[str, dict] = {}
    latest_any: dict[str, dict] = {}
    for review in reviews:
        state = review.get("state")
        if state == "PENDING":
            continue
        login = login_of(review)
        latest_any[login] = review
        if state in DECISIVE_STATES:
            latest_decisive[login] = review
    summary = []
    for login, fallback in latest_any.items():
        review = latest_decisive.get(login, fallback)
        commit = review.get("commit_id")
        behind = len(order) - 1 - order.index(commit) if commit in order else None
        summary.append(
            {
                "login": login,
                "state": review.get("state"),
                "review_id": review.get("id"),
                "commit": commit,
                "submitted_at": review.get("submitted_at"),
                "at_head": commit == head_sha,
                "commits_behind": behind,
            }
        )
    return summary


def own_approval(summary: list[dict], reviewer: str) -> str:
    for entry in summary:
        if entry["login"] != reviewer:
            continue
        if entry["state"] != "APPROVED":
            return f"none ({entry['state']} at {short(entry['commit'])})"
        if entry["at_head"]:
            return f"current ({short(entry['commit'])})"
        behind = entry["commits_behind"]
        count = "unknown" if behind is None else str(behind)
        return f"stale {count} (approved {short(entry['commit'])}, review {entry['review_id']})"
    return "none"


def group_by_commit(threads: list[dict], commits: list[dict]) -> list[tuple[str, list[dict]]]:
    order = [commit.get("sha") for commit in commits]
    groups: dict[str, list[dict]] = {}
    for thread in threads:
        groups.setdefault(thread["original_commit"] or "", []).append(thread)
    known = [sha for sha in order if sha in groups]
    unknown = sorted(sha for sha in groups if sha not in order)
    return [(sha, groups[sha]) for sha in known + unknown]


def render_markdown(snapshot: dict, threads: list[dict], claims: list[dict], summary: list[dict], reviewer: str) -> str:
    pull = snapshot["pull"]
    head_sha = (pull.get("head") or {}).get("sha") or ""
    head_date = head_commit_date(snapshot["commits"], head_sha)
    lines = [
        f"# PR {snapshot['repo']}#{snapshot['pr']} threads",
        "",
        f"- Head: {head_sha}",
        f"- Head committed: {head_date or 'unknown'}",
        f"- Fetched: {snapshot['fetched_at']}",
        f"- State: {pull.get('state')}, merged={pull.get('merged')}, mergeable_state={pull.get('mergeable_state')}",
        f"- Author: {login_of(pull)}",
        "",
        "## Reviews",
        "",
        "| Reviewer | State | Commit | At head | Commits behind |",
        "|---|---|---|---|---|",
    ]
    for entry in summary:
        behind = "unknown" if entry["commits_behind"] is None else entry["commits_behind"]
        lines.append(
            f"| {entry['login']} | {entry['state']} | {short(entry['commit'])} | "
            f"{'yes' if entry['at_head'] else 'no'} | {behind} |"
        )
    lines += ["", "## Own approval", "", f"{reviewer}: {own_approval(summary, reviewer)}", ""]
    lines += ["## Fix claims to verify", ""]
    if claims:
        lines += ["| Reply | Author | Created | Thread | Location | Status | Body |", "|---|---|---|---|---|---|---|"]
        for claim in claims:
            lines.append(
                f"| {claim['reply_id']} | {claim['author']} | {claim['created_at']} | {claim['root_id']} | "
                f"{claim['path']}:{claim['line']} | {claim['status']} | {one_line(claim['body'])} |"
            )
    else:
        lines.append("none")
    lines += ["", "## Threads by original commit", ""]
    if not threads:
        lines.append("none")
    for sha, group in group_by_commit(threads, snapshot["commits"]):
        lines += [f"### {short(sha) or 'unknown'}", ""]
        for thread in group:
            location = thread["line"] if thread["line"] is not None else thread["original_line"]
            flag = " [outdated]" if thread["outdated"] else ""
            lines.append(
                f"- {thread['root_id']} {thread['author']} {thread['created_at']} "
                f"{thread['path']}:{location}{flag}: {one_line(thread['body'])}"
            )
            for reply in thread["replies"]:
                lines.append(
                    f"  - {reply['id']} {reply['author']} {reply['created_at']}: {one_line(reply['body'])}"
                )
        lines.append("")
    lines += ["## Issue comments", ""]
    if snapshot["issue_comments"]:
        for comment in snapshot["issue_comments"]:
            lines.append(
                f"- {comment.get('id')} {login_of(comment)} {comment.get('created_at')}: {one_line(comment.get('body'))}"
            )
    else:
        lines.append("none")
    return "\n".join(lines).rstrip() + "\n"


def write_outputs(out_dir: Path, snapshot: dict, report: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "threads.json"
    md_path = out_dir / "threads.md"
    json_path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(report, encoding="utf-8")
    return json_path, md_path


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect PR reviews and review threads read-only and flag stale approvals and fix claims."
    )
    parser.add_argument("--repo", required=True, help="OWNER/NAME")
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reviewer", help="login whose approval staleness is reported; defaults to the gh user")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        reviewer = args.reviewer or run_gh(["user", "--jq", ".login"]).strip()
        snapshot = fetch_snapshot(args.repo, args.pr)
    except GhError as exc:
        print(f"gh api failed: {exc}", file=sys.stderr)
        return 2
    head_sha = (snapshot["pull"].get("head") or {}).get("sha") or ""
    threads = build_threads(snapshot["review_comments"])
    claims = find_fix_claims(threads, head_sha, head_commit_date(snapshot["commits"], head_sha))
    summary = summarize_reviews(snapshot["reviews"], snapshot["commits"], head_sha)
    report = render_markdown(snapshot, threads, claims, summary, reviewer)
    payload = dict(snapshot, reviewer=reviewer, threads=threads, fix_claims=claims, review_summary=summary)
    for path in write_outputs(args.out, payload, report):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
