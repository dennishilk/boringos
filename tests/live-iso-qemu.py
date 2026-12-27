#!/usr/bin/env python3
"""Boot the actual live ISO as writable USB media in UEFI; no external root."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import select
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/live-acceptance"
ISO = ROOT / "build/BoringOS-Live.iso"
SEED = ROOT / "build/live/live-root.bfs"
OVMF_CODE = Path(os.environ.get("OVMF_CODE", "/usr/share/OVMF/OVMF_CODE_4M.fd"))
OVMF_VARS = Path(os.environ.get("OVMF_VARS", "/usr/share/OVMF/OVMF_VARS_4M.fd"))
WM = runpy.run_path(str(ROOT / "tests/validate-wm-screenshot.py"))
TERM = runpy.run_path(str(ROOT / "tests/validate-m36-terminal-screenshot.py"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_boot(label, usb, sata, virtio, write_session, rejection=None,
             fallback_usb=None):
    case = OUT / label
    case.mkdir()
    variables = case / "vars.fd"
    shutil.copyfile(OVMF_VARS, variables)
    serial = case / "serial.log"
    serial.touch()
    command = [
        os.environ.get("QEMU", "qemu-system-x86_64"),
        "-M", "q35,i8042=off", "-cpu", os.environ.get("QEMU_CPU", "qemu64,apic=off"),
        "-m", "512M", "-nic", "none",
        "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF_CODE}",
        "-drive", f"if=pflash,format=raw,unit=1,file={variables}",
        "-drive", f"if=none,id=liveusb,format=raw,file={usb}",
        "-device", "qemu-xhci,id=xhci,p3=0",
        "-device", "usb-storage,bus=xhci.0,port=1,drive=liveusb,removable=on,bootindex=1",
        "-device", "usb-kbd,bus=xhci.0,port=2",
        "-device", "usb-tablet,bus=xhci.0,port=3",
        "-drive", f"if=none,id=sata,format=raw,file={sata}",
        "-device", "ide-hd,drive=sata,bus=ide.0",
        "-drive", f"if=none,id=virtio,format=raw,file={virtio}",
        "-device", "virtio-blk-pci,drive=virtio",
        "-boot", "menu=off,strict=on", "-vga", "std", "-display", "none",
        "-serial", f"file:{serial}", "-monitor", "none", "-qmp", "stdio",
        "-no-reboot", "-no-shutdown",
    ]
    if fallback_usb is not None:
        command += [
            "-drive", f"if=none,id=fallback,format=raw,file={fallback_usb}",
            "-device", "usb-storage,bus=xhci.0,port=4,drive=fallback,removable=on",
        ]
    (case / "qemu-command.json").write_text(json.dumps(command, indent=2))
    with (case / "qemu.log").open("wb") as error:
        vm = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=error, bufsize=0)

        def log():
            return serial.read_text(errors="replace")

        def wait(predicate, description, timeout=90):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                text = log()
                if rejection is None and any(marker in text for marker in (
                    "M37 desktop FAILED", "boring-init: FAILED", "Fatal exception",
                    "display: FAILED", "wm: FAILED", "live-root: BoringFS mount failed",
                    "live-root: invalid or missing boot modules",
                )):
                    raise RuntimeError(f"guest failed at {description}\n{text[-6000:]}")
                if vm.poll() is not None:
                    raise RuntimeError(f"QEMU exited at {description}")
                if result := predicate(text):
                    return result
                time.sleep(0.03)
            raise RuntimeError(f"missing {description}\n{log()[-6000:]}")

        def witness(marker, count=1):
            wait(lambda text: text.count(marker) >= count, marker)

        def message(timeout=15):
            deadline = time.monotonic() + timeout
            raw = bytearray()
            while time.monotonic() < deadline:
                if select.select([vm.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                    byte = os.read(vm.stdout.fileno(), 1)
                    if not byte:
                        raise RuntimeError("QMP closed")
                    if byte == b"\n":
                        return json.loads(raw)
                    raw.extend(byte)
            raise RuntimeError("QMP timeout")

        def qmp(name, args=None):
            data = {"execute": name}
            if args is not None:
                data["arguments"] = args
            vm.stdin.write(json.dumps(data).encode() + b"\n")
            vm.stdin.flush()
            while True:
                result = message()
                if "return" in result:
                    return result["return"]
                if "error" in result:
                    raise RuntimeError(f"QMP {name}: {result}")

        def key(code, super_key=False):
            keys = ([{"type": "qcode", "data": "meta_l"}] if super_key else [])
            keys.append({"type": "qcode", "data": code})
            qmp("send-key", {"keys": keys, "hold-time": 100})
            time.sleep(0.18)

        try:
            if "QMP" not in message():
                raise RuntimeError("No QMP greeting")
            qmp("qmp_capabilities")
            if rejection is not None:
                marker, halt, ram_may_mount = rejection
                witness(marker)
                witness(halt)
                # A firmware error, generic crash or timeout is not a pass.
                # Require the kernel's explicit rejection and halt, no fallback
                # or userspace entry, even with valid writable disks present.
                time.sleep(2)
                text = log()
                forbidden = (
                    "Fatal exception", "boring-init: desktop session state RUNNING",
                    "m37-desktop: PID 1 scheduler task ready", "m37-desktop: enter CPL3",
                    "m61-root: writable BoringFS mounted from usb0", "m57-desktop:",
                    "VirtIO block:", "AHCI:",
                )
                if not ram_may_mount:
                    forbidden += ("live-root: writable RAM-only BoringFS",
                                  "m37-desktop: real BoringFS root mounted")
                if any(value in text for value in forbidden):
                    raise RuntimeError(f"unsafe rejection path: {label}\n{text[-6000:]}")
                if vm.poll() is not None or not qmp("query-status")["running"]:
                    raise RuntimeError(f"guest did not remain halted: {label}")
                return
            witness("live-root: writable RAM-only BoringFS; no physical block devices registered")
            witness("boring-init: desktop session state RUNNING")
            witness("wm: boring.wm Ring3 policy ready; no pixel mappings")
            witness("wm: frame ready")
            qmp("screendump", {"filename": str(case / "desktop.ppm")})
            key("ret", True)
            witness("wm: Super+Return spawned /bin/boring-terminal")
            witness("boring-spawn: VFS executable source /bin/boring-shell")
            witness("boring-terminal: Ring3 managed client + PTY + boring-shell ready")
            children = wait(lambda text: (matches if len(matches := re.findall(
                r"boring-spawn: parent pid (\d+) child pid (\d+) task \d+ detached", text))
                >= 2 else None), "terminal and shell pids")
            terminal, shell = children[-1]
            if children[-2][1] != terminal:
                raise RuntimeError("shell not spawned by native terminal")
            stdin_marker = f"fd-read: pid {shell} fd 0 bytes 1"

            def line(value):
                for char in value:
                    before = log().count(stdin_marker)
                    key({" ": "spc", ".": "dot", "-": "minus", "/": "slash"}.get(char, char))
                    witness(stdin_marker, before + 1)
                before = log().count(stdin_marker)
                key("ret")
                witness(stdin_marker, before + 1)

            def cat(expected):
                count = log().count("boring-spawn: VFS executable source /bin/cat")
                line("cat live-test.txt")
                witness("boring-spawn: VFS executable source /bin/cat", count + 1)
                pid = wait(lambda text: re.findall(
                    rf"boring-spawn: parent pid {shell} child pid (\d+) task \d+ foreground", text),
                    "foreground cat")[-1]
                witness(f"boring-spawn: child pid {pid} exited status {expected}")
                if expected == 0:
                    witness(f"fd-write: pid {pid} fd 1 bytes 10")

            if write_session:
                line("touch live-test.txt")
                line("write live-test.txt ephemeral")
                cat(0)
            else:
                cat(1)
            # Decode real framebuffer pixels, not echoed input or serial text.
            # The mouse has not moved; park it at the lower right using HID.
            for x, y in ((10000, 20000), (12345, 23456), (32767, 32767)):
                qmp("input-send-event", {"events": [
                    {"type": "abs", "data": {"axis": "x", "value": x}},
                    {"type": "abs", "data": {"axis": "y", "value": y}},
                ]})
                time.sleep(0.15)
            witness("display: M54 USB tablet movement reached Ring3 desktop", 2)
            frame = WM["frames"](log())[-1]
            metadata = dict(frame, width=800, height=600, cursor_x=799, cursor_y=599)
            TERM["decode"].__globals__["MAX_COLS"] = 160
            TERM["decode"].__globals__["MAX_ROWS"] = 96
            expected_line = "ephemeral" if write_session else "cat: cannot open"
            ppm = case / "terminal.ppm"
            deadline = time.monotonic() + 10
            while True:
                qmp("screendump", {"filename": str(ppm)})
                try:
                    rows = next(iter(TERM["decode"](ppm, metadata).values()))
                    if not any(row.strip() == expected_line for row in rows):
                        raise ValueError(f"expected terminal line absent: {expected_line}")
                except ValueError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
                    continue
                break
            (case / "terminal.txt").write_text("\n".join(rows) + "\n")
            key("e", True)
            witness("wm: Super+E spawned /bin/boring-edit")
            witness("boring-spawn: VFS executable source /bin/boring-edit")
            witness("boring-edit: Ring3 managed client ready")
            key("f", True)
            witness("wm: Super+F spawned /bin/boring-files")
            witness("boring-spawn: VFS executable source /bin/boring-files")
            witness("boring-files: Ring3 managed client ready")
            wait(lambda text: any(frame["count"] == 3 for frame in WM["frames"](text)),
                 "three tiled native application windows")
            qmp("screendump", {"filename": str(case / "apps.ppm")})
            text = log()
            if any(marker in text for marker in (
                "m61-root: writable BoringFS mounted from usb0", "m57-desktop:",
                "VirtIO block:", "AHCI:")):
                raise RuntimeError("live mode entered a persistent backend")
        except Exception:
            if vm.poll() is None:
                try:
                    qmp("screendump", {"filename": str(case / "failure.ppm")})
                except Exception:
                    pass
            raise
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()


def iso_extent(path, expected):
    """Locate a single ISO9660 extent, verifying its bytes against build output."""
    output = subprocess.check_output(
        [os.environ.get("XORRISO", "xorriso"), "-indev", str(ISO),
         "-find", path, "-exec", "report_lba", "--"],
        text=True, stderr=subprocess.STDOUT)
    records = re.findall(
        r"^File data lba:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*, '(.*)'$",
        output, re.MULTILINE)
    if len(records) != 1:
        raise RuntimeError(f"expected a single ISO extent for {path}: {output}")
    extent, lba, blocks, size, reported = records[0]
    offset = int(lba) * 2048
    if (extent != "0" or reported != path or int(size) != len(expected)
            or int(blocks) * 2048 < len(expected)
            or ISO.read_bytes()[offset:offset + len(expected)] != expected):
        raise RuntimeError(f"ISO extent does not match built file: {path}")
    return offset


def replace_once(data, old, new):
    if len(old) != len(new) or data.count(old) != 1:
        raise RuntimeError(f"cannot apply unique same-length ISO mutation: {old!r}")
    return data.replace(old, new, 1)


def negative_boots(sata, virtio):
    """Mutate only known extents of disposable copies of the actual hybrid ISO."""
    original = ISO.read_bytes()
    config = (ROOT / "limine-live.conf").read_bytes()
    seed = SEED.read_bytes()
    init = (ROOT / "build/live/user/boring-init-desktop.elf").read_bytes()
    config_at = iso_extent("/boot/limine/limine.conf", config)
    root_at = iso_extent("/boot/user/live-root.bfs", seed)
    init_at = iso_extent("/boot/user/boring-init.elf", init)
    missing = replace_once(config, b"    module_path: boot():/boot/user/live-root.bfs",
                           b"#   module_path: boot():/boot/user/live-root.bfs")
    missing = replace_once(missing, b"    module_string: boringos-live-root",
                           b"#   module_string: boringos-live-root")
    wrong = replace_once(config, b"boringos-live-root", b"boringos-bad--root")
    invalid_modules = ("live-root: invalid or missing boot modules",
                       "M37 desktop FAILED: subsystem/root init", False)
    invalid_fs = ("live-root: BoringFS mount failed; no disk fallback",
                  "M37 desktop FAILED: subsystem/root init", False)
    invalid_init = ("live-root: writable RAM-only BoringFS; no physical block devices registered",
                    "M37 desktop FAILED: init process/image", True)
    cases = (
        ("missing-root", config_at, missing, invalid_modules),
        ("wrong-root-tag", config_at, wrong, invalid_modules),
        ("corrupt-root", root_at, bytes(512) + seed[512:], invalid_fs),
        ("corrupt-init", init_at, bytes(4) + init[4:], invalid_init),
    )
    fallback = OUT / "fallback-usb.img"
    shutil.copyfile(SEED, fallback)
    evidence = []
    for label, offset, replacement, rejection in cases:
        mutated = original[:offset] + replacement + original[offset + len(replacement):]
        if mutated == original or len(mutated) != len(original):
            raise RuntimeError(f"invalid ISO mutation: {label}")
        usb = OUT / f"{label}.img"
        usb.write_bytes(mutated)
        paths = (usb, fallback, sata, virtio, ISO)
        hashes = [digest(path) for path in paths]
        run_boot(label, usb, sata, virtio, False, rejection, fallback)
        if hashes != [digest(path) for path in paths]:
            raise RuntimeError(f"rejected {label} modified attached storage")
        evidence.append(f"{label}: explicit kernel rejection, no disk fallback, "
                        "writable media unchanged: PASS\n")
    return "".join(evidence)


def main():
    if not ISO.is_file() or not SEED.is_file():
        raise SystemExit("Run make iso-live first")
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    usb = OUT / "usb.img"
    sata = OUT / "sata.img"
    virtio = OUT / "virtio.img"
    shutil.copyfile(ISO, usb)
    shutil.copyfile(SEED, sata)
    shutil.copyfile(SEED, virtio)
    paths = (usb, sata, virtio, ISO)
    hashes = [digest(path) for path in paths]
    run_boot("first-boot", usb, sata, virtio, True)
    if hashes != [digest(path) for path in paths]:
        raise RuntimeError("first live session modified attached storage")
    run_boot("second-boot", usb, sata, virtio, False)
    if hashes != [digest(path) for path in paths]:
        raise RuntimeError("second live session modified attached storage")
    negative_proof = negative_boots(sata, virtio)
    (OUT / "proof.txt").write_text(
        "UEFI direct USB boot of actual ISO: PASS\n"
        "Native BoringWM and Terminal/Edit/Files launch: PASS\n"
        "Write then independent fresh boot discards RAM-root file: PASS\n"
        "Writable USB/SATA/VirtIO images and source ISO SHA256 unchanged: PASS\n"
        + negative_proof +
        "Physical hardware and Ventoy: NOT TESTED\n" +
        "".join(f"{path.name} sha256 before/after={value}\n"
                for path, value in zip(paths, hashes)))
    print((OUT / "proof.txt").read_text())


if __name__ == "__main__":
    main()
