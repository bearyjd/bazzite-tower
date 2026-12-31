#!/usr/bin/env python3
"""Offline runtime fixtures: probes, identity selection and fixed repair target."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HEALTH = ROOT / "system_files/usr/libexec/bazzite-tower-health"
REPAIR = ROOT / "system_files/usr/libexec/bazzite-tower-boot-log-label"
RECIPES = ROOT / "system_files/usr/share/ublue-os/just/60-custom.just"

MOCK = r'''#!/usr/bin/python3
import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["TRACE"], "a") as log:
    log.write(json.dumps([name] + args) + "\n")
if name == "rpm-ostree":
    if args == ["status", "--json"]:
        mode = os.environ.get("IDENTITY", "ok")
        if mode == "denied":
            print("Permission denied", file=sys.stderr); sys.exit(1)
        if mode == "invalid":
            print("{}"); sys.exit()
        if mode == "two-booted":
            print(json.dumps({"deployments": [{"booted": True, "version": "one"}, {"booted": True, "version": "two"}]})); sys.exit()
        if mode == "none-booted":
            print(json.dumps({"deployments": [{"booted": False, "version": "idle"}]})); sys.exit()
        if mode == "dirty":
            print(json.dumps({"deployments": [{"booted": True, "version": "v\x1b[2J" + "z" * 1000}]})); sys.exit()
        if mode == "huge":
            sys.stdout.write("x" * 2200000); sys.exit()
        print(json.dumps({"deployments": [
            {"booted": True, "version": "booted-v1", "checksum": "ostree-only",
             "container-image-reference": "ostree-image-signed:docker://example@sha256:abc",
             "packages": ["PRIVATE-MANIFEST-MARKER"]},
            {"staged": True, "version": "staged-v2", "checksum": "staged-tree",
             "container-image-reference": "example@sha256:def"}]}))
    else: print("rpm-ostree fixture")
elif name == "systemctl":
    if args[0] == "--user":
        if os.environ.get("USER_MGR") == "hang":
            import time; time.sleep(15)
        if os.environ.get("USER_MGR") == "down":
            print("Failed to connect to bus: No medium found", file=sys.stderr); sys.exit(1)
        units = json.loads(os.environ.get("USER_UNITS", "[]"))
        if "list-units" in args:
            for u in units: print(u[0], "loaded", u[1], u[2], "Fixture description")
        elif "show" in args:
            if os.environ.get("USER_SHOW") == "fail": sys.exit(1)
            if os.environ.get("USER_SHOW") == "garbage": print("garbage without keys"); sys.exit(0)
            wanted = args[args.index("--") + 1:]
            for u in units:
                if u[0] not in wanted: continue
                # Real shape: blank-line separated Id/ActiveState/SubState/NRestarts blocks;
                # NRestarts is absent (None) on older systemd. The extra lines were never requested.
                lines = ["Id=" + os.environ.get("REPORTED_ID", u[0]), "ActiveState=" + u[1], "SubState=" + u[2]]
                if u[3] is not None: lines.append("NRestarts=" + str(u[3]))
                lines += ["Environment=LEAK_ENV_MARKER=1", "ExecStart=/leak/exec-marker --secret"]
                print("\n".join(lines))
                print()
        sys.exit(0)
    if args[0] == "is-enabled": print(os.environ.get("UNIT_ENABLED", "disabled")); sys.exit(1)
    if args[0] == "is-active": print(os.environ.get("UNIT_ACTIVE", "inactive")); sys.exit(3)
    if args[0] == "--failed": print("broken.service loaded failed failed Fixture")
    if args[0] == "show": print("ActiveState=inactive\nResult=success\nExecMainStatus=0")
elif name == "journalctl":
    if os.environ.get("JOURNAL") == "denied":
        print("Hint: You are currently not seeing messages from other users.", file=sys.stderr)
        sys.exit(0)
    print("mce: [Hardware Error]: Corrected cache error")
elif name == "cat":
    if sys.argv[-1] == "/sys/module/nvidia/version": print("999.fixture")
    else:
        for item in args:
            try: print(pathlib.Path(item).read_text())
            except OSError: print("unavailable", file=sys.stderr); sys.exit(1)
elif name == "rpm": print("fixture-package-1")
elif name == "fwupdmgr":
    print("security fixture")
    print("x" * 300 + "\n" + "\n".join("line " + str(i) for i in range(40)))
elif name == "ls": print("system_u:object_r:var_log_t:s0 " + args[-1])
elif name == "matchpathcon": print("system_u:object_r:plymouthd_var_log_t:s0")
elif name == "ras-mc-ctl": print("Corrected error fixture")
elif name == "mokutil": print("SecureBoot enabled")
elif name == "uname":
    if os.environ.get("UNAME_SLEEP"):
        import time; time.sleep(15)
    if "UNAME_OUT" in os.environ:
        sys.stdout.write(os.environ["UNAME_OUT"]); sys.exit(int(os.environ.get("UNAME_RC", "0")))
    elif os.environ.get("BUFFERED_EXCESS"):
        os.write(1, b"x" * 12290)
    elif os.environ.get("LONG_LINE"):
        print("y" * 241)
    else: print("fixture-kernel")
elif name == "stat":
    path = pathlib.Path(args[-1])
    print(os.environ.get("MOCK_UID", "0") + ":" + str(path.stat().st_nlink))
elif name == "id":
    if os.environ.get("MOCK_ID") == "unreadable": sys.exit(1)
    print(os.environ.get("MOCK_USER", "alice") if "-nu" in args else os.environ.get("MOCK_ID", "1000"))
elif name == "selinuxenabled": sys.exit(int(os.environ.get("SELINUX_RC", "0")))
elif name == "restorecon": pass
else: raise SystemExit("unexpected command: " + name)
'''


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tower-health-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.trace = self.base / "trace"
        self.env = {**os.environ, "PATH": str(self.bin), "TRACE": str(self.trace)}
        for name in ("timeout", "head", "tr", "awk", "python3", "grep", "tail", "cut"):
            (self.bin / name).symlink_to(shutil.which(name))
        for name in ("rpm-ostree", "systemctl", "journalctl", "cat", "rpm", "fwupdmgr",
                     "ls", "matchpathcon", "ras-mc-ctl", "mokutil", "uname", "stat",
                     "selinuxenabled", "restorecon", "id"):
            path = self.bin / name
            path.write_text(MOCK)
            path.chmod(0o755)

    def calls(self):
        return [json.loads(line) for line in self.trace.read_text().splitlines()] if self.trace.exists() else []

    def health(self, *args, cwd=None):
        result = subprocess.run(["/bin/bash", str(HEALTH), *args], env=self.env, cwd=cwd,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_identity_versions_labels_and_no_mutation(self):
        output = self.health()
        for expected in ("booted-v1", "staged-v2", "sha256:abc", "sha256:def", "ostree-checksum (not container digest)",
                         "999.fixture", "broken.service", "HardwareCorrupted", "plymouthd_var_log_t", "disabled", "inactive"):
            self.assertIn(expected, output)
        self.assertNotIn("PRIVATE-MANIFEST-MARKER", output)
        self.assertIn("UNKNOWN (tool unavailable)", output)  # getenforce absent
        self.assertIn("[display truncated]", output)
        self.assertLess(max(map(len, output.splitlines())), 520)
        for command in self.calls():
            if command[0] == "systemctl":
                self.assertIn(command[1], ("is-enabled", "is-active", "--failed", "show", "--user"))
                if command[1] == "--user":
                    self.assertTrue(set(command[2:]) & {"list-units", "show"})
                    self.assertFalse({"start", "stop", "restart", "reset-failed", "enable", "disable", "kill"} & set(command))
            self.assertNotIn(command[0], ("restorecon", "selinuxenabled"))
            self.assertNotIn("refresh", command)
            if command[0] == "fwupdmgr":
                self.assertEqual(command, ["fwupdmgr", "--version"])
            if command[0] == "rpm":
                self.assertEqual(command, ["rpm", "-q", "kernel-core", "nvidia-driver", "kmod-nvidia", "linux-firmware", "microcode_ctl"])
        journals = [c for c in self.calls() if c[0] == "journalctl"]
        self.assertTrue(journals)
        # The Update pipeline block adds exactly one more bounded read: the previous boot's finalize unit.
        finalize = ["journalctl", "-b", "-1", "-u", "ostree-finalize-staged.service", "-o", "cat", "--no-pager", "-n", "50"]
        self.assertTrue(all(c == finalize or ("-b" in c and "-n" in c and (("-k" in c and any(x.startswith("--grep=") for x in c)) or ("-u" in c and "rasdaemon.service" in c))) for c in journals))

    def test_modules_resolve_from_the_standard_library_not_the_working_directory(self):
        work = self.base / "work"
        work.mkdir()
        marker = self.base / "local-module-loaded"
        (work / "json.py").write_text("open(%r, 'w').close()\nraise SystemExit(1)\n" % str(marker))
        output = self.health(cwd=work)
        self.assertFalse(marker.exists(), "a module was imported from the working directory")
        self.assertIn("booted-v1", output)
        self.assertIn("staged-v2", output)

    def health_with_ebpf_check(self, body, uid):
        """Run a copy of the script whose runtime-check path is a fixture (the shipped path is fixed)."""
        check = self.base / "ebpf-check"
        check.write_text("#!/usr/bin/python3\nimport sys\n" + body)
        check.chmod(0o755)
        script = self.base / "health"
        script.write_text(HEALTH.read_text().replace("/usr/libexec/bazzite-tower-opensnitch-ebpf-check", str(check)))
        self.env["MOCK_ID"] = uid
        result = subprocess.run(["/bin/bash", str(script)], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_ebpf_runtime_is_unknown_without_root_and_never_run(self):
        output = self.health()
        self.assertIn("OpenSnitch eBPF runtime", output)
        self.assertIn("UNKNOWN (needs root; run /usr/libexec/bazzite-tower-opensnitch-ebpf-check --runtime as root)", output)

    def health_with_marker(self, content, uid):
        """Run a copy of the script whose firewall marker path is a fixture."""
        marker = self.base / "firewall-daemon"
        if content is not None:
            marker.write_text(content)
        script = self.base / "health-marker"
        script.write_text(HEALTH.read_text().replace("/usr/share/bazzite-tower/firewall-daemon", str(marker)))
        self.env["MOCK_ID"] = uid
        result = subprocess.run(["/bin/bash", str(script)], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_ebpf_runtime_is_not_applicable_in_the_none_profile(self):
        for uid in ("0", "1000"):
            output = self.health_with_marker("none\n", uid)
            self.assertIn("OpenSnitch eBPF runtime: N/A (OpenSnitch is not installed)", output)
            self.assertNotIn("UNKNOWN (needs root; run", output)
        footer = self.health_with_marker("none\n", "1000")
        self.assertIn("Not running as root: RAS, LUKS version and TPM2 keyslot show UNKNOWN", footer)
        self.assertNotIn("Not running as root: RAS, OpenSnitch eBPF runtime", footer)

    def test_ebpf_runtime_is_unchanged_for_opensnitch_or_a_missing_marker(self):
        for content in ("opensnitch\n", None):
            output = self.health_with_marker(content, "1000")
            self.assertIn("UNKNOWN (needs root; run", output)
            self.assertNotIn("N/A (OpenSnitch", output)
            self.assertIn("Not running as root: RAS, OpenSnitch eBPF runtime, LUKS version", output)

    def test_ebpf_runtime_shows_only_the_result_line_as_root(self):
        for verdict, status in (("PASS", 0), ("WARN", 0), ("FAIL", 1)):
            with self.subTest(verdict=verdict):
                output = self.health_with_ebpf_check(
                    "print('detail line that must not be shown')\nprint('RESULT: %s: fixture reason')\nsys.exit(%d)\n" % (verdict, status), "0")
                self.assertIn("    RESULT: %s: fixture reason" % verdict, output)
                self.assertNotIn("detail line that must not be shown", output)

    def test_ebpf_runtime_hang_is_unknown_at_the_timeout(self):
        output = self.health_with_ebpf_check("import time\ntime.sleep(60)\n", "0")
        self.assertIn("UNKNOWN (no RESULT line; status=124)", output)

    def test_ebpf_runtime_without_a_result_line_is_unknown(self):
        output = self.health_with_ebpf_check("print('garbage')\nsys.exit(3)\n", "0")
        self.assertIn("UNKNOWN (no RESULT line; status=3)", output)

    def test_permission_denial_even_with_zero_journal_status(self):
        self.env.update(IDENTITY="denied", JOURNAL="denied")
        output = self.health()
        self.assertIn("UNKNOWN (rpm-ostree status failed or denied)", output)
        self.assertIn("UNKNOWN (probe failed, denied, timed out or truncated; status=0)", output)

    def test_invalid_identity(self):
        self.env["IDENTITY"] = "invalid"
        self.assertIn("UNKNOWN (unrecognized rpm-ostree status)", self.health())

    def test_buffered_excess_bytes_marked_despite_zero_writer_exit(self):
        self.env["BUFFERED_EXCESS"] = "1"
        output = self.health()
        section = output.split("  Running kernel:", 1)[1].split("  Loaded NVIDIA", 1)[0]
        self.assertIn("UNKNOWN (probe failed, denied, timed out or truncated; status=0)", section)
        self.assertIn("[display truncated] (byte limit)", section)

    def test_long_line_clipping_is_explicit(self):
        self.env["LONG_LINE"] = "1"
        output = self.health()
        section = output.split("  Running kernel:", 1)[1].split("  Loaded NVIDIA", 1)[0]
        self.assertIn("[display truncated]", section)
        self.assertNotIn("y" * 241, section)

    def test_oversized_identity_is_unknown_and_not_echoed(self):
        self.env["IDENTITY"] = "huge"
        output = self.health()
        self.assertIn("Booted/staged image: UNKNOWN", output)
        self.assertLess(len(output), 16000)

    def test_kvmfr_probes_removed_and_local_contexts_unread(self):
        fixture = self.base / "file_contexts.local"
        fixture.write_text("/dev/kvmfr0    system_u:object_r:svirt_tmpfs_t:s0\n/private SECRET-MAPPING\n")
        copy = self.base / "health"
        copy.write_text(HEALTH.read_text().replace("/etc/selinux/targeted/contexts/files/file_contexts.local", str(fixture)))
        result = subprocess.run(["/bin/bash", str(copy)], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertNotIn("kvmfr", result.stdout)
        self.assertNotIn("SECRET-MAPPING", result.stdout)
        self.assertNotIn("svirt_tmpfs_t", result.stdout)
        self.assertIn("Local configuration path", result.stdout)

    NOTICE = "Not running as root"

    def test_nonroot_prints_one_actionable_notice_and_skips_ras(self):
        output = self.health("--diagnostics")
        notices = [l for l in output.splitlines() if l.startswith(self.NOTICE)]
        self.assertEqual(len(notices), 1)
        notice = notices[0]
        self.assertIn("ujust tower-health", notice)
        self.assertIn("UNKNOWN", notice)
        self.assertLess(output.index(self.NOTICE), output.index("Deployment and running versions"))
        for tool in (["ras-mc-ctl", "--summary"], ["ras-mc-ctl", "--errors"]):
            self.assertNotIn(tool, self.calls())
        for label in ("RAS recorded summary", "Decoded recorded RAS errors"):
            line = output.splitlines().index(next(l for l in output.splitlines() if label in l))
            verdict = output.splitlines()[line + 1].strip()
            self.assertTrue(verdict.startswith("UNKNOWN (needs root"), verdict)
            self.assertNotIn("PASS", verdict)
        self.assertNotIn("Corrected error fixture", output)

    def test_root_has_no_notice_and_runs_ras_probes(self):
        self.env["MOCK_ID"] = "0"
        output = self.health("--diagnostics")
        self.assertNotIn(self.NOTICE, output)
        self.assertNotIn("needs root; see", output)
        self.assertIn(["ras-mc-ctl", "--summary"], self.calls())
        self.assertIn(["ras-mc-ctl", "--errors"], self.calls())
        self.assertIn("Corrected error fixture", output)

    def test_explicit_diagnostics_are_bounded(self):
        self.assertNotIn("Decoded recorded RAS errors", self.health())
        self.assertIn("Decoded recorded RAS errors", self.health("--diagnostics"))
        self.assertNotIn(["ras-mc-ctl", "--errors"], self.calls())  # non-root: skipped, see nonroot tests
        self.trace.unlink()
        self.env["MOCK_ID"] = "0"
        self.assertIn("Decoded recorded RAS errors", self.health("--diagnostics"))
        self.assertIn(["ras-mc-ctl", "--errors"], self.calls())
        result = subprocess.run(["/bin/bash", str(HEALTH), "--unknown"], env=self.env, capture_output=True)
        self.assertEqual(result.returncode, 2)

    def user_section(self, units=None, uid="1000", **env):
        self.env.update(MOCK_ID=uid, USER_UNITS=json.dumps(units or []), **env)
        output = self.health()
        # a report must never change a user unit, including once units are listed
        for call in self.calls():
            if call[:2] == ["systemctl", "--user"]:
                self.assertTrue(set(call[2:]) & {"list-units", "show"}, call)
                self.assertFalse({"start", "stop", "restart", "reset-failed", "enable", "disable", "kill"} & set(call), call)
        return output.split("  User services (", 1)[1].split("\n", 1)[1].split("\n\n", 1)[0]

    def test_user_services_clean(self):
        section = self.user_section([["a.service", "active", "running", 0], ["b.service", "inactive", "dead", 3]])
        self.assertIn("none: 2 user services checked", section)
        self.assertNotIn("PROBLEM", section)

    def test_user_services_failed_unit(self):
        section = self.user_section([["bad.service", "failed", "failed", 2], ["ok.service", "active", "running", 0]])
        self.assertIn("PROBLEM bad.service: NRestarts=2 state=failed/failed (failed)", section)
        self.assertNotIn("ok.service", section)

    def test_user_services_restart_loop_is_flagged_though_not_failed(self):
        section = self.user_section([["loop.service", "activating", "auto-restart", 143355]])
        self.assertIn("PROBLEM loop.service: NRestarts=143355 state=activating/auto-restart (restart loop)", section)
        section = self.user_section([["on-failure.service", "active", "running", 143000]])
        self.assertIn("NRestarts=143000", section)

    def test_user_services_restart_threshold_boundary(self):
        section = self.user_section([["edge.service", "active", "running", 20]])
        self.assertNotIn("PROBLEM", section)
        section = self.user_section([["edge.service", "active", "running", 21]])
        self.assertIn("PROBLEM edge.service: NRestarts=21", section)

    def test_user_services_output_is_bounded(self):
        section = self.user_section([["u%d.service" % i, "failed", "failed", 0] for i in range(15)])
        self.assertEqual(section.count("PROBLEM"), 10)
        self.assertIn("[5 more not shown]", section)

    def test_user_manager_unreachable_is_unknown(self):
        section = self.user_section([], USER_MGR="down")
        self.assertIn("UNKNOWN (user manager unreachable)", section)
        self.assertNotIn("none", section)

    def test_user_services_never_leak_unit_contents(self):
        output = self.user_section([["loop.service", "activating", "auto-restart", 99]])
        self.assertNotIn("LEAK_ENV_MARKER", output)
        self.assertNotIn("exec-marker", output)
        shown = self.health()
        self.assertNotIn("exec-marker", shown)

    def test_user_manager_addressed_via_machine_when_root(self):
        self.user_section([["a.service", "active", "running", 0]], uid="0", SUDO_USER="alice")
        users = [c for c in self.calls() if c[:2] == ["systemctl", "--user"]]
        self.assertTrue(users)
        self.assertTrue(all("--machine=alice@.host" in c for c in users))

    def test_user_services_root_without_invoking_user_is_unknown(self):
        self.env.pop("SUDO_USER", None)
        self.env.pop("PKEXEC_UID", None)
        section = self.user_section([["a.service", "failed", "failed", 0]], uid="0")
        self.assertIn("UNKNOWN (no invoking non-root user", section)
        self.assertFalse([c for c in self.calls() if c[:2] == ["systemctl", "--user"]])

    def user_calls(self):
        return [c for c in self.calls() if c[:2] == ["systemctl", "--user"]]

    def test_user_services_real_names_keep_backslash_and_template_forms(self):
        section = self.user_section([
            [r"app-bazzite\x2dannouncement@autostart.service", "failed", "failed", 0],
            ["app-com.google.Chrome@0123abcd.service", "activating", "auto-restart", 7],
            ["opticfilm-eject-watch.service", "activating", "auto-restart", 950],
            ["atlas-application-capture.service", "failed", "failed", 0]])
        self.assertIn(r"PROBLEM app-bazzite\x2dannouncement@autostart.service: NRestarts=0 state=failed/failed", section)
        self.assertIn("PROBLEM app-com.google.Chrome@0123abcd.service: NRestarts=7 state=activating/auto-restart", section)
        self.assertIn("PROBLEM opticfilm-eject-watch.service: NRestarts=950 state=activating/auto-restart (restart loop)", section)
        self.assertIn("PROBLEM atlas-application-capture.service: NRestarts=0 state=failed/failed (failed)", section)
        show = [c for c in self.user_calls() if "show" in c][0]
        self.assertEqual(show[show.index("--") + 1:][0], r"app-bazzite\x2dannouncement@autostart.service")

    def test_user_services_without_nrestarts_still_flags_failed_and_loop(self):
        section = self.user_section([["f.service", "failed", "failed", None], ["l.service", "activating", "auto-restart", None],
                                     ["ok.service", "active", "running", None]])
        self.assertIn("PROBLEM f.service: NRestarts=0", section)
        self.assertIn("PROBLEM l.service: NRestarts=0 state=activating/auto-restart", section)
        self.assertNotIn("ok.service", section)

    def test_user_services_zero_units_loaded(self):
        self.assertIn("none (0 user services loaded)", self.user_section([]))

    def test_user_services_unparseable_show_is_unknown(self):
        section = self.user_section([["a.service", "active", "running", 0]], USER_SHOW="garbage")
        self.assertIn("UNKNOWN (user manager returned no parseable unit state)", section)
        self.assertNotIn("none:", section)

    def test_user_services_show_failure_is_unknown(self):
        section = self.user_section([["a.service", "active", "running", 0]], USER_SHOW="fail")
        self.assertIn("UNKNOWN (user manager unreachable)", section)
        self.assertNotIn("none", section)

    def test_user_services_list_beyond_cap_is_never_clean(self):
        units = [["u%d.service" % i, "active", "running", 0] for i in range(301)]
        section = self.user_section(units)
        self.assertIn("UNKNOWN (only the first 300 of 301 user services checked)", section)
        self.assertNotIn("none:", section)
        show = [c for c in self.user_calls() if "show" in c][0]
        self.assertEqual(len(show[show.index("--") + 1:]), 300)

    def test_user_services_exactly_at_cap_is_clean(self):
        section = self.user_section([["u%d.service" % i, "active", "running", 0] for i in range(300)])
        self.assertIn("none: 300 user services checked", section)

    def test_user_manager_addressed_via_pkexec_uid(self):
        self.env.pop("SUDO_USER", None)
        self.user_section([["a.service", "active", "running", 0]], uid="0", PKEXEC_UID="1000", MOCK_USER="bob")
        users = self.user_calls()
        self.assertTrue(users)
        self.assertTrue(all("--machine=bob@.host" in c for c in users))

    def test_user_services_rejected_sudo_user_is_unknown_without_systemctl(self):
        for bad in ("root", "a;b", "-x", "$(id)"):
            with self.subTest(user=bad):
                self.trace.unlink(missing_ok=True)
                section = self.user_section([["a.service", "failed", "failed", 0]], uid="0", SUDO_USER=bad)
                self.assertIn("UNKNOWN (no invoking non-root user", section)
                self.assertEqual(self.user_calls(), [])

    def kernel_probe(self, **env):
        """The body of one generic probe, fed by the uname stub."""
        self.env.update(env)
        return self.health().split("  Running kernel:\n", 1)[1].split("  Loaded NVIDIA", 1)[0]

    def test_every_denial_phrase_is_unknown_even_with_status_zero(self):
        for phrase in ("Permission denied", "permission denied", "Access denied", "Operation not permitted",
                       "You are not seeing messages", "No journal files were found"):
            with self.subTest(phrase=phrase):
                section = self.kernel_probe(UNAME_OUT=phrase + "\n")
                self.assertIn("UNKNOWN (probe failed, denied, timed out or truncated; status=0)", section)

    def test_a_failed_probe_is_unknown_whatever_it_printed(self):
        section = self.kernel_probe(UNAME_OUT="plausible\n", UNAME_RC="3")
        self.assertIn("UNKNOWN (probe failed, denied, timed out or truncated; status=3)", section)

    def test_a_hung_probe_is_cut_off(self):
        self.assertIn("status=124", self.kernel_probe(UNAME_SLEEP="1"))

    def test_an_empty_probe_says_so(self):
        self.assertIn("no entries returned (successful query)", self.kernel_probe(UNAME_OUT=""))

    def test_probe_output_is_stripped_of_control_characters(self):
        section = self.kernel_probe(UNAME_OUT="a\x1b[31mred\x07\x7f\n")
        self.assertIn("a[31mred", section)
        for char in ("\x1b", "\x07", "\x7f"):
            self.assertNotIn(char, section)

    def test_probe_output_stops_at_twenty_lines(self):
        section = self.kernel_probe(UNAME_OUT="".join("row%02d\n" % i for i in range(40)))
        self.assertIn("row19", section)
        self.assertNotIn("row20", section)
        self.assertIn("[display truncated]", section)

    def test_unrecognized_unit_states_are_unknown(self):
        self.env.update(UNIT_ENABLED="Failed to connect to bus", UNIT_ACTIVE="maintenance?")
        line = next(l for l in self.health().splitlines() if l.startswith("  docker.socket "))
        self.assertEqual(line.split(), ["docker.socket", "enabled=UNKNOWN", "active=UNKNOWN"])

    def test_two_booted_deployments_are_not_guessed_between(self):
        self.env["IDENTITY"] = "two-booted"
        output = self.health()
        self.assertIn("UNKNOWN (unrecognized rpm-ostree status)", output)
        self.assertNotIn("version=one", output)

    def test_no_booted_deployment_is_unknown_not_none(self):
        self.env["IDENTITY"] = "none-booted"
        output = self.health()
        self.assertIn("booted: UNKNOWN (not reported)", output)
        self.assertIn("staged: none reported", output)

    def test_identity_fields_are_printable_and_bounded(self):
        self.env["IDENTITY"] = "dirty"
        output = self.health()
        self.assertIn("version=v[2J", output)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("z" * 401, output)

    def test_ebpf_result_line_is_sanitised_and_bounded(self):
        output = self.health_with_ebpf_check("print('RESULT: FAIL: \\x1b[31m' + 'q' * 500)\n", "0")
        line = next(l for l in output.splitlines() if "RESULT:" in l)
        self.assertNotIn("\x1b", output)
        self.assertEqual(len(line), 4 + 240)

    def test_an_unrecognized_marker_does_not_hide_the_ebpf_check(self):
        output = self.health_with_marker("something-else\n", "1000")
        self.assertIn("UNKNOWN (needs root; run", output)
        self.assertNotIn("N/A (OpenSnitch", output)

    def test_an_unreadable_uid_is_not_root(self):
        self.env["MOCK_ID"] = "unreadable"
        output = self.health("--diagnostics")
        self.assertIn(self.NOTICE, output)
        self.assertNotIn(["ras-mc-ctl", "--summary"], self.calls())

    def test_extra_arguments_are_refused(self):
        result = subprocess.run(["/bin/bash", str(HEALTH), "--diagnostics", "extra"], env=self.env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_unit_ids_are_sanitised(self):
        section = self.user_section([["a.service", "failed", "failed", 0]], REPORTED_ID="a\x1b]0;x\x07.service")
        self.assertIn("PROBLEM a??0?x?.service:", section)
        self.assertNotIn("\x1b", section)

    def test_user_manager_hang_is_reported_as_a_timeout(self):
        self.assertIn("UNKNOWN (user manager timed out)", self.user_section([], USER_MGR="hang"))

    def test_labels_are_read_without_listing_contents(self):
        self.health()
        self.assertIn(["ls", "-Zd", "--", "/var/log/boot.log"], self.calls())
        self.assertEqual([c[1] for c in self.calls() if c[0] == "ls"], ["-Zd"])

    def test_local_configuration_path_is_unknown_when_the_parent_is_missing(self):
        parent = self.base / "etc"
        script = self.base / "health-path"
        script.write_text(HEALTH.read_text().replace("path=/etc/systemd/system/logrotate.service.d",
                                                     "path=" + str(parent / "logrotate.service.d")))
        def run():
            return subprocess.run(["/bin/bash", str(script)], env=self.env, capture_output=True, text=True, timeout=20).stdout
        self.assertIn("Local configuration path UNKNOWN (parent inaccessible/missing)", run())
        parent.mkdir()
        self.assertIn("Local configuration path absent", run())
        (parent / "logrotate.service.d").mkdir()
        self.assertIn("Local configuration path present", run())

    def test_the_recipe_quotes_the_mode_it_passes_on(self):
        lines = [line.strip() for line in RECIPES.read_text().splitlines()
                 if "/usr/libexec/bazzite-tower-health" in line]
        self.assertEqual(lines, ["@/usr/libexec/bazzite-tower-health {{ quote(mode) }}"])

    def repair(self):
        # Rewrite fixed absolute paths in a throwaway COPY. Production helper has
        # no path/environment override; none of these tests touches /var/log.
        text = REPAIR.read_text()
        text = re.sub(r"/var/log/boot\.log|/var/log|/var", lambda m: str(self.base / "fs") + m[0], text)
        helper = self.base / "repair"
        helper.write_text(text)
        return subprocess.run(["/bin/bash", str(helper)], env=self.env, capture_output=True, text=True, timeout=10)

    def target(self):
        target = self.base / "fs/var/log/boot.log"
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def test_repair_only_existing_regular_single_link(self):
        target = self.target()
        self.assertEqual(self.repair().returncode, 0)  # absent: no file created
        self.assertFalse(target.exists())
        target.write_text("unchanged")
        self.assertEqual(self.repair().returncode, 0)
        self.assertIn(["restorecon", "--", str(target)], self.calls())
        self.assertEqual(target.read_text(), "unchanged")

    def test_repair_refuses_aliases_nonregular_and_nonroot(self):
        target = self.target()
        target.symlink_to(self.base / "missing")
        self.assertNotEqual(self.repair().returncode, 0)
        target.unlink()
        target.mkdir()
        self.assertNotEqual(self.repair().returncode, 0)
        target.rmdir()
        target.write_text("unchanged")
        os.link(target, self.base / "alias")
        self.assertNotEqual(self.repair().returncode, 0)
        (self.base / "alias").unlink()
        self.env["MOCK_UID"] = "1000"
        self.assertNotEqual(self.repair().returncode, 0)
        self.assertFalse(any(c[0] == "restorecon" for c in self.calls()))

    def test_repair_skips_disabled_selinux(self):
        self.target().write_text("unchanged")
        self.env["SELINUX_RC"] = "1"
        self.assertEqual(self.repair().returncode, 0)
        self.assertFalse(any(c[0] == "restorecon" for c in self.calls()))

    def test_repair_refuses_symlink_parent(self):
        log = self.base / "fs/var/log"
        log.parent.mkdir(parents=True)
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "boot.log").write_text("unchanged")
        log.symlink_to(elsewhere)
        self.assertNotEqual(self.repair().returncode, 0)
        self.assertFalse(any(c[0] == "restorecon" for c in self.calls()))

    def test_repair_unknown_selinux_or_missing_tools_fails(self):
        self.target().write_text("unchanged")
        self.env["SELINUX_RC"] = "2"
        self.assertNotEqual(self.repair().returncode, 0)
        (self.bin / "restorecon").unlink()
        self.assertNotEqual(self.repair().returncode, 0)
        self.assertFalse(any(c[0] == "restorecon" for c in self.calls()))

    def test_dropin_preserves_vendor_start_and_conditions(self):
        dropin = ROOT / "system_files/usr/lib/systemd/system/logrotate.service.d/20-boot-log-label.conf"
        lines = [line for line in dropin.read_text().splitlines() if line and not line.startswith("#")]
        self.assertEqual(lines, ["[Service]", "ExecStartPre=/usr/libexec/bazzite-tower-boot-log-label"])
        self.assertNotIn("-R", [c for c in REPAIR.read_text().splitlines() if c.startswith("exec ")][0])
        result = subprocess.run(["/bin/bash", str(REPAIR), "/tmp/arbitrary"], env=self.env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
