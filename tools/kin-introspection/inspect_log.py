"""Read-only local JSONL inspection; --follow observes a still-running producer.

No network listener, callbacks, or mutable control surface. JSON output escapes
control characters. A partial tail is retried in follow mode and otherwise
reported as incomplete rather than silently accepted.
"""
from __future__ import annotations
import argparse
import json
import os
import stat
import sys
import time

MAX_LINE = 64 * 1024


def events(path, *, follow=False, stop_after=None, timeout=30.0):
    if stop_after is not None and (type(stop_after) is not int or stop_after < 1):
        raise ValueError("invalid record limit")
    if type(timeout) not in (int, float) or not 0 < timeout <= 60:
        raise ValueError("timeout must be in (0,60]")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    count = 0
    pending_partial = False
    started = time.monotonic()
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("inspection requires a regular file")
        while True:
            if follow and time.monotonic() - started >= timeout:
                if pending_partial:
                    raise ValueError("incomplete journal tail at timeout")
                return
            offset = handle.tell()
            line = handle.readline(MAX_LINE + 1)
            if len(line) > MAX_LINE:
                raise ValueError("trace record exceeds bound")
            if line and line.endswith(b"\n"):
                pending_partial = False
                entry = json.loads(line)
                if type(entry) is not dict or entry.get("schema") != "kin.introspection/0.1":
                    raise ValueError("unknown trace record")
                yield entry
                count += 1
                if stop_after is not None and count >= stop_after:
                    return
            else:
                pending_partial = bool(line)
                if not follow:
                    if line:
                        raise ValueError("incomplete journal tail")
                    return
                if time.monotonic() - started >= timeout:
                    if line:
                        raise ValueError("incomplete journal tail at timeout")
                    return
                handle.seek(offset)
                time.sleep(0.025)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal")
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    try:
        for entry in events(args.journal, follow=args.follow, stop_after=args.limit, timeout=args.timeout):
            print(json.dumps(entry, ensure_ascii=True, separators=(",", ":"), allow_nan=False), flush=True)
    except (ValueError, OSError) as error:
        print(type(error).__name__ + ": inspection failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
