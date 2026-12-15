"""Trusted synthetic workers used only by the offline watchdog tests."""
import os
import signal
import subprocess
import sys
import time

mode = sys.argv[1]
fd = int(os.environ.get("SUPERVISOR_FD", "-1"))
if mode == "exit":
    print("fixture complete")
    raise SystemExit(0)
if mode == "fail":
    raise SystemExit(7)
if mode == "silent":
    time.sleep(10)
if mode == "flood":
    os.write(1, b"x" * 65536)
if mode == "descendant":
    descendant = subprocess.Popen([sys.executable, __file__, "silent"])
    print(descendant.pid, flush=True)
    def stop(_signum, _frame):
        descendant.wait(timeout=0.1)
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
while True:
    if mode in ("heartbeat", "progress", "descendant", "flood"):
        os.write(fd, b"H\n")
    if mode in ("progress", "flood"):
        os.write(fd, b"P\n")
    time.sleep(0.01)
