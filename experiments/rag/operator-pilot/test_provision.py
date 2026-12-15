import unittest
from pathlib import Path
from unittest.mock import patch
import provision as p

IDENTITY = "12345678-1234-4234-8234-123456789abc"
ROOT = Path("/example/sovereign")


class TestPilot(unittest.TestCase):
    def test_only_fixed_creation(self):
        commands = p.vm_plan(ROOT, IDENTITY, "bios")
        self.assertEqual([c[0] for c in commands], ["createvm", "modifyvm", "clonemedium", "createmedium", "storagectl", "storageattach", "storageattach"])
        self.assertIn(p.NAME, commands[0])
        self.assertEqual(commands[1][1], IDENTITY)
        self.assertTrue(all(c[1] == IDENTITY for c in commands[4:]))
        self.assertNotIn("startvm", [c[0] for c in commands])

    def test_no_network_or_shares(self):
        cmd = p.vm_plan(ROOT, IDENTITY, "efi")[1]
        for n in range(1, 9):
            self.assertEqual(cmd[cmd.index(f"--nic{n}") + 1], "none")
        for flag, val in (("--clipboard-mode", "disabled"), ("--drag-and-drop", "disabled"), ("--usb-xhci", "off"), ("--vrde", "off")):
            self.assertEqual(cmd[cmd.index(flag) + 1], val)

    def test_fixed_limits(self):
        cmd = p.vm_plan(ROOT, IDENTITY, "bios")[1]
        for flag, val in (("--memory", "2048"), ("--cpus", "2"), ("--cpu-execution-cap", "50")):
            self.assertEqual(cmd[cmd.index(flag) + 1], val)

    def test_no_target_override(self):
        with self.assertRaises(p.Hold):
            p.validate_manifest({"root": str(ROOT), "base_sha256": "a" * 64, "firmware": "bios", "vm_name": "other"})

    def test_bad_firmware(self):
        with self.assertRaises(p.Hold):
            p.vm_plan(ROOT, IDENTITY, "arbitrary")

    def test_bad_uuid(self):
        with self.assertRaises(ValueError):
            p.vm_plan(ROOT, "other", "bios")

    def test_bad_digest(self):
        with self.assertRaises(p.Hold):
            p.validate_manifest({"root": str(ROOT), "base_sha256": "z" * 64, "firmware": "efi"})

    def test_relative_root_refused(self):
        with self.assertRaises(p.Hold):
            p.validate_manifest({"root": "relative", "base_sha256": "a" * 64, "firmware": "efi"})

    def test_no_retry_on_failure(self):
        calls = []
        def runner(cmd):
            calls.append(cmd)
            if len(calls) == 2:
                raise p.Hold("simulated unknown outcome")
        commands = p.vm_plan(ROOT, IDENTITY, "bios")
        with self.assertRaises(p.Hold):
            p.execute_plan(commands, runner)
        self.assertEqual(calls, commands[:2])

    def test_refuse_root(self):
        with patch.object(p.os, "geteuid", return_value=0):
            with self.assertRaises(p.Hold):
                p.preflight({"root": str(ROOT), "base_sha256": "a" * 64, "firmware": "bios"})


if __name__ == "__main__":
    unittest.main()
