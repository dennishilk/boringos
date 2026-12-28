#!/usr/bin/env python3
"""Emit exact-build JSON alongside the successful Live ISO artifact, not into Git."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from export import BASE, REPO, NEGATIVE, git, require, timestamp, hex_string


def emit(folder, run_id, event, head):
    require((event == "local-test" and run_id == 0) or
            (event in ("push", "pull_request", "workflow_dispatch") and run_id > 0),
            "invalid build event/run ID")
    require(not git("status", "--porcelain", "--untracked-files=normal"), "dirty CI checkout")
    info = (folder / "BUILD-INFO.txt").read_text().splitlines()
    values = dict(line.split("=", 1) for line in info if "=" in line)
    require(hex_string(head, 40) and head == values["commit"] == git("rev-parse", "HEAD")
            and values["source_tree"] == "clean", "source identity mismatch")
    require(values["root_bundle_validation"] == values["boot_validation"] == "PASS"
            and values["physical_validation"] == "NOT_TESTED", "build evidence incomplete")
    for marker in ("UEFI direct USB boot of actual ISO: PASS",
                   "Native BoringWM and Terminal/Edit/Files launch: PASS",
                   "Write then independent fresh boot discards RAM-root file: PASS",
                   "Writable USB/SATA/VirtIO images and source ISO SHA256 unchanged: PASS",
                   "Physical hardware and Ventoy: NOT TESTED"):
        require(marker in info, "missing proof: " + marker)
    for case in NEGATIVE:
        require(f"{case}: explicit kernel rejection, no disk fallback, writable media unchanged: PASS" in info,
                "missing negative proof: " + case)
        require("M37 desktop FAILED:" in (folder / (case + "-serial.log")).read_text(),
                "missing kernel rejection log")
    iso = folder / "BoringOS-Live.iso"
    checksum = hashlib.sha256(iso.read_bytes()).hexdigest()
    require((folder / "SHA256SUMS").read_text().split() == [checksum, iso.name], "ISO checksum mismatch")
    timestamp(values["built_utc"])
    kernel = values["version"].removeprefix("BoringKernel ")
    require(values["version"] == "BoringKernel " + kernel and bool(kernel), "invalid kernel version")
    return {"schema_version": 1, "kind": "local-test-evidence" if event == "local-test" else "live-ci-evidence",
            "repository": REPO,
            "commit": head, "kernel_version": kernel, "built_utc": values["built_utc"],
            "source_tree": "clean", "iso": {"name": iso.name, "size_bytes": iso.stat().st_size,
                                           "sha256": checksum},
            "tests": {"host_contracts": "pass", "root_bundle": "pass", "uefi_usb_boots": 2,
                      "negative_boots": list(NEGATIVE), "storage_unchanged": True,
                      "physical": "not-tested", "ventoy": "not-tested"},
            "workflow": {"run_id": run_id, "event": event, "name": "BoringOS Live ISO",
                         "url": None if event == "local-test" else f"{BASE}/actions/runs/{run_id}",
                         "conclusion": None}}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--run-id", type=int, default=os.environ.get("GITHUB_RUN_ID"), required="GITHUB_RUN_ID" not in os.environ)
    p.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME"), required="GITHUB_EVENT_NAME" not in os.environ)
    args = p.parse_args()
    data = emit(args.folder, args.run_id, args.event, git("rev-parse", "HEAD"))
    (args.folder / "build-info.json").write_text(json.dumps(data, indent=2) + "\n")
