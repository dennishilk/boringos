#!/usr/bin/env python3
"""Offline schema, provenance, fail-closed and backward compatibility tests."""
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "website"))
import export as e
spec = importlib.util.spec_from_file_location("ci_build_info", ROOT / "website/ci-build-info.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


class WebsiteTests(unittest.TestCase):
    def setUp(self):
        self.status = e.read_json(e.WEB / "status.json")
        self.roadmap = e.read_json(e.WEB / "roadmap.json")
        self.snapshot = e.read_json(e.WEB / "build-info.json")
        self.screens = e.read_json(e.WEB / "screenshots/index.json")
        self.head = e.git("rev-parse", "HEAD")
        self.now = e.timestamp(self.snapshot["artifact"]["expires_at"]) - timedelta(seconds=1)
        self.commit = {"sha": self.head, "date": "2026-12-28T05:00:00Z",
                       "subject": "test fixture", "url": e.BASE + "/commit/" + self.head}

    def feed(self, **kw):
        return e.build_feed(self.commit, self.status, self.roadmap, self.snapshot,
                            self.screens, kw.get("now", self.now), kw.get("ci"))

    def test_existing_feed_fields_and_physical_provenance(self):
        f = self.feed()
        self.assertEqual({k: f[k] for k in ("schema_version", "repository", "branch", "commit")},
                         {"schema_version": 1, "repository": e.REPO, "branch": "main", "commit": self.commit})
        self.assertEqual(f["latest_live_build_matches_head"], self.snapshot["commit"] == self.head)
        self.assertEqual(f["last_reviewed_evidence_matches_head"], self.status["evidence"]["commit"] == self.head)
        self.assertNotEqual(f["project"]["physical_reference"]["commit"], f["latest_verified_live_build"]["commit"])
        self.assertIsNone(self.status["versions"]["boringos"])
        counts = self.status["evidence"]["automated"]["github_push_workflows"]
        self.assertGreater(counts["total"], 0)
        self.assertEqual(counts["total"], counts["success"])
        self.assertEqual(self.snapshot["tests"]["physical"], "not-tested")

    def test_future_expiry_and_missing_new_build(self):
        self.assertTrue(self.feed()["artifact_within_retention_window"])
        later = e.timestamp(self.snapshot["artifact"]["expires_at"]) + timedelta(seconds=1)
        self.assertFalse(self.feed(now=later)["artifact_within_retention_window"])
        self.assertEqual(self.feed(now=later)["latest_verified_live_build"]["commit"], self.snapshot["commit"])

    def test_reject_foreign_snapshot(self):
        self.snapshot["commit"] = "0"*40
        with self.assertRaises(ValueError):
            self.feed()

    def test_screenshot_bytes_and_provenance(self):
        for s in self.screens["items"]:
            p = e.WEB / s["file"]
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), s["sha256"])
            self.assertTrue(e.ancestor(s["commit"], self.head))
            self.assertFalse(s["physical"])
            self.assertEqual((s["width"], s["height"]), (800, 600))
            self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def fixture_zip(self, folder):
        # Synthetic bytes only for unit-test validation; actual CI builds real ISO.
        iso = b"unit-test fixture, not a bootable ISO"
        sha256 = hashlib.sha256(iso).hexdigest()
        data = {"schema_version": 1, "kind": "live-ci-evidence", "repository": e.REPO,
                "source_tree": "clean", "commit": self.head, "kernel_version": "0.0.62-dev",
                "built_utc": (e.timestamp(self.snapshot["built_utc"]) + timedelta(seconds=1)).isoformat(),
                "iso": {"name": "BoringOS-Live.iso", "size_bytes": len(iso), "sha256": sha256},
                "tests": self.snapshot["tests"],
                "workflow": {"run_id": 123, "event": "push", "name": "BoringOS Live ISO",
                             "url": e.BASE + "/actions/runs/123", "conclusion": None}}
        path = Path(folder) / "fixture.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("build-info.json", json.dumps(data))
            z.writestr("BoringOS-Live.iso", iso)
            z.writestr("SHA256SUMS", sha256 + "  BoringOS-Live.iso\n")
            for case in e.NEGATIVE:
                z.writestr(case + "-serial.log", "fixture")
        run = {"name": "BoringOS Live ISO", "event": "push", "head_branch": "main",
               "head_sha": self.head, "status": "completed", "conclusion": "success", "id": 123,
               "repository": {"id": 999, "full_name": e.REPO}}
        artifact = {"name": "BoringOS-Live-" + self.head, "id": 456, "expired": False,
                    "size_in_bytes": path.stat().st_size,
                    "digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
                    "expires_at": "2027-01-25T06:00:00Z",
                    "workflow_run": {"id": 123, "repository_id": 999, "head_sha": self.head, "head_branch": "main"}}
        return path, run, artifact

    def test_new_build_keeps_provenance_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            p, run, art = self.fixture_zip(folder)
            actual = e.load_ci_zip(p, run, art, self.head)
            feed = self.feed(ci=actual)
            self.assertTrue(feed["latest_live_build_matches_head"])
            self.assertEqual(feed["latest_verified_live_build"]["artifact"]["id"], 456)
            self.assertEqual(feed["project"]["evidence"]["commit"], self.status["evidence"]["commit"])
            older = {**actual, "built_utc": (e.timestamp(self.snapshot["built_utc"])
                                             - timedelta(seconds=1)).isoformat()}
            self.assertEqual(self.feed(ci=older)["latest_verified_live_build"], self.snapshot)

    def test_reject_mismatch_pending_expired_or_corrupt_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            p, run, art = self.fixture_zip(folder)
            for value in ("failure", None):
                with self.assertRaises(ValueError):
                    e.load_ci_zip(p, {**run, "conclusion": value}, art, self.head)
            for bad in ({"expired": True}, {"name": "wrong"}, {"digest": "sha256:"+"0"*64},
                        {"workflow_run": {**art["workflow_run"], "head_sha": "0"*40}}):
                with self.assertRaises(ValueError):
                    e.load_ci_zip(p, run, {**art, **bad}, self.head)

    def test_emitter_requires_actual_proof(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            iso = b"fixture"
            (folder/"BoringOS-Live.iso").write_bytes(iso)
            digest = hashlib.sha256(iso).hexdigest()
            (folder/"SHA256SUMS").write_text(digest + "  BoringOS-Live.iso\n")
            info = [f"commit={self.head}", "source_tree=clean", "version=BoringKernel 0.0.62-dev",
                    "built_utc=2026-12-28T05:00:00Z", "root_bundle_validation=PASS",
                    "boot_validation=PASS", "physical_validation=NOT_TESTED",
                    "UEFI direct USB boot of actual ISO: PASS",
                    "Native BoringWM and Terminal/Edit/Files launch: PASS",
                    "Write then independent fresh boot discards RAM-root file: PASS",
                    "Writable USB/SATA/VirtIO images and source ISO SHA256 unchanged: PASS",
                    "Physical hardware and Ventoy: NOT TESTED"]
            for case in e.NEGATIVE:
                info.append(f"{case}: explicit kernel rejection, no disk fallback, writable media unchanged: PASS")
                (folder/(case+"-serial.log")).write_text("M37 desktop FAILED: fixture")
            (folder/"BUILD-INFO.txt").write_text("\n".join(info))
            with patch.object(ci, "git", side_effect=lambda *a: "" if a[0] == "status" else self.head):
                data = ci.emit(folder, 123, "push", self.head)
                self.assertEqual(data["iso"]["sha256"], digest)
                self.assertIsNone(data["workflow"]["conclusion"])
                (folder/"BUILD-INFO.txt").write_text("\n".join(info[:-1]))
                with self.assertRaises(ValueError):
                    ci.emit(folder, 123, "push", self.head)


if __name__ == "__main__":
    unittest.main(verbosity=2)
