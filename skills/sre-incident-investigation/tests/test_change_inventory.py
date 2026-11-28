import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import change_inventory

REPLICASETS = [
    {
        "metadata": {
            "name": "api-1",
            "creationTimestamp": "2026-11-01T10:00:00Z",
            "annotations": {"deployment.kubernetes.io/revision": "4"},
            "ownerReferences": [{"kind": "Deployment", "name": "api"}],
        },
        "spec": {"template": {"spec": {"containers": [{"image": "api:1.0"}]}}},
    },
    {
        "metadata": {
            "name": "api-0",
            "creationTimestamp": "2026-10-01T10:00:00Z",
            "annotations": {"deployment.kubernetes.io/revision": "3"},
            "ownerReferences": [{"kind": "Deployment", "name": "api"}],
        },
        "spec": {"template": {"spec": {"containers": [{"image": "api:0.9"}]}}},
    },
    {
        "metadata": {
            "name": "api-2",
            "creationTimestamp": "2026-11-20T13:05:00Z",
            "annotations": {"deployment.kubernetes.io/revision": "5"},
            "ownerReferences": [{"kind": "Deployment", "name": "api"}],
        },
        "spec": {"template": {"spec": {"containers": [{"image": "api:1.1"}, {"image": "proxy:2"}]}}},
    },
]
REVISIONS = [
    {
        "metadata": {
            "name": "db-7c9",
            "creationTimestamp": "2026-11-20T12:30:00Z",
            "ownerReferences": [{"kind": "StatefulSet", "name": "db"}],
        },
        "revision": 2,
        "data": {"spec": {"template": {"spec": {"containers": [{"image": "db:15"}]}}}},
    }
]
EVENTS = [
    {
        "type": "Warning",
        "reason": "BackOff",
        "lastTimestamp": "2026-11-20T13:20:00Z",
        "involvedObject": {"kind": "Pod", "name": "api-2-abc"},
        "message": "Back-off   restarting\nfailed container",
        "count": 7,
    },
    {
        "type": "Normal",
        "reason": "ScalingReplicaSet",
        "eventTime": "2026-11-20T13:05:01.123456Z",
        "involvedObject": {"kind": "Deployment", "name": "api"},
        "message": "Scaled up replica set api-2 to 1",
    },
    {
        "type": "Normal",
        "reason": "Pulled",
        "lastTimestamp": "2026-11-20T13:06:00Z",
        "involvedObject": {"kind": "Pod", "name": "api-2-abc"},
        "message": "Pulled image",
    },
]
MANAGED = [
    {
        "kind": "ConfigMap",
        "metadata": {
            "name": "api-config",
            "managedFields": [
                {"manager": "argocd-controller", "operation": "Apply", "time": "2026-11-20T13:00:00Z"},
                {"manager": "kubectl", "operation": "Update", "time": "2026-09-01T00:00:00Z"},
            ],
        },
        "data": {"DATABASE_PASSWORD": "do-not-print"},
    },
    {
        "kind": "Deployment",
        "metadata": {
            "name": "api",
            "managedFields": [
                {"manager": "kube-controller-manager", "operation": "Update", "subresource": "status", "time": "2026-11-20T13:07:00Z"}
            ],
        },
    },
]
SINCE = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
UNTIL = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
ARGS = [
    "--context", "ctx", "--namespace", "ns",
    "--since", "2026-11-20T12:00Z", "--until", "2026-11-20T14:00Z",
]


def fake_kubectl(command):
    resource = command[6]
    return {
        "replicasets": {"items": REPLICASETS},
        "controllerrevisions": {"items": REVISIONS},
        "events": {"items": EVENTS},
        "configmaps,deployments,statefulsets,daemonsets": {"items": MANAGED},
    }[resource]


class ChangeInventoryTests(unittest.TestCase):
    def test_revision_rows_for_replicasets_and_controllerrevisions(self):
        rows = change_inventory.revision_rows(REPLICASETS[2:], "ReplicaSet")
        rows += change_inventory.revision_rows(REVISIONS, "ControllerRevision")
        self.assertEqual(
            [(row["object"], row["change"], row["detail"]) for row in rows],
            [
                ("deployment/api", "revision 5", "api:1.1, proxy:2"),
                ("statefulset/db", "revision 2", "db:15"),
            ],
        )

    def test_event_rows_keep_warnings_and_change_reasons(self):
        rows = change_inventory.event_rows(EVENTS)
        self.assertEqual(
            [(row["change"], row["detail"]) for row in rows],
            [
                ("Warning BackOff", "Back-off restarting failed container (x7)"),
                ("Normal ScalingReplicaSet", "Scaled up replica set api-2 to 1"),
            ],
        )

    def test_managed_rows_use_metadata_only(self):
        rows = change_inventory.managed_rows(MANAGED)
        self.assertEqual(
            [(row["object"], row["change"], row["detail"]) for row in rows],
            [
                ("configmap/api-config", "Apply by argocd-controller", "-"),
                ("configmap/api-config", "Update by kubectl", "-"),
                ("deployment/api", "Update by kube-controller-manager", "status"),
            ],
        )

    def test_select_window_adds_latest_revision_before_window(self):
        revisions = change_inventory.revision_rows(REPLICASETS, "ReplicaSet")
        others = change_inventory.managed_rows(MANAGED)
        rows = change_inventory.select_window(revisions, others, SINCE, UNTIL)
        self.assertEqual(
            [(row["object"], row["change"]) for row in rows],
            [
                ("deployment/api", "revision 4 (before window)"),
                ("configmap/api-config", "Apply by argocd-controller"),
                ("deployment/api", "revision 5"),
                ("deployment/api", "Update by kube-controller-manager"),
            ],
        )

    def test_main_writes_commands_and_rows_without_configmap_data(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "evidence"
            stdout = io.StringIO()
            with mock.patch.object(change_inventory, "run_kubectl", side_effect=fake_kubectl), contextlib.redirect_stdout(stdout):
                code = change_inventory.main([*ARGS, "--out", str(out)])
            self.assertEqual(code, 0)
            path = out / "change-inventory-20261120T1200Z-20261120T1400Z.txt"
            written = path.read_text(encoding="utf-8")
            self.assertTrue(written.startswith("CHANGE INVENTORY 2026-11-20T12:00Z..2026-11-20T14:00Z\n"))
            self.assertIn("$ kubectl --context ctx -n ns get replicasets -o json\n", written)
            self.assertIn(
                "$ kubectl --context ctx -n ns get configmaps,deployments,statefulsets,daemonsets --show-managed-fields -o json\n",
                written,
            )
            self.assertIn("2026-11-20T12:30:00Z | ControllerRevision | statefulset/db | revision 2 | db:15\n", written)
            self.assertIn("2026-11-20T13:20:00Z | Event | pod/api-2-abc | Warning BackOff |", written)
            self.assertNotIn("do-not-print", written)
            self.assertNotIn("DATABASE_PASSWORD", written)
            self.assertNotIn("Pulled", written)
            self.assertEqual(stdout.getvalue(), f"{path}\nrows: 7\n")

    def test_run_kubectl_uses_bounded_read_only_call(self):
        completed = mock.Mock(stdout='{"items": []}')
        with mock.patch.object(change_inventory.subprocess, "run", return_value=completed) as run:
            self.assertEqual(change_inventory.run_kubectl(["kubectl", "get", "events"]), {"items": []})
        run.assert_called_once_with(
            ["kubectl", "get", "events"], capture_output=True, text=True, check=True, timeout=120
        )

    def test_kubectl_failure_exits_2(self):
        error = subprocess.CalledProcessError(1, ["kubectl"], stderr="Forbidden\n")
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(
            change_inventory, "run_kubectl", side_effect=error
        ), contextlib.redirect_stderr(stderr):
            code = change_inventory.main([*ARGS, "--out", temp])
        self.assertEqual(code, 2)
        self.assertIn("kubectl failed:", stderr.getvalue())
        self.assertIn("Forbidden", stderr.getvalue())

    def test_reversed_window_exits_2(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = change_inventory.main(
                ["--context", "c", "--namespace", "n", "--since", "2026-11-20T14:00Z",
                 "--until", "2026-11-20T12:00Z", "--out", "unused"]
            )
        self.assertEqual(code, 2)
        self.assertIn("--since must not be later than --until", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
