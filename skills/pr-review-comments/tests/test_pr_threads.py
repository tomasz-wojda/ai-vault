import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import pr_threads

REPO = "acme/widgets"
OLD = "a" * 40
MID = "b" * 40
HEAD = "c" * 40


def commit(sha, date):
    return {"sha": sha, "commit": {"committer": {"date": date}}}


COMMITS = [
    commit(OLD, "2026-12-18T15:00:00Z"),
    commit(MID, "2026-12-22T08:00:00Z"),
    commit(HEAD, "2026-12-22T09:16:59Z"),
]


def comment(cid, user, original_commit, line, created, body, reply_to=None, path="wf.yaml", original_line=None):
    return {
        "id": cid,
        "user": {"login": user},
        "path": path,
        "line": line,
        "original_line": original_line if original_line is not None else (line or 18),
        "original_commit_id": original_commit,
        "commit_id": HEAD,
        "created_at": created,
        "body": body,
        "in_reply_to_id": reply_to,
    }


COMMENTS = [
    comment(1, "reviewer-a", OLD, 18, "2026-12-22T08:40:00Z", "Default runner is team specific."),
    comment(2, "reviewer-a", MID, 18, "2026-12-22T08:52:00Z", "Move runner defaults to variables."),
    comment(3, "author", OLD, 18, "2026-12-22T09:30:40Z", "Removed the team default.", reply_to=1),
    comment(4, "author", MID, 18, "2026-12-22T08:55:00Z", "Updated in the next push.", reply_to=2),
    comment(5, "bot", OLD, None, "2026-12-18T14:00:00Z", "Potential code injection.", original_line=225),
]


def review(rid, user, state, sha, at):
    return {"id": rid, "user": {"login": user}, "state": state, "commit_id": sha, "submitted_at": at, "body": ""}


REVIEWS = [
    review(10, "me", "CHANGES_REQUESTED", OLD, "2026-12-18T14:50:00Z"),
    review(11, "me", "APPROVED", OLD, "2026-12-18T18:44:00Z"),
    review(12, "peer", "APPROVED", OLD, "2026-12-18T16:10:00Z"),
    review(13, "peer", "COMMENTED", MID, "2026-12-22T09:00:00Z"),
    review(14, "reviewer-a", "COMMENTED", MID, "2026-12-22T09:04:00Z"),
    review(15, "fresh", "APPROVED", HEAD, "2026-12-22T09:40:00Z"),
]

PULL = {"head": {"sha": HEAD}, "state": "open", "merged": False, "mergeable_state": "blocked", "user": {"login": "author"}}


def fake_get_json(path):
    if path == f"repos/{REPO}/pulls/7":
        return PULL
    raise AssertionError(path)


def fake_get_paginated(path):
    table = {
        f"repos/{REPO}/pulls/7/commits": COMMITS,
        f"repos/{REPO}/pulls/7/reviews": REVIEWS,
        f"repos/{REPO}/pulls/7/comments": COMMENTS,
        f"repos/{REPO}/issues/7/comments": [],
    }
    return table[path]


class BuildThreadsTest(unittest.TestCase):
    def setUp(self):
        self.threads = {t["root_id"]: t for t in pr_threads.build_threads(COMMENTS)}

    def test_replies_grouped_under_root(self):
        self.assertEqual(set(self.threads), {1, 2, 5})
        self.assertEqual([r["id"] for r in self.threads[1]["replies"]], [3])
        self.assertEqual([r["id"] for r in self.threads[2]["replies"]], [4])

    def test_roots_keep_their_own_original_commit(self):
        groups = dict(pr_threads.group_by_commit(list(self.threads.values()), COMMITS))
        self.assertEqual(sorted(t["root_id"] for t in groups[OLD]), [1, 5])
        self.assertEqual([t["root_id"] for t in groups[MID]], [2])
        report = pr_threads.render_markdown(
            {"repo": REPO, "pr": 7, "fetched_at": "now", "pull": PULL, "commits": COMMITS, "issue_comments": []},
            list(self.threads.values()),
            [],
            [],
            "me",
        )
        self.assertLess(report.index(f"### {OLD[:8]}"), report.index("- 1 reviewer-a"))
        self.assertLess(report.index(f"### {MID[:8]}"), report.index("- 2 reviewer-a"))
        self.assertLess(report.index("- 1 reviewer-a"), report.index(f"### {MID[:8]}"))

    def test_outdated_when_line_is_null(self):
        self.assertTrue(self.threads[5]["outdated"])
        self.assertFalse(self.threads[1]["outdated"])


class FixClaimTest(unittest.TestCase):
    def setUp(self):
        threads = pr_threads.build_threads(COMMENTS)
        head_date = pr_threads.head_commit_date(COMMITS, HEAD)
        self.claims = {c["reply_id"]: c for c in pr_threads.find_fix_claims(threads, HEAD, head_date)}

    def test_claim_after_head_commit_postdates_head(self):
        self.assertEqual(self.claims[3]["status"], "postdates-head")
        self.assertEqual(self.claims[3]["root_id"], 1)

    def test_claim_before_head_commit_predates_head(self):
        self.assertEqual(self.claims[4]["status"], "predates-head")

    def test_unknown_head_date(self):
        threads = pr_threads.build_threads(COMMENTS)
        claims = pr_threads.find_fix_claims(threads, HEAD, None)
        self.assertTrue(all(c["status"] == "unknown-head-date" for c in claims))


class ReviewSummaryTest(unittest.TestCase):
    def setUp(self):
        self.summary = {s["login"]: s for s in pr_threads.summarize_reviews(REVIEWS, COMMITS, HEAD)}

    def test_stale_approval_counts_commits_behind(self):
        self.assertEqual(self.summary["me"]["state"], "APPROVED")
        self.assertFalse(self.summary["me"]["at_head"])
        self.assertEqual(self.summary["me"]["commits_behind"], 2)
        self.assertEqual(pr_threads.own_approval(list(self.summary.values()), "me"), f"stale 2 (approved {OLD[:8]}, review 11)")

    def test_commented_after_approved_does_not_override(self):
        self.assertEqual(self.summary["peer"]["state"], "APPROVED")
        self.assertEqual(self.summary["peer"]["commit"], OLD)

    def test_commented_only_reviewer_falls_back(self):
        self.assertEqual(self.summary["reviewer-a"]["state"], "COMMENTED")

    def test_approval_at_head_is_current(self):
        self.assertEqual(pr_threads.own_approval(list(self.summary.values()), "fresh"), f"current ({HEAD[:8]})")
        self.assertEqual(pr_threads.own_approval(list(self.summary.values()), "nobody"), "none")


class PaginationTest(unittest.TestCase):
    def test_slurped_pages_are_flattened(self):
        pages = json.dumps([[{"id": 1}, {"id": 2}], [{"id": 3}]])
        with mock.patch.object(pr_threads, "run_gh", return_value=pages) as run:
            items = pr_threads.get_paginated("repos/acme/widgets/pulls/7/comments")
        self.assertEqual([i["id"] for i in items], [1, 2, 3])
        run.assert_called_once_with(["--paginate", "--slurp", "repos/acme/widgets/pulls/7/comments?per_page=100"])


class MainTest(unittest.TestCase):
    def test_returns_2_on_gh_error(self):
        stderr = io.StringIO()
        with mock.patch.object(pr_threads, "run_gh", side_effect=pr_threads.GhError("HTTP 404")):
            with contextlib.redirect_stderr(stderr):
                code = pr_threads.main(["--repo", REPO, "--pr", "7", "--out", "unused"])
        self.assertEqual(code, 2)
        self.assertIn("HTTP 404", stderr.getvalue())

    def test_writes_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "threads"
            stdout = io.StringIO()
            with mock.patch.object(pr_threads, "get_json", side_effect=fake_get_json), mock.patch.object(
                pr_threads, "get_paginated", side_effect=fake_get_paginated
            ), contextlib.redirect_stdout(stdout):
                code = pr_threads.main(["--repo", REPO, "--pr", "7", "--out", str(out), "--reviewer", "me"])
            self.assertEqual(code, 0)
            data = json.loads((out / "threads.json").read_text(encoding="utf-8"))
            report = (out / "threads.md").read_text(encoding="utf-8")
        self.assertEqual(data["reviewer"], "me")
        self.assertEqual(len(data["threads"]), 3)
        self.assertIn("me: stale 2", report)
        self.assertIn("| 3 | author |", report)
        self.assertIn("postdates-head", report)
        self.assertIn("[outdated]", report)


if __name__ == "__main__":
    unittest.main()
