#!/usr/bin/env python3
"""Copy live serial bytes, removing CR without waiting for a newline or EOF."""
import os
import sys


def main():
    # Buffered readers can wait for an entire line/block. Serial prompts
    # deliberately have no final newline: drain whichever bytes are available.
    source = sys.stdin.fileno()
    sink = sys.stdout.fileno()
    while True:
        data = os.read(source, 4096)
        if not data:
            return
        pending = memoryview(data.replace(b"\r", b""))
        while pending:
            written = os.write(sink, pending)
            if written <= 0:
                raise OSError("serial drain could not advance output")
            pending = pending[written:]


if __name__ == "__main__":
    main()
