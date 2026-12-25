#!/usr/bin/env python3
"""An interactive serial prompt must be visible while the writer stays open."""
import os
from pathlib import Path
import select
import subprocess
import sys
import time

DRAIN = Path(__file__).with_name("serial-drain.py")


def read_exact(pipe, expected):
    received = bytearray()
    deadline = time.monotonic() + 5.0
    while len(received) < len(expected):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([pipe], [], [], remaining)[0]:
            raise AssertionError(f"serial drain withheld live bytes: {received!r}")
        chunk = os.read(pipe.fileno(), len(expected) - len(received))
        if not chunk:
            raise AssertionError(f"serial drain closed early: {received!r}")
        received.extend(chunk)
    if received != expected:
        raise AssertionError(f"unexpected serial stream: {received!r}, expected {expected!r}")


def main():
    with subprocess.Popen([sys.executable, str(DRAIN)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          bufsize=0) as process:
        try:
            process.stdin.write(b"boring-shell ready.\r\n")
            read_exact(process.stdout, b"boring-shell ready.\n")
            # Keep stdin open, as QEMU does. No newline, no EOF, no padding.
            process.stdin.write(b"boring@boringos:/$ ")
            read_exact(process.stdout, b"boring@boringos:/$ ")
            process.stdin.write(b"ping 10.0.2.2\r")
            read_exact(process.stdout, b"ping 10.0.2.2")
            process.stdin.write(b"\n")
            read_exact(process.stdout, b"\n")
            process.stdin.close()
            if process.wait(timeout=5) != 0:
                raise AssertionError(process.stderr.read().decode(errors="replace"))
            if process.stdout.read():
                raise AssertionError("serial drain emitted extra bytes at EOF")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    print("serial-drain-host-test: live non-newline prompt and CR filtering PASS")


if __name__ == "__main__":
    main()
