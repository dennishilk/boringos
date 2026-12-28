#!/usr/bin/env python3
"""Build a versioned, backwards-compatible website feed from an exact checkout.

The GitHub CI ZIP and API responses are optional, read-only inputs, not commits.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "website"
REPO = "dennishilk/boringos"
BASE = "https://github.com/" + REPO
NEGATIVE = ("missing-root", "wrong-root-tag", "corrupt-root", "corrupt-init")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def timestamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(t.utcoffset() is not None, "timestamp must include timezone")
    return t


def hex_string(value, length):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{%s}" % length, value) is not None


def ancestor(sha, head):
    return hex_string(sha, 40) and subprocess.run(
        ["git", "-C", str(ROOT), "merge-base", "--is-ancestor", sha, head],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def source_commit():
    require(not git("status", "--porcelain", "--untracked-files=normal"),
            "feed must be generated from a clean checkout")
    require(git("symbolic-ref", "--short", "HEAD") == "main", "checkout must be on main")
    sha, date, subject = git("show", "-s", "--format=%H%n%cI%n%s").splitlines()
    return {"sha": sha, "date": timestamp(date).astimezone(timezone.utc).isoformat()
            .replace("+00:00", "Z"), "subject": subject, "url": BASE + "/commit/" + sha}


def verify_snapshot(snapshot, head):
    require(snapshot["schema_version"] == 1 and snapshot["repository"] == REPO,
            "unsupported build snapshot")
    require(snapshot["kind"] == "verified-build-snapshot" and ancestor(snapshot["commit"], head),
            "build evidence is not an ancestor of source HEAD")
    require(hex_string(snapshot["iso"]["sha256"], 64) and snapshot["iso"]["size_bytes"] > 0,
            "invalid snapshot ISO digest/size")
    require(snapshot["workflow"]["conclusion"] == "success" and
            snapshot["workflow"]["event"] == "push", "snapshot workflow not successful main push")
    require(snapshot["artifact"]["name"] == "BoringOS-Live-" + snapshot["commit"],
            "artifact identity mismatch")
    timestamp(snapshot["built_utc"])
    timestamp(snapshot["artifact"]["expires_at"])
    return snapshot


def load_ci_zip(path, run, artifact, head):
    """Authenticate association via returned GitHub API metadata and ZIP digest."""
    require(run["repository"]["full_name"] == REPO and run["name"] == "BoringOS Live ISO" and run["event"] == "push"
            and run["head_branch"] == "main" and run["status"] == "completed"
            and run["conclusion"] == "success", "not a successful main Live ISO workflow")
    sha = run["head_sha"]
    require(ancestor(sha, head), "CI build is not source HEAD or its ancestor")
    require(artifact["name"] == "BoringOS-Live-" + sha and
            artifact["workflow_run"]["id"] == run["id"] and
            artifact["workflow_run"]["repository_id"] == run["repository"]["id"] and
            artifact["workflow_run"]["head_sha"] == sha and
            artifact["workflow_run"]["head_branch"] == "main", "artifact/run identity mismatch")
    require(not artifact["expired"], "artifact already expired")
    require(Path(path).stat().st_size == artifact["size_in_bytes"] <= 32 * 1024 * 1024,
            "artifact archive size mismatch")
    raw_hash = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    require(artifact.get("digest") == "sha256:" + raw_hash, "artifact archive checksum mismatch")
    with zipfile.ZipFile(path) as z:
        def read(name, max_size):
            require(z.namelist().count(name) == 1 and z.getinfo(name).file_size <= max_size,
                    "invalid ZIP member " + name)
            return z.read(name)
        data = json.loads(read("build-info.json", 65536))
        require(data["schema_version"] == 1 and data["kind"] == "live-ci-evidence"
                and data["repository"] == REPO and data["commit"] == sha
                and data["source_tree"] == "clean"
                and data["workflow"]["run_id"] == run["id"]
                and data["workflow"]["event"] == "push", "CI metadata mismatch")
        iso = read("BoringOS-Live.iso", 32 * 1024 * 1024)
        sha256 = hashlib.sha256(iso).hexdigest()
        require(data["iso"] == {"name": "BoringOS-Live.iso", "size_bytes": len(iso),
                                "sha256": sha256}, "ISO digest/size mismatch")
        require(read("SHA256SUMS", 4096).decode().split() == [sha256, "BoringOS-Live.iso"],
                "SHA256SUMS mismatch")
        require(data["tests"]["physical"] == data["tests"]["ventoy"] == "not-tested"
                and data["tests"]["negative_boots"] == list(NEGATIVE)
                and data["tests"]["uefi_usb_boots"] == 2
                and data["tests"]["storage_unchanged"] is True
                and data["tests"]["host_contracts"] == data["tests"]["root_bundle"] == "pass",
                "CI evidence incomplete")
        for label in NEGATIVE:
            read(label + "-serial.log", 1024 * 1024)
    data["kind"] = "verified-build-snapshot"
    data["workflow"]["conclusion"] = "success"
    data["artifact"] = {"id": artifact["id"], "name": artifact["name"],
                        "url": f"{BASE}/actions/runs/{run['id']}/artifacts/{artifact['id']}",
                        "expires_at": artifact["expires_at"], "login_required": True,
                        "archive_sha256": raw_hash}
    data["verified_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return verify_snapshot(data, head)


def build_feed(commit, status, roadmap, snapshot, screenshots, now, ci=None):
    head = commit["sha"]
    require(all(v["schema_version"] == 1 for v in (status, roadmap, screenshots)), "unknown schema")
    require(status["repository"] == REPO and ancestor(status["reviewed_source_commit"], head)
            and ancestor(roadmap["reviewed_source_commit"], head), "project evidence not on source history")
    require(ancestor(status["physical_reference"]["commit"], head), "invalid physical reference")
    # Prefer newest verified build by build time, never silently relabel old evidence.
    latest = verify_snapshot(snapshot, head)
    if ci is not None and timestamp(ci["built_utc"]) >= timestamp(latest["built_utc"]):
        latest = verify_snapshot(ci, head)
    available = timestamp(latest["artifact"]["expires_at"]) > now
    return {"schema_version": 1, "repository": REPO, "branch": "main", "commit": commit,
            "project": status, "roadmap": roadmap, "screenshots": screenshots,
            "latest_verified_live_build": latest,
            "latest_live_build_matches_head": latest["commit"] == head,
            "last_reviewed_evidence_matches_head": status["evidence"]["commit"] == head,
            # Expiry is local calculation, not assurance that GitHub has retained it.
            "artifact_within_retention_window": available,
            "artifact_availability_basis": "expiry timestamp; may be deleted earlier",
            "changelog": {"de": "website/changelog-de.md", "en": "website/changelog-en.md"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ci-zip", type=Path)
    parser.add_argument("--run-json", type=Path)
    parser.add_argument("--artifact-json", type=Path)
    args = parser.parse_args()
    require(all((args.ci_zip, args.run_json, args.artifact_json)) or
            not any((args.ci_zip, args.run_json, args.artifact_json)),
            "provide CI ZIP, run JSON and artifact JSON together")
    commit = source_commit()
    ci = (load_ci_zip(args.ci_zip, read_json(args.run_json), read_json(args.artifact_json),
                      commit["sha"]) if args.ci_zip else None)
    feed = build_feed(commit, read_json(WEB / "status.json"), read_json(WEB / "roadmap.json"),
                      read_json(WEB / "build-info.json"), read_json(WEB / "screenshots/index.json"),
                      datetime.now(timezone.utc), ci)
    print(json.dumps(feed, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
