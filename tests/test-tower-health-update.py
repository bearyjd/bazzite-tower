#!/usr/bin/env python3
"""Offline fixtures for the tower-health "Update pipeline" block.

rpm-ostree, journalctl and id are faked on a PATH-only directory; /run/ostree is faked
through TOWER_HEALTH_FSROOT. An empty, denied or unrecognized previous-boot journal must
be UNKNOWN, never PASS. The default run must never touch the network.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
HEALTH = ROOT / "system_files/usr/libexec/bazzite-tower-health"
DAY = 86400

MOCK = r'''#!/usr/bin/python3
import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["TRACE"], "a") as log:
    log.write(json.dumps([name] + args) + "\n")
if name == "id":
    print(os.environ.get("MOCK_ID", "1000"))
elif name == "rpm-ostree":
    mode = os.environ.get("RPMOSTREE", "staged")
    if mode == "fail":
        print("error: denied", file=sys.stderr); sys.exit(1)
    if mode == "garbage":
        print("not json"); sys.exit(0)
    deployments = [{"booted": True, "version": "booted-v1", "checksum": "a", "container-image-reference": "x@sha256:1"}]
    if mode == "staged":
        deployments.append({"staged": True, "version": "staged-v2", "checksum": "b", "container-image-reference": "x@sha256:2"})
    print(json.dumps({"deployments": deployments}))
elif name == "journalctl":
    if args[:2] == ["-b", "-1"] and "ostree-finalize-staged.service" in args:
        mode = os.environ.get("FINALIZE", "ok")
        if mode == "fail":
            print("ostree-finalize-staged.service: Failed to set up mount namespacing: /etc: No such file or directory")
            print("ostree-finalize-staged.service: Failed at step NAMESPACE spawning /usr/bin/ostree: No such file or directory")
            print("ostree-finalize-staged.service: Failed with result 'exit-code'.")
        elif mode == "failed-result":
            print("ostree-finalize-staged.service: Failed with result 'timeout'.")
        elif mode == "ok":
            print("Finalizing staged deployment")
            print("ostree-finalize-staged.service: Deactivated successfully.")
        elif mode == "empty":
            pass
        elif mode == "noentries":
            print("-- No entries --")
        elif mode == "denied":
            print("Hint: You are currently not seeing messages from other users and the system.")
        elif mode == "rc":
            print("Failed to open journal", file=sys.stderr); sys.exit(1)
        elif mode == "unrelated":
            print("something else entirely")
        elif mode == "text":
            print(os.environ["FINALIZE_TEXT"]); sys.exit(int(os.environ.get("FINALIZE_RC", "0")))
    else:
        print("mce: [Hardware Error]: Corrected cache error")
elif name == "skopeo":
    print("{}")
elif name == "systemctl":
    if args and args[0] == "is-enabled": print("disabled"); sys.exit(1)
    if args and args[0] == "is-active": print("inactive"); sys.exit(3)
elif name in ("cat", "rpm", "fwupdmgr", "ls", "matchpathcon", "ras-mc-ctl", "mokutil", "uname", "selinuxenabled"):
    pass
else:
    raise SystemExit("unexpected command: " + name)
'''


class UpdatePipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tower-upd-test-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.fs = self.base / "fs"
        (self.fs / "run/ostree").mkdir(parents=True)
        self.trace = self.base / "trace"
        for name in ("timeout", "head", "tr", "awk", "python3", "grep", "tail", "cut", "stat"):
            found = shutil.which(name)
            if found is None:
                raise AssertionError("required tool missing on the test host: " + name)
            (self.bin / name).symlink_to(found)
        for name in ("id", "rpm-ostree", "journalctl", "skopeo", "systemctl", "cat", "rpm",
                     "fwupdmgr", "ls", "matchpathcon", "ras-mc-ctl", "mokutil", "uname",
                     "selinuxenabled"):
            p = self.bin / name
            p.write_text(MOCK)
            p.chmod(0o755)
        self.env = {"PATH": str(self.bin), "TOWER_HEALTH_FSROOT": str(self.fs),
                    "TRACE": str(self.trace)}

    def stage(self, age_days):
        f = self.fs / "run/ostree/staged-deployment"
        f.write_text("")
        t = time.time() - age_days * DAY
        os.utime(f, (t, t))

    def run_health(self, *args, **env):
        result = subprocess.run(["/bin/bash", str(HEALTH), *args], env={**self.env, **env},
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("== Update pipeline", result.stdout)
        block = result.stdout.split("== Update pipeline", 1)[1].split("\n\n", 1)[0]
        return {line.split(":", 1)[0].strip(): line.split(":", 1)[1].strip()
                for line in block.splitlines()[1:] if line.startswith("  ") and ":" in line[:34]}

    def calls(self):
        return [json.loads(x) for x in self.trace.read_text().splitlines()] if self.trace.exists() else []

    # Staged deployment age
    def test_nothing_staged_passes(self):
        self.assertTrue(self.run_health(RPMOSTREE="none")["Staged deployment"].startswith("PASS"))

    def test_fresh_staged_passes(self):
        self.stage(1)
        self.assertTrue(self.run_health()["Staged deployment"].startswith("PASS"))

    def test_old_staged_warns(self):
        self.stage(4)
        value = self.run_health()["Staged deployment"]
        self.assertTrue(value.startswith("WARN"), value)

    def test_staged_age_boundary(self):
        self.stage(2.9)
        self.assertTrue(self.run_health()["Staged deployment"].startswith("PASS"))
        self.stage(3.1)
        self.assertTrue(self.run_health()["Staged deployment"].startswith("WARN"))

    def test_staged_but_marker_missing_is_unknown(self):
        self.assertTrue(self.run_health()["Staged deployment"].startswith("UNKNOWN"))

    def test_rpm_ostree_failure_or_garbage_is_unknown(self):
        self.stage(1)
        for mode in ("fail", "garbage"):
            self.assertTrue(self.run_health(RPMOSTREE=mode)["Staged deployment"].startswith("UNKNOWN"), mode)

    def test_rpm_ostree_missing_is_unknown(self):
        (self.bin / "rpm-ostree").unlink()
        self.assertTrue(self.run_health()["Staged deployment"].startswith("UNKNOWN"))

    # Previous-boot finalize result
    def test_finalize_failure_text_warns(self):
        for mode in ("fail", "failed-result"):
            self.assertTrue(self.run_health(FINALIZE=mode)["Last finalize"].startswith("WARN"), mode)

    def test_finalize_success_passes(self):
        self.assertTrue(self.run_health(FINALIZE="ok")["Last finalize"].startswith("PASS"))

    def test_finalize_empty_denied_or_unrecognized_is_unknown_never_pass(self):
        for mode in ("empty", "noentries", "denied", "rc", "unrelated"):
            value = self.run_health(FINALIZE=mode)["Last finalize"]
            self.assertTrue(value.startswith("UNKNOWN"), mode + ": " + value)

    def test_finalize_journalctl_missing_is_unknown(self):
        (self.bin / "journalctl").unlink()
        self.assertTrue(self.run_health()["Last finalize"].startswith("UNKNOWN"))

    def test_finalize_probe_is_bounded_and_read_only(self):
        self.run_health()
        calls = [c for c in self.calls() if c[0] == "journalctl" and "ostree-finalize-staged.service" in c]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:3], ["-b", "-1"])
        self.assertIn("-n", calls[0])

    SUCCESS = "ostree-finalize-staged.service: Deactivated successfully."

    def finalize(self, text, **env):
        return self.run_health(FINALIZE="text", FINALIZE_TEXT=text, **env)["Last finalize"]

    def test_each_failure_message_warns_even_beside_a_success_line(self):
        for message in ("Failed to set up mount namespacing: /etc", "Failed at step EXEC spawning",
                        "Failed with result 'signal'.", "status=226/NAMESPACE",
                        "/usr/bin/ostree: No such file or directory", "failed with result 'timeout'."):
            value = self.finalize(message + "\n" + self.SUCCESS)
            self.assertTrue(value.startswith("WARN"), message + ": " + value)

    def test_partial_journal_evidence_is_unknown_even_with_a_success_line(self):
        for message in ("Permission denied", "Access denied", "Hint: You are currently not seeing messages",
                        "No journal files were found."):
            value = self.finalize(message + "\n" + self.SUCCESS)
            self.assertTrue(value.startswith("UNKNOWN"), message + ": " + value)
        value = self.finalize(self.SUCCESS, FINALIZE_RC="1")
        self.assertTrue(value.startswith("UNKNOWN"), value)

    def test_a_staged_marker_from_the_future_is_unknown(self):
        self.stage(-1)
        self.assertTrue(self.run_health()["Staged deployment"].startswith("UNKNOWN"))

    # Contract
    def test_default_run_never_uses_the_network_tools(self):
        self.stage(1)
        self.run_health()
        self.assertFalse([c for c in self.calls() if c[0] in ("skopeo", "curl", "wget")])

    def test_only_one_argument_form_is_accepted(self):
        result = subprocess.run(["/bin/bash", str(HEALTH), "--check-registry"], env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2)

    def test_legend_explains_warn_and_unknown(self):
        result = subprocess.run(["/bin/bash", str(HEALTH)], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertIn("lost or stalled update evidence", result.stdout)

    def test_block_precedes_diagnostics_and_runs_with_the_flag(self):
        self.stage(1)
        result = subprocess.run(["/bin/bash", str(HEALTH), "--diagnostics"], env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(result.stdout.index("== Update pipeline"), result.stdout.index("== Bounded fresh-boot"))


if __name__ == "__main__":
    unittest.main()
