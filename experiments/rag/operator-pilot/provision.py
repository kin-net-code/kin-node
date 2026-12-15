"""Local, non-root pilot for one new offline RAG VM. No MCP listener."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import uuid

NAME = "kin-rag-v1"
VBOX = "/usr/bin/VBoxManage"
RAM_MIB = 2048
MIN_AVAILABLE_MIB = 5632
MIN_FREE_GIB = 136


class Hold(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Hold(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def trusted_dir(path):
    require(path.is_absolute() and path.resolve(strict=True) == path,
            "noncanonical storage path")
    st = path.stat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
            and not st.st_mode & 0o022, "storage ownership/mode mismatch")


def validate_manifest(m):
    require(type(m) is dict and set(m) == {"root", "base_sha256", "firmware"},
            "invalid manifest fields")
    require(isinstance(m["root"], str) and m["root"].startswith("/"),
            "absolute root required")
    require(isinstance(m["base_sha256"], str) and
            re.fullmatch(r"[0-9a-f]{64}", m["base_sha256"]), "invalid digest")
    require(m["firmware"] in ("bios", "efi"), "invalid firmware")
    return Path(m["root"])


def vm_plan(root, identity, firmware):
    """Fixed plan; inputs come from local owner manifest, never model text."""
    require(str(uuid.UUID(identity)) == identity, "invalid VM UUID")
    require(firmware in ("bios", "efi"), "invalid firmware")
    state = root / "vm-state"
    dest = state / NAME
    osdisk = dest / "system.vdi"
    index = dest / "index.vdi"
    base = root / "vm-images" / "rag-base.vdi"
    return [
        ["createvm", "--name", NAME, "--uuid", identity,
         "--ostype", "Ubuntu_64", "--basefolder", str(state), "--register"],
        ["modifyvm", identity, "--memory", str(RAM_MIB), "--cpus", "2",
         "--cpu-execution-cap", "50", "--firmware", firmware,
         "--boot1", "disk", "--boot2", "none", "--boot3", "none", "--boot4", "none",
         *[a for n in range(1, 9) for a in (f"--nic{n}", "none")],
         "--clipboard-mode", "disabled", "--drag-and-drop", "disabled",
         "--usb-ohci", "off", "--usb-ehci", "off", "--usb-xhci", "off",
         "--vrde", "off", "--audio-enabled", "off", "--accelerate-3d", "off"],
        ["clonemedium", "disk", str(base), str(osdisk), "--format", "VDI", "--variant", "Standard"],
        ["createmedium", "disk", "--filename", str(index), "--size", "16384", "--format", "VDI"],
        ["storagectl", identity, "--name", "SATA", "--add", "sata", "--controller", "IntelAhci"],
        ["storageattach", identity, "--storagectl", "SATA", "--port", "0", "--device", "0", "--type", "hdd", "--medium", str(osdisk)],
        ["storageattach", identity, "--storagectl", "SATA", "--port", "1", "--device", "0", "--type", "hdd", "--medium", str(index)],
    ]


def execute_plan(commands, run):
    for command in commands:
        run(command)


def run_vbox(args):
    # No shell, caller-provided command, network or elevation. Local owner only.
    try:
        p = subprocess.run([VBOX, *args], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, timeout=900, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Hold("VirtualBox operation failed; inspect local state, do not replay") from exc
    return p.stdout


def preflight(m, run=run_vbox):
    root = validate_manifest(m)
    require(os.geteuid() != 0, "run as the intended non-root VM owner")
    for p in (root, root / "vm-images", root / "vm-state"):
        trusted_dir(p)
    base = root / "vm-images" / "rag-base.vdi"
    require(base.resolve(strict=True) == base, "base path is not canonical")
    st = base.stat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()
            and not st.st_mode & 0o222, "base must be owner-held read-only file")
    for p in (root / "vm-state" / NAME, root / "vm-state" / (NAME + ".claim.json")):
        require(not os.path.lexists(p), "existing/partial target; reconcile manually")
    require(digest(base) == m["base_sha256"], "base digest mismatch")
    mem = int(next(l.split()[1] for l in Path("/proc/meminfo").read_text().splitlines()
                   if l.startswith("MemAvailable:"))) // 1024
    free = min(shutil.disk_usage(p).free for p in (root, root / "vm-state")) // 2**30
    require(mem >= MIN_AVAILABLE_MIB and free >= MIN_FREE_GIB, "host capacity insufficient")
    require((os.cpu_count() or 0) >= 2, "CPU capacity insufficient")
    require(run(["--version"]).startswith("7."), "unsupported VirtualBox version")
    require('"' + NAME + '"' not in run(["list", "vms"]), "VM name collision")
    require(not run(["list", "runningvms"]).strip(), "another VM is running")
    require(str(base) not in run(["list", "hdds"]), "base is registered; use a separate artifact")
    return root, {"available_mib": mem, "free_gib": free, "state": "PREFLIGHT_ONLY"}


def provision(m, run=run_vbox):
    root, receipt = preflight(m, run)
    identity = str(uuid.uuid4())
    claim = root / "vm-state" / (NAME + ".claim.json")
    # Persist identity BEFORE any hypervisor mutation; never auto-replay a partial apply.
    fd = os.open(claim, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"vm_uuid": identity, "base_sha256": m["base_sha256"],
                   "state": "ATTEMPTED_DO_NOT_REPLAY"}, f)
        f.flush()
        os.fsync(f.fileno())
    # The approved VDI must be standalone. Inspect only after the durable claim.
    base = root / "vm-images" / "rag-base.vdi"
    info = run(["showmediuminfo", "disk", str(base)])
    require(re.search(r"(?mi)^Parent UUID:\s*base\s*$", info), "base parent not verified")
    require(re.search(r"(?mi)^Storage format:\s*VDI\s*$", info), "base format not verified")
    size = re.search(r"(?mi)^Capacity:\s*(\d+)\s*MBytes\s*$", info)
    require(size and 0 < int(size.group(1)) <= 20480, "base capacity not verified")
    require(digest(base) == m["base_sha256"], "base changed after inspection")
    require(not run(["list", "runningvms"]).strip(), "guest activity changed")
    execute_plan(vm_plan(root, identity, m["firmware"]), run)
    # Do not boot automatically. Independent full configuration/isolation review first.
    return {**receipt, "state": "CREATED_UNVERIFIED_POWERED_OFF", "vm_name": NAME}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path, help="local owner-controlled JSON file")
    p.add_argument("--apply", action="store_true", help="create the one fixed VM")
    a = p.parse_args()
    try:
        st = a.manifest.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()
                and not st.st_mode & 0o077, "manifest must be private owner file")
        m = json.loads(a.manifest.read_text())
        result = provision(m) if a.apply else preflight(m)[1]
        print(json.dumps(result))
    except Hold as exc:
        print(json.dumps({"state": "HOLD", "reason": str(exc)}))
        return 1
    except (OSError, ValueError, StopIteration):
        print(json.dumps({"state": "HOLD", "reason": "invalid or missing local prerequisite; inspect partial state before any retry"}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
