#!/usr/bin/env python3
"""Offline fixtures for the tower-health fuse-overlayfs suspend WARN.

/proc is faked through TOWER_HEALTH_FSROOT. Only /proc/<pid>/comm == fuse-overlayfs counts;
command lines are never read or printed. No daemon -> no output from this check.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HEALTH = ROOT / "system_files/usr/libexec/bazzite-tower-health"

MOCK = r'''#!/usr/bin/python3
import os, pathlib, sys
if pathlib.Path(sys.argv[0]).name == "id":
    print(os.environ.get("MOCK_ID", "1000"))
'''


class FuseOverlayfs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tower-fuse-test-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.fs = self.base / "fs"
        (self.fs / "proc").mkdir(parents=True)
        for name in ("timeout", "head", "tr", "awk", "python3", "grep", "tail", "cut", "stat"):
            (self.bin / name).symlink_to(shutil.which(name))
        for name in ("id", "rpm-ostree", "journalctl", "systemctl", "cat", "rpm", "fwupdmgr",
                     "ls", "matchpathcon", "ras-mc-ctl", "mokutil", "uname", "selinuxenabled"):
            p = self.bin / name
            p.write_text(MOCK)
            p.chmod(0o755)

    def proc(self, pid, comm):
        d = self.fs / "proc" / str(pid)
        d.mkdir()
        (d / "cmdline").write_text("fuse-overlayfs\0-o\0lowerdir=/SECRET/PATH\0")
        if comm is not None:
            (d / "comm").write_text(comm + "\n")

    def lines(self):
        result = subprocess.run(["/bin/bash", str(HEALTH)],
                                env={"PATH": str(self.bin), "TOWER_HEALTH_FSROOT": str(self.fs)},
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("SECRET", result.stdout)
        return [x for x in result.stdout.splitlines() if "fuse-overlayfs" in x]

    def test_none_running_is_silent(self):
        self.proc(100, "bash")
        self.assertEqual(self.lines(), [])

    def test_one_daemon_warns_with_count(self):
        self.proc(100, "fuse-overlayfs")
        self.proc(101, "bash")
        out = self.lines()
        self.assertEqual(len(out), 1)
        self.assertIn("WARN", out[0])
        self.assertIn("(1)", out[0])
        self.assertIn("docs/RUNBOOK.md", out[0])

    def test_two_daemons_warn_with_count(self):
        self.proc(100, "fuse-overlayfs")
        self.proc(101, "fuse-overlayfs")
        out = self.lines()
        self.assertEqual(len(out), 1)
        self.assertIn("(2)", out[0])

    def test_unreadable_entry_tolerated(self):
        self.proc(100, None)
        (self.fs / "proc/100/comm").mkdir()  # reading a directory fails
        self.proc(101, "fuse-overlayfs")
        self.assertIn("(1)", self.lines()[0])

    def test_similar_names_do_not_match(self):
        self.proc(100, "fuse-overlayfs-helper")
        self.proc(101, "xfuse-overlayfs")
        self.assertEqual(self.lines(), [])


if __name__ == "__main__":
    unittest.main()
