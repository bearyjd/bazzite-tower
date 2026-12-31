#!/usr/bin/env python3
"""Behavioral fixtures for fixed-path runtime checks and operator transactions."""
import copy
import contextlib
import io
import importlib.util
import importlib.machinery
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
LIBEXEC = REPO/"system_files/usr/libexec"


def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, str(path)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = load("common_test", LIBEXEC/"bazzite-tower-snitchwatch-common.py")
migration = load("migration_test", LIBEXEC/"bazzite-tower-snitchwatch-migrate")
migration.common = common
readiness = load("readiness_test", LIBEXEC/"bazzite-tower-snitchwatch-readiness")
readiness.common = common
BASE_GLOBAL_CONTENT = '[Context]\nfilesystems=xdg-config/gtk-3.0:ro;xdg-config/gtk-4.0:ro;xdg-config/MangoHud:create;xdg-config/vkBasalt:create;\n'
REAL_READLINK = os.readlink
VENDOR_CONTENT = '# This file is part of the systemd package.\n# See https://fedoraproject.org/wiki/Changes/Shorter_Shutdown_Timer.\n#\n# To facilitate debugging when a service fails to stop cleanly,\n# TimeoutStopFailureMode=abort is set to "crash" services that fail to stop in\n# the time allotted. This will cause the service to be terminated with SIGABRT\n# and a coredump to be generated.\n#\n# To undo this configuration change, create a mask file:\n#   sudo mkdir -p /etc/systemd/system/service.d\n#   sudo ln -sv /dev/null /etc/systemd/system/service.d/10-timeout-abort.conf\n\n[Service]\nTimeoutStopFailureMode=abort\n'


ZERO_FD = ("FAIL", "silent /proc fallback: ProcMonitorMethod is ebpf but pid 501 holds no anon_inode:bpf_link fd; eBPF did not load, check /var/log/opensnitchd.log and the module manifest", 1)
EXPLICIT_FALLBACK = ("FAIL", "silent /proc fallback: the daemon logged 'error starting ebpf monitor method' since @1 (0 anon_inode:bpf_link fds); check the module build", 1)
PASS_RUNTIME = ("PASS", "fixture: daemon holds eBPF programs", 0)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class Fixture(common.Context):
    def __init__(self, root):
        super().__init__(root, self.run)
        self.commands = []
        self.uid, self.gid, self.ui_gid = 731, 732, 884
        self.owners = {}
        self.fail_start = None
        self.drift_on_start = False
        self.tcp = ""
        self.unix = ""
        self.global_legacy = "masked"
        self.daemon_proof_failure = False
        self.daemon_version = "1.9.0"
        self.daemon_process_path = common.DAEMON
        self.socket_types = {}
        self.ebpf_runtime = ("PASS", "fixture: daemon holds eBPF programs", 0)
        self.ebpf_script = []
        self.ebpf_hang = False
        self.states = {unit: dict(enabled="enabled" if unit in common.SOCKETS or unit == "opensnitch.service" else "static", active="active" if unit in common.SOCKETS or unit == "opensnitch.service" else "inactive") for unit in common.UNITS}
        self.properties = {
            common.SERVICE: dict(User="snitchwatch", Group="snitchwatch", NoNewPrivileges="yes", CapabilityBoundingSet="", AmbientCapabilities="",
                ProtectSystem="strict", ProtectHome="yes", PrivateTmp="yes", PrivateDevices="yes", ProtectKernelTunables="yes",
                ProtectKernelModules="yes", ProtectControlGroups="yes", ReadWritePaths="/run/snitchwatch-auth", StateDirectory="snitchwatch",
                StateDirectoryMode="0700", SupplementaryGroups="", EnvironmentFiles="", RootDirectory="", RootImage="", BindPaths="", BindReadOnlyPaths="",
                FragmentPath="/usr/lib/systemd/system/"+common.SERVICE, DropInPaths="", ExecStartPre="", ExecStartPost="", ExecStop="", ExecStopPost="", ExecCondition="",
                ExecStart="{ path=/usr/bin/snitchwatch-bridge-cli ; argv[]=/usr/bin/snitchwatch-bridge-cli ; ignore_errors=no ; }",
                Environment="SNITCHWATCH_SYSTEM_BRIDGE=1 SNITCHWATCH_WS_SOCKET=/run/snitchwatch/bridge.sock SNITCHWATCH_WS_TOKEN_PATH=/run/snitchwatch-auth/token HOME=/var/lib/snitchwatch XDG_STATE_HOME=/var/lib",
                TriggeredBy=" ".join(common.SOCKETS), RestrictAddressFamilies="AF_UNIX AF_INET AF_INET6", MainPID="0", NeedDaemonReload="no"),
            "opensnitch.service": dict(MainPID="501", ExecStart="{ path=/usr/bin/opensnitchd ; argv[]=/usr/bin/opensnitchd ; ignore_errors=no ; }", WorkingDirectory="!/run/snitchwatch", Wants=common.SOCKETS[0]+" network.target", After=common.SOCKETS[0]+" network.target", Requires="", Requisite="", BindsTo="", PartOf="", NeedDaemonReload="no",
                FragmentPath="/usr/lib/systemd/system/opensnitch.service", DropInPaths=common.DAEMON_DROPIN)}
        for unit, path, group, mode in ((common.SOCKETS[0], "/run/snitchwatch/opensnitchd.sock", "root", "0600"), (common.SOCKETS[1], "/run/snitchwatch/bridge.sock", "snitchwatch-ui", "0660")):
            self.properties[unit] = dict(Listen=path+" (Stream)", SocketUser="root", SocketGroup=group, SocketMode=mode, Accept="no", Triggers=common.SERVICE, FragmentPath="/usr/lib/systemd/system/"+unit, DropInPaths="", NeedDaemonReload="no")
        self.write(common.PROFILE, "system\n")
        self.write(common.BINARY, "reviewed released bridge executable\n", 0o755)
        mandatory = [common.BINARY, common.REFERENCE, "/usr/lib/sysusers.d/snitchwatch.conf", "/usr/lib/tmpfiles.d/snitchwatch.conf", common.DAEMON_DROPIN, common.FETCH_RULE, common.OS_UPDATE_RULE, common.DNS_RULE]
        mandatory += ["/usr/lib/systemd/system/"+unit for unit in (common.SERVICE, *common.SOCKETS)]
        for name in mandatory:
            if name != common.BINARY:
                self.write(name, "installed reviewed asset\n")
        legacy_text = (REPO/"system_files/usr/share/bazzite-tower/opensnitchd-default-config.json").read_text()
        self.write(common.LEGACY_REFERENCE, legacy_text)
        system = json.loads(legacy_text);system["Server"]["Address"] = "unix:opensnitchd.sock";system["DefaultAction"] = "allow"
        self.write(common.REFERENCE, json.dumps(system, indent=4)+"\n")
        self.write(common.CONFIG, legacy_text)
        self.write(common.PINS, json.dumps(dict(sourceCommit="d09defc8ea3d55b335c746248a4d90743ae014e3", submoduleCommit="a1353848ba1b660320e90cefea782c3fba272c00", bridgeVersion="0.1.1")))
        mandatory.extend((common.PINS, common.LEGACY_REFERENCE))
        self.refresh_manifest(mandatory)
        self.write(common.DAEMON, "reviewed patched GPL daemon executable\n", 0o755)
        self.write(common.DAEMON_CANDIDATE, self.path(common.DAEMON).read_text(), 0o755)
        self.write(common.DAEMON_PATCH, "reviewed14file repair patch\n")
        self.daemon_manifest = dict(schemaVersion=1, profile="system", source=dict(commit=self.manifest["source"]["submoduleCommit"]),
            binary=dict(path=common.DAEMON, candidatePath=common.DAEMON_CANDIDATE, sha256=common.digest(self.path(common.DAEMON)), version="1.9.0"),
            patch=dict(path=common.DAEMON_PATCH, sha256=common.digest(self.path(common.DAEMON_PATCH))))
        self.write(common.DAEMON_MANIFEST, json.dumps(self.daemon_manifest))
        self.daemon_proof = dict(profile="system", sourceCommit=self.daemon_manifest["source"]["commit"], patchSha256=self.daemon_manifest["patch"]["sha256"],
            binaryPath=common.DAEMON, binarySha256=self.daemon_manifest["binary"]["sha256"], installedBinaryChecked=True, verifiedFiles=8)
        self.path("/proc").mkdir()
        proc = self.path("/proc/501");proc.mkdir();(proc/"exe").symlink_to("../../usr/bin/opensnitchd")
        (proc/"cmdline").write_bytes(common.DAEMON.encode()+b"\0")
        (proc/"status").write_text("Uid:\t0\t0\t0\t0\n")
        self.path("/var/home/gate").mkdir(parents=True)
        self.path("/run/snitchwatch").mkdir(parents=True);self.path("/run/snitchwatch").chmod(0o711)
        self.path("/run/snitchwatch-auth").mkdir();self.path("/run/snitchwatch-auth").chmod(0o2750)
        self.owners["/run/snitchwatch-auth"] = (self.uid, self.ui_gid)
        self.write("/run/snitchwatch-auth/token", "never logged secret\n", 0o640)
        self.owners["/run/snitchwatch-auth/token"] = (self.uid, self.ui_gid)
        for name, group, mode in (("opensnitchd.sock", 0, 0o600), ("bridge.sock", self.ui_gid, 0o660)):
            path = "/run/snitchwatch/"+name
            self.write(path, "mock socket metadata\n", mode)
            self.socket_types[path] = stat.S_IFSOCK
            self.owners[path] = (0, group)

    def close(self):
        pass

    def write(self, name, text, mode=0o644):
        path = self.path(name);path.parent.mkdir(parents=True, exist_ok=True);path.write_text(text);path.chmod(mode)
        return path

    def refresh_manifest(self, files=None):
        if files is None:
            files = self.manifest["files"]
        self.manifest = dict(schemaVersion=1, profile="system", source=dict(commit="d09defc8ea3d55b335c746248a4d90743ae014e3", submoduleCommit="a1353848ba1b660320e90cefea782c3fba272c00"),
            binary=dict(path=common.BINARY, sha256=common.digest(self.path(common.BINARY)), version="0.1.1"), files={path:common.digest(self.path(path)) for path in files},
            flatpak=dict(appId=common.APP, profile="system", sourceCommit="d09defc8ea3d55b335c746248a4d90743ae014e3", runtimeRef="org.kde.Platform/x86_64/6.9", manifestSha256="a"*64))
        self.write(common.MANIFEST, json.dumps(self.manifest))

    def stat(self, name):
        info = super().stat(name)
        uid, gid = self.owners.get(name, (0, 0))
        mode = stat.S_IMODE(info.st_mode)|self.socket_types[name] if name in self.socket_types else info.st_mode
        return SimpleNamespace(st_mode=mode, st_uid=uid, st_gid=gid)

    def bridge(self, active):
        self.states[common.SERVICE]["active"] = "active" if active else "inactive"
        self.properties[common.SERVICE]["MainPID"] = "420" if active else "0"
        proc = self.path("/proc/420")
        if active and not proc.exists():
            proc.mkdir();(proc/"exe").symlink_to("../../usr/bin/snitchwatch-bridge-cli");(proc/"cmdline").write_bytes(common.BINARY.encode()+b"\0")
        if active:
            (proc/"status").write_text(f"Uid:\t{self.uid}\t{self.uid}\t{self.uid}\t{self.uid}\nGid:\t{self.gid}\t{self.gid}\t{self.gid}\t{self.gid}\nGroups:\t{self.gid}\nCapEff:\t0000000000000000\nNoNewPrivs:\t1\n")
        elif proc.exists():
            (proc/"exe").unlink();(proc/"cmdline").unlink();(proc/"status").unlink();proc.rmdir()

    def link(self, path, *args, **kwargs):
        if Path(path) == self.path("/proc/501/exe"):
            return self.daemon_process_path
        if Path(path) == self.path("/proc/420/exe"):
            return common.BINARY
        return REAL_READLINK(path, *args, **kwargs)

    def system_config(self):
        self.write(common.CONFIG, self.path(common.REFERENCE).read_text());self.bridge(True)

    def flatpak(self, metadata=None):
        text = metadata or """[Application]
name=org.snitchwatch.Snitchwatch
runtime=org.kde.Platform/x86_64/6.9
[Context]
shared=ipc;
sockets=wayland;fallback-x11;
devices=dri;
filesystems=/run/snitchwatch:ro;/run/snitchwatch-auth:ro;xdg-config/snitchwatch:create;xdg-config/kdeglobals:ro;
persistent=.local/share/snitchwatch;.local/state/snitchwatch;
[Environment]
SNITCHWATCH_SYSTEM_BRIDGE=1
[Session Bus Policy]
org.freedesktop.Notifications=talk
org.kde.StatusNotifierWatcher=talk
"""
        return self.write("/var/home/gate/.local/share/flatpak/app/"+common.APP+"/x86_64/master/active/metadata", text)

    def run(self, argv, **_kwargs):
        self.commands.append(argv)
        out = "";code = 0;err = ""
        if argv == [common.BINARY, "--version"]:
            out = getattr(self, "version", "snitchwatch-bridge-cli 0.1.1")+"\n"
        elif argv[:2] == ["python3", "/usr/libexec/snitchwatch/verify-system-manifest.py"]:
            out = "{}\n"
        elif argv == ["python3", "/usr/libexec/snitchwatch/verify-system-daemon.py"]:
            out = json.dumps(self.daemon_proof)+"\n"
            if self.daemon_proof_failure:
                code=1;error="installed daemon provenance mismatch"
        elif argv == [common.EBPF_CHECK, "--runtime"]:
            if self.ebpf_hang:
                raise subprocess.TimeoutExpired(argv, 30)
            verdict, reason, code = self.ebpf_script.pop(0) if self.ebpf_script else self.ebpf_runtime
            out = "ignored detail line\nRESULT: %s: %s\n" % (verdict, reason)
        elif argv == [common.DAEMON, "-version"]:
            out = self.daemon_version+"\n"
        elif argv == ["flatpak", "--installations"]:
            out = "/var/lib/flatpak\n"
        elif argv == ["flatpak", "--version"]:
            out = "Flatpak 1.18.1\n"
        elif argv[:2] == ["getent", "passwd"]:
            service = f"snitchwatch:x:{self.uid}:{self.gid}:Bridge:/var/lib/snitchwatch:/usr/sbin/nologin"
            out = service+"\n" if len(argv)==3 else service+"\nroot:x:0:0:Root:/root:/bin/bash\ngate:x:1000:1000:Gate:/var/home/gate:/bin/bash\n"
        elif argv[:2] == ["getent", "group"]:
            out = f"snitchwatch:x:{self.gid}:\n" if argv[2] == "snitchwatch" else f"snitchwatch-ui:x:{self.ui_gid}:gate\n"
        elif argv[:2] == ["systemctl", "show"]:
            names = argv[-1].split("=",1)[1].split(",")
            out = "".join(name+"="+self.properties[argv[2]][name]+"\n" for name in names
                          if name in self.properties[argv[2]] and ("--all" in argv or self.properties[argv[2]][name] != ""))
        elif argv[:3] == ["systemctl", "--global", "is-enabled"]:
            out = self.global_legacy+"\n";code = 1 if self.global_legacy == "masked" else 0
        elif argv[:2] == ["systemctl", "is-enabled"]:
            out = self.states[argv[2]]["enabled"]+"\n"
        elif argv[:2] == ["systemctl", "is-active"]:
            out = self.states[argv[2]]["active"]+"\n";code = 0 if out.strip()=="active" else 3
        elif argv[:2] in (["systemctl", "start"], ["systemctl", "stop"]):
            action = argv[1]
            if action == "start" and self.fail_start in argv[2:]:
                self.fail_start = None;code = 1;err = "injected activation failure"
                if self.drift_on_start:
                    value = json.loads(self.path(common.CONFIG).read_text());value["DefaultAction"]="deny";self.write(common.CONFIG,json.dumps(value))
            else:
                for unit in argv[2:]:
                    self.states[unit]["active"] = "active" if action=="start" else "inactive"
                    if unit == common.SERVICE:
                        self.bridge(action=="start")
        elif argv[:3] == ["ss", "-H", "-ltnp"]:
            out = self.tcp
        elif argv[:3] == ["ss", "-H", "-lxnp"]:
            out = self.unix
        else:
            raise AssertionError("unexpected command "+repr(argv))
        return subprocess.CompletedProcess(argv, code, out, err)


class OperatorOutput(unittest.TestCase):
    def test_refusals_are_printed_with_control_characters_escaped(self):
        # The copied common module refuses at the first check, before any host access.
        stub = "\n\ndef require(condition, message):\n    raise Refusal('name \\x1b[2K\\r\\x9b end')\n"
        source = (LIBEXEC/"bazzite-tower-snitchwatch-common.py").read_text() + stub
        for helper, args, prefix in (("readiness", [], b"NOT READY: "), ("migrate", ["check"], b"REFUSED: ")):
            with self.subTest(helper=helper), tempfile.TemporaryDirectory() as tmp:
                name = "bazzite-tower-snitchwatch-" + helper
                (Path(tmp)/name).write_text((LIBEXEC/name).read_text())
                (Path(tmp)/"bazzite-tower-snitchwatch-common.py").write_text(source)
                result = subprocess.run([sys.executable, "-I", "-B", str(Path(tmp)/name), *args], capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(result.stderr, prefix + rb"name \x1b[2K\r\x9b end" + b"\n")


class SystemBehavior(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sw-fixture-")
        self.ctx = Fixture(Path(self.temp.name))
        self.link = mock.patch.object(common.os, "readlink", side_effect=self.ctx.link);self.link.start()
        self.chown = mock.patch.object(migration.os, "fchown");self.chown.start()

    def tearDown(self):
        self.chown.stop();self.link.stop();self.ctx.close();self.temp.cleanup()

    def refuse_readiness(self, text):
        with self.assertRaisesRegex(common.Refusal, text):
            common.runtime_readiness(self.ctx)
        self.assertFalse(any(cmd[:2] in (["systemctl","start"], ["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_known_missing_structured_arrays_require_typed_empty_dbus(self):
        for name, signature in common.TYPED_EMPTY_PROPERTIES.items():
            commands = []
            def runner(argv, **kwargs):
                commands.append(argv)
                if argv[0] == "systemctl":
                    output = ""
                elif "GetUnit" in argv:
                    output = json.dumps(dict(type="o", data=["/org/freedesktop/systemd1/unit/bridge"]))
                else:
                    self.assertEqual(argv[-1], name)
                    output = json.dumps(dict(type=signature, data=[]))
                return SimpleNamespace(returncode=0, stderr="", stdout=output)
            with self.subTest(name=name):
                ctx = common.Context(runner=runner)
                self.assertEqual(ctx.props(common.SERVICE, [name]), {name: ""})
                self.assertIn("--all", commands[0])
                self.assertEqual(commands[1][-3:], ["GetUnit", "s", common.SERVICE])
                self.assertIn("--system", commands[2])

    def test_structured_fallback_wrong_type_nonempty_malformed_or_error_refuses(self):
        for name, signature in common.TYPED_EMPTY_PROPERTIES.items():
            for invalid in [dict(type="as", data=[]), dict(type=signature, data=[["/tmp/unsafe"]]),
                            dict(type=signature, data=None), {}, dict(type=signature, data=[], extra=True), "invalid-json", "bus-error"]:
                def runner(argv, **kwargs):
                    if argv[0] == "systemctl":
                        value = ""
                    elif "GetUnit" in argv:
                        value = json.dumps(dict(type="o", data=["/org/freedesktop/systemd1/unit/bridge"]))
                    else:
                        value = invalid if isinstance(invalid, str) else json.dumps(invalid)
                    return SimpleNamespace(returncode=1 if value == "bus-error" else 0, stderr="failed" if value == "bus-error" else "", stdout=value)
                with self.subTest(name=name, invalid=invalid):
                    with self.assertRaises(common.Refusal):
                        common.Context(runner=runner).props(common.SERVICE, [name])

    def test_typed_getunit_invalid_identity_or_error_refuses(self):
        for invalid in [dict(type="s", data=["/org/freedesktop/systemd1/unit/bridge"]), dict(type="o", data="/org/freedesktop/systemd1/unit/bridge"),
                        dict(type="o", data=[]), dict(type="o", data=["/wrong/object"]), dict(type="o", data=["/org/freedesktop/systemd1/unit/a", "/org/freedesktop/systemd1/unit/b"]), "invalid-json", "bus-error"]:
            def runner(argv, **kwargs):
                value = "" if argv[0] == "systemctl" else invalid if isinstance(invalid, str) else json.dumps(invalid)
                return SimpleNamespace(returncode=1 if value == "bus-error" else 0, stderr="failure" if value == "bus-error" else "", stdout=value)
            with self.subTest(invalid=invalid):
                with self.assertRaises(common.Refusal):
                    common.Context(runner=runner).props(common.SERVICE, ["ExecCondition"])

    def test_unknown_missing_property_never_gets_typed_empty_fallback(self):
        commands = []
        def runner(argv, **kwargs):
            commands.append(argv)
            return SimpleNamespace(returncode=0, stderr="", stdout="")
        for unit, names in [(common.SERVICE, ["CapabilityBoundingSet"]), (common.SERVICE, ["ExecStartPre", "User"]), ("unreviewed.service", ["ExecStop"])]:
            with self.subTest(unit=unit, names=names), self.assertRaises(common.Refusal):
                common.Context(runner=runner).props(unit, names)
        self.assertTrue(all(argv[0] == "systemctl" for argv in commands))

    def test_pinned_fedora_vendor_dropin_accepted(self):
        self.ctx.write(common.VENDOR_DROPIN, VENDOR_CONTENT)
        self.assertEqual(common.digest(self.ctx.path(common.VENDOR_DROPIN)), common.VENDOR_DROPIN_SHA256)
        self.ctx.properties[common.SERVICE]["DropInPaths"] = common.VENDOR_DROPIN
        common.unit_contract(self.ctx)

    def test_vendor_dropin_mutable_bytes_owner_symlink_and_extra_paths_refuse(self):
        for fault in ["bytes", "owner", "group", "writable", "symlink", "duplicate", "extra", "different"]:
            with self.subTest(fault=fault):
                path = self.ctx.write(common.VENDOR_DROPIN, VENDOR_CONTENT)
                self.ctx.owners[common.VENDOR_DROPIN] = (0, 0)
                self.ctx.properties[common.SERVICE]["DropInPaths"] = common.VENDOR_DROPIN
                if fault == "bytes": path.write_text(VENDOR_CONTENT+"# changed\n")
                elif fault == "owner": self.ctx.owners[common.VENDOR_DROPIN] = (1000, 0)
                elif fault == "group": self.ctx.owners[common.VENDOR_DROPIN] = (0, 1000)
                elif fault == "writable": path.chmod(0o664)
                elif fault == "symlink":
                    other = self.ctx.write("/tmp/vendor-copy", VENDOR_CONTENT);path.unlink();path.symlink_to(other)
                elif fault == "duplicate": self.ctx.properties[common.SERVICE]["DropInPaths"] += " "+common.VENDOR_DROPIN
                elif fault == "extra": self.ctx.properties[common.SERVICE]["DropInPaths"] += " /etc/systemd/system/service.d/unsafe.conf"
                elif fault == "different": self.ctx.properties[common.SERVICE]["DropInPaths"] = "/usr/lib/systemd/system/service.d/unreviewed.conf"
                with self.assertRaises(common.Refusal): common.unit_contract(self.ctx)
                if path.is_symlink():path.unlink()

    def test_typewide_local_service_overrides_refuse(self):
        # Intent changed 2026-10-07: an empty directory alone is no longer an
        # override (see the empty drop-in tests below); a planted drop-in is.
        for directory in ["/etc/systemd/system/service.d", "/run/systemd/system/service.d", "/usr/local/lib/systemd/system/service.d"]:
            with self.subTest(directory=directory):
                planted = self.ctx.write(directory+"/unsafe.conf", "[Service]\nExecStart=/unsafe\n")
                self.ctx.path(directory).chmod(0o755)  # refuse for the planted drop-in, not a umask-writable directory
                with self.assertRaises(common.Refusal):common.local_conflicts(self.ctx)
                planted.unlink();self.ctx.path(directory).rmdir()

    def test_empty_root_owned_dropin_directory_is_not_an_override(self):
        # systemd loads nothing from an empty drop-in directory. The r3 VM's
        # refusals fixture left /etc/systemd/system/opensnitch.service.d behind
        # and readiness refused it.
        for directory in ["/etc/systemd/system/opensnitch.service.d", "/run/systemd/system/"+common.SERVICE+".d",
                          "/etc/systemd/system/service.d", "/usr/local/lib/systemd/system/service.d"]:
            with self.subTest(directory=directory):
                path = self.ctx.path(directory);path.mkdir(parents=True);path.chmod(0o755)
                try: common.local_conflicts(self.ctx)
                finally: path.rmdir()
        self.ctx.system_config();self.ctx.flatpak()
        self.ctx.path("/etc/systemd/system/opensnitch.service.d").mkdir(parents=True, mode=0o755)
        self.assertEqual(common.runtime_readiness(self.ctx)["defaultAction"], "allow")

    def test_empty_dropin_directory_under_a_home_still_refuses(self):
        # The user owns the parent, so ownership of the empty directory proves
        # nothing: they can replace it with one holding an override.
        path = self.ctx.path("/var/home/gate/.config/systemd/user/snitchwatch-bridge.service.d")
        path.mkdir(parents=True);path.chmod(0o755)
        with self.assertRaisesRegex(common.Refusal, "local unit override"):common.local_conflicts(self.ctx)

    def test_units_changed_on_disk_since_load_refuse(self):
        # A loaded drop-in deleted (or a new one added anywhere) without a
        # daemon-reload leaves systemd running a configuration nobody reviewed.
        self.ctx.system_config();self.ctx.flatpak()
        for unit in common.UNITS:
            with self.subTest(unit=unit):
                self.ctx.properties[unit]["NeedDaemonReload"] = "yes"
                try: self.refuse_readiness("daemon-reload")
                finally: self.ctx.properties[unit]["NeedDaemonReload"] = "no"

    def test_reserved_rules_are_the_only_manifest_entries_outside_usr(self):
        # Was "fetch rule is the only entry": r15 adds exactly the tower
        # OS-update and resolver DNS rules; any other /etc entry still refuses.
        self.assertEqual(set(common.RESERVED_RULES), {common.FETCH_RULE, common.OS_UPDATE_RULE, common.DNS_RULE})
        common.immutable(self.ctx)
        self.ctx.write("/etc/opensnitchd/rules/other.json", "{}\n")
        self.ctx.refresh_manifest([*self.ctx.manifest["files"], "/etc/opensnitchd/rules/other.json"])
        with self.assertRaisesRegex(common.Refusal, "unsafe system manifest entry"):
            common.immutable(self.ctx)

    def test_manifest_without_fetch_rule_refuses(self):
        self.ctx.refresh_manifest([name for name in self.ctx.manifest["files"] if name != common.FETCH_RULE])
        with self.assertRaisesRegex(common.Refusal, "lacks required installed assets"):
            common.immutable(self.ctx)

    def test_manifest_without_os_update_rule_refuses(self):
        self.ctx.refresh_manifest([name for name in self.ctx.manifest["files"] if name != common.OS_UPDATE_RULE])
        with self.assertRaisesRegex(common.Refusal, "lacks required installed assets"):
            common.immutable(self.ctx)

    def test_manifest_without_dns_rule_refuses(self):
        self.ctx.refresh_manifest([name for name in self.ctx.manifest["files"] if name != common.DNS_RULE])
        with self.assertRaisesRegex(common.Refusal, "lacks required installed assets"):
            common.immutable(self.ctx)

    def test_dns_rule_hash_drift_refuses(self):
        common.immutable(self.ctx)
        self.ctx.write(common.DNS_RULE, "edited\n")
        with self.assertRaisesRegex(common.Refusal, "installed asset hash mismatch: "+common.DNS_RULE):
            common.immutable(self.ctx)

    def test_os_update_rule_hash_drift_refuses(self):
        common.immutable(self.ctx)
        self.ctx.write(common.OS_UPDATE_RULE, "edited\n")
        with self.assertRaisesRegex(common.Refusal, "installed asset hash mismatch: "+common.OS_UPDATE_RULE):
            common.immutable(self.ctx)

    def test_symlinked_fetch_rule_directory_refuses(self):
        rules = self.ctx.path("/etc/opensnitchd/rules")
        moved = self.ctx.path("/etc/opensnitchd/rules-real")
        rules.rename(moved);rules.symlink_to("rules-real")
        with self.assertRaisesRegex(common.Refusal, "symlink in the path of the shipped Snitchwatch fetch rule"):
            common.immutable(self.ctx)

    def test_hard_dependency_on_grpc_socket_refuses(self):
        for key in ("Requires", "Requisite", "BindsTo", "PartOf"):
            with self.subTest(key=key):
                daemon = self.ctx.properties["opensnitch.service"]
                daemon[key] = common.SOCKETS[0]
                with self.assertRaisesRegex(common.Refusal, "only Want the bridge gRPC socket"):
                    common.unit_contract(self.ctx)
                daemon[key] = ""

    def test_daemon_unit_file_and_dropins_are_pinned(self):
        # NeedDaemonReload only proves systemd loaded what is on disk; it says
        # nothing about which file and drop-ins it loaded for the daemon.
        self.ctx.system_config();self.ctx.flatpak()
        daemon = self.ctx.properties["opensnitch.service"]
        for name, value in (("FragmentPath", "/etc/systemd/system/opensnitch.service"), ("FragmentPath", ""),
                            ("DropInPaths", ""), ("DropInPaths", common.VENDOR_DROPIN),
                            ("DropInPaths", common.DAEMON_DROPIN+" /run/systemd/system.attached/opensnitch.service.d/x.conf"),
                            ("DropInPaths", common.DAEMON_DROPIN+" "+common.DAEMON_DROPIN)):
            with self.subTest(name=name, value=value):
                old = daemon[name];daemon[name] = value
                try: self.refuse_readiness("OpenSnitch effective unit")
                finally: daemon[name] = old
        # Fedora's global service.d timeout drop-in applies to every service.
        self.ctx.write(common.VENDOR_DROPIN, VENDOR_CONTENT)
        daemon["DropInPaths"] = common.DAEMON_DROPIN+" "+common.VENDOR_DROPIN
        self.assertEqual(common.runtime_readiness(self.ctx)["defaultAction"], "allow")

    def test_enabled_user_unit_under_a_symlinked_unit_dir_refuses(self):
        # systemd follows a symlinked ~/.config/systemd/user (dotfile
        # managers), so a wants link inside it enables the legacy bridge.
        real = self.ctx.path("/var/home/gate/dotfiles/systemd/user/default.target.wants")
        real.mkdir(parents=True);(real/"snitchwatch-bridge.service").symlink_to("/usr/lib/systemd/user/snitchwatch-bridge.service")
        link = self.ctx.path("/var/home/gate/.config/systemd/user");link.parent.mkdir(parents=True)
        link.symlink_to(self.ctx.path("/var/home/gate/dotfiles/systemd/user"))
        with self.assertRaisesRegex(common.Refusal, "default.target.wants/snitchwatch-bridge.service"):common.local_conflicts(self.ctx)

    def test_unlistable_user_unit_dir_refuses(self):
        self.ctx.path("/var/home/gate/.config/systemd/user").mkdir(parents=True)
        real = os.listdir
        def denied(path):
            if str(path).endswith("/var/home/gate/.config/systemd/user"):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)
        with mock.patch.object(common.os, "listdir", side_effect=denied):
            with self.assertRaisesRegex(common.Refusal, "cannot inspect"):common.local_conflicts(self.ctx)

    def test_unreadable_override_path_refuses(self):
        # An override that readiness cannot inspect must not count as absent.
        # (An unlistable user unit directory: test_unlistable_user_unit_dir_refuses.)
        for target in ("/etc/systemd/system/opensnitch.service.d", "/etc/systemd/system/"+common.SERVICE,
                       "/var/home/gate/.config/systemd/user/snitchwatch-bridge.service"):
            with self.subTest(target=target):
                real = self.ctx.stat
                def denied(name, real=real, target=target):
                    if name == target:
                        raise PermissionError(13, "Permission denied", name)
                    return real(name)
                with mock.patch.object(self.ctx, "stat", side_effect=denied):
                    with self.assertRaisesRegex(common.Refusal, "cannot inspect"):common.local_conflicts(self.ctx)

    def test_populated_or_unsafe_dropin_directory_refuses(self):
        directory = "/etc/systemd/system/opensnitch.service.d"
        path = self.ctx.path(directory)
        elsewhere = self.ctx.path("/tmp/empty-elsewhere");elsewhere.mkdir(parents=True);elsewhere.chmod(0o755)
        for fault in ("conf", "other-file", "subdir", "dangling-link", "group-writable", "world-writable", "user-owned", "group-owned", "symlink", "file"):
            with self.subTest(fault=fault):
                if fault == "symlink": path.parent.mkdir(parents=True, exist_ok=True);path.symlink_to(elsewhere)
                elif fault == "file": self.ctx.write(directory, "")
                else:
                    path.mkdir(parents=True);path.chmod(0o755)
                    if fault == "conf": (path/"override.conf").write_text("[Service]\nExecStart=/unsafe\n")
                    elif fault == "other-file": (path/"notes.txt").write_text("not loaded, still refused\n")
                    elif fault == "subdir": (path/"nested").mkdir()
                    elif fault == "dangling-link": (path/"gone.conf").symlink_to(self.ctx.path("/nonexistent"))
                    elif fault == "group-writable": path.chmod(0o775)
                    elif fault == "world-writable": path.chmod(0o777)
                    elif fault == "user-owned": self.ctx.owners[directory] = (1000, 1000)
                    elif fault == "group-owned": self.ctx.owners[directory] = (0, 1000)
                try:
                    with self.assertRaisesRegex(common.Refusal, "local unit override"):common.local_conflicts(self.ctx)
                finally:
                    self.ctx.owners.pop(directory, None)
                    if path.is_symlink() or path.is_file(): path.unlink()
                    else:
                        for entry in path.iterdir():
                            entry.rmdir() if entry.is_dir() and not entry.is_symlink() else entry.unlink()
                        path.rmdir()

    def test_native_property_request_keeps_explicit_empty_values(self):
        commands = []
        def actual_serialization(argv, **kwargs):
            commands.append(argv)
            return SimpleNamespace(returncode=0, stderr="", stdout="CapabilityBoundingSet=\n" if "--all" in argv else "")
        ctx = common.Context(runner=actual_serialization)
        self.assertEqual(ctx.props(common.SERVICE, ["CapabilityBoundingSet"]), {"CapabilityBoundingSet": ""})
        self.assertIn("--all", commands[0])

    def test_missing_property_still_refuses_even_with_all(self):
        ctx = common.Context(runner=lambda argv, **kwargs: SimpleNamespace(returncode=0, stderr="", stdout=""))
        with self.assertRaisesRegex(common.Refusal, "missing effective systemd properties"):
            ctx.props(common.SERVICE, ["CapabilityBoundingSet"])

    def test_valid_live_state_is_read_only_and_named_ids(self):
        self.ctx.system_config();self.ctx.flatpak()
        report = common.runtime_readiness(self.ctx)
        self.assertEqual(report["explicitUiMembers"], ["gate"])
        self.assertEqual(report["defaultAction"], "allow")
        self.assertFalse(any(cmd[:2] in (["systemctl","start"], ["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_live_proc_is_a_readiness_warn_not_a_failure(self):
        self.ctx.system_config();self.ctx.flatpak()
        config=json.loads(self.ctx.path(common.REFERENCE).read_text());config["ProcMonitorMethod"]="proc";self.ctx.write(common.CONFIG,json.dumps(config))
        self.ctx.ebpf_runtime=("WARN","ProcMonitorMethod is proc: the documented /proc fallback",0)
        report=common.runtime_readiness(self.ctx)
        self.assertEqual(report["procMonitorMethod"],"proc");self.assertTrue(report["ebpfRuntime"].startswith("WARN: "))
        output=io.StringIO()
        with mock.patch.object(readiness.sys,"argv",["bazzite-tower-snitchwatch-readiness"]),mock.patch.object(readiness.os,"geteuid",return_value=0),\
             mock.patch.object(common,"Context",return_value=self.ctx),contextlib.redirect_stdout(output):
            readiness.main()
        self.assertIn("WARNING: eBPF process monitoring is not in effect",output.getvalue())

    def test_runtime_pass_is_reported_and_helper_is_read_only(self):
        self.ctx.system_config();self.ctx.flatpak()
        report=common.runtime_readiness(self.ctx)
        self.assertEqual(report["procMonitorMethod"],"ebpf");self.assertEqual(report["ebpfRuntime"],"PASS: fixture: daemon holds eBPF programs")
        self.assertIn([common.EBPF_CHECK,"--runtime"],self.ctx.commands)

    def test_runtime_fail_refuses_readiness(self):
        self.ctx.system_config();self.ctx.flatpak()
        self.ctx.ebpf_runtime=("FAIL","silent /proc fallback",1)
        self.refuse_readiness("eBPF runtime check FAIL")
        self.ctx.ebpf_runtime=("PASS","contradictory exit",1)
        with mock.patch.object(self.ctx,"runner",side_effect=lambda argv,**k:subprocess.CompletedProcess(argv,1,"RESULT: PASS: x\n","") if argv[0]==common.EBPF_CHECK else self.ctx.run(argv,**k)):
            self.refuse_readiness("eBPF runtime check PASS")

    def test_runtime_without_result_line_refuses_readiness(self):
        self.ctx.system_config();self.ctx.flatpak()
        with mock.patch.object(self.ctx,"runner",side_effect=lambda argv,**k:subprocess.CompletedProcess(argv,0,"no result here\n","") if argv[0]==common.EBPF_CHECK else self.ctx.run(argv,**k)):
            self.refuse_readiness("no RESULT line")

    def test_readiness_cli_reports_the_validated_allow_policy(self):
        self.ctx.system_config();self.ctx.flatpak()
        output = io.StringIO()
        with mock.patch.object(readiness.sys, "argv", ["bazzite-tower-snitchwatch-readiness"]), \
             mock.patch.object(readiness.os, "geteuid", return_value=0), \
             mock.patch.object(common, "Context", return_value=self.ctx), \
             contextlib.redirect_stdout(output):
            readiness.main()
        lines = output.getvalue().splitlines()
        self.assertEqual(json.loads(lines[0])["defaultAction"], "allow")
        self.assertIn("DefaultAction is allow; deny enforcement requires explicit operator opt-in.", lines[1])
        self.assertIn("No state changed", lines[1])
        self.assertFalse(any(cmd[:2] in (["systemctl","start"], ["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_different_named_ids_not_hardcoded(self):
        self.ctx.system_config();self.ctx.uid,self.ctx.gid,self.ctx.ui_gid=901,902,777
        self.ctx.bridge(True)
        self.ctx.owners["/run/snitchwatch/bridge.sock"]=(0,777)
        for path in ("/run/snitchwatch-auth", "/run/snitchwatch-auth/token"):
            self.ctx.owners[path]=(901,777)
        self.assertEqual(common.runtime_readiness(self.ctx)["bridgePid"],420)

    def test_installed_version_0_1_0_rejected(self):
        self.ctx.system_config();self.ctx.version="snitchwatch-bridge-cli 0.1.0"
        self.refuse_readiness("version must be 0.1.1")

    def test_running_uid_and_capability_drift(self):
        self.ctx.system_config();path=self.ctx.path("/proc/420/status");text=path.read_text()
        path.write_text(text.replace("Uid:\t731", "Uid:\t0"));self.refuse_readiness("UID/GID")
        path.write_text(text.replace("0000000000000000", "0000000000000001"));self.refuse_readiness("capabilities")

    def test_binary_hash_drift(self):
        self.ctx.system_config();self.ctx.path(common.BINARY).write_text("foreign binary")
        self.refuse_readiness("hash mismatch")

    def test_source_profile_wrong(self):
        self.ctx.system_config();self.ctx.write(common.PROFILE,"legacy\n")
        self.refuse_readiness("profile is not system")

    def test_effective_exec_override(self):
        self.ctx.system_config();self.ctx.properties[common.SERVICE]["ExecStart"] += "{ path=/tmp/bridge ; argv[]=/tmp/bridge ; }"
        self.refuse_readiness("ExecStart")

    def test_hardening_and_socket_properties(self):
        self.ctx.system_config()
        for property,value in (("CapabilityBoundingSet","cap_net_admin"),("AmbientCapabilities","cap_net_raw"),("NoNewPrivileges","no"),("ProtectSystem","full"),("ReadWritePaths","/run /etc"),("EnvironmentFiles","/tmp/override"),("DropInPaths","/run/systemd/system/unsafe.conf")):
            saved = self.ctx.properties[common.SERVICE][property]
            self.ctx.properties[common.SERVICE][property]=value
            self.refuse_readiness("property drift")
            self.ctx.properties[common.SERVICE][property]=saved
        self.ctx.properties[common.SOCKETS[1]]["SocketMode"]="0666"
        self.refuse_readiness("socket contract drift")

    def test_dac_wrong_owner_mode_and_symlink(self):
        self.ctx.system_config()
        path="/run/snitchwatch-auth/token";self.ctx.owners[path]=(0,self.ctx.ui_gid)
        self.refuse_readiness("DAC/type mismatch")
        self.ctx.owners[path]=(self.ctx.uid,self.ctx.ui_gid);self.ctx.path(path).chmod(0o644)
        self.refuse_readiness("DAC/type mismatch")
        self.ctx.path(path).unlink();self.ctx.path(path).symlink_to(self.ctx.path(common.BINARY))
        self.refuse_readiness("DAC/type mismatch")

    def test_socket_is_not_regular_file(self):
        self.ctx.system_config();self.ctx.socket_types["/run/snitchwatch/bridge.sock"] = stat.S_IFREG
        self.refuse_readiness("DAC/type mismatch")

    def test_config_address_and_policy_drift(self):
        self.ctx.system_config()
        config=json.loads(self.ctx.path(common.REFERENCE).read_text());config["DefaultAction"]="deny";self.ctx.write(common.CONFIG,json.dumps(config))
        self.refuse_readiness("drift")
        for method in ("audit",None):
            config=json.loads(self.ctx.path(common.REFERENCE).read_text())
            if method is None:del config["ProcMonitorMethod"]
            else:config["ProcMonitorMethod"]=method
            self.ctx.write(common.CONFIG,json.dumps(config))
            self.refuse_readiness("ProcMonitorMethod drift")
        config=json.loads(self.ctx.path(common.REFERENCE).read_text());del config["Ebpf"]["ModulesPath"];self.ctx.write(common.CONFIG,json.dumps(config))
        self.refuse_readiness("Ebpf.ModulesPath drift")
        config=json.loads(self.ctx.path(common.REFERENCE).read_text());config["Ebpf"]["ModulesPath"]="/usr/local/lib/opensnitchd/ebpf";self.ctx.write(common.CONFIG,json.dumps(config))
        self.refuse_readiness("Ebpf.ModulesPath drift")
        for method in ("ebpf", "proc"):
            for modules in (None, "/usr/local/lib/opensnitchd/ebpf"):
                config=json.loads(self.ctx.path(common.REFERENCE).read_text());config["ProcMonitorMethod"]=method
                if modules is None:del config["Ebpf"]["ModulesPath"]
                else:config["Ebpf"]["ModulesPath"]=modules
                self.ctx.write(common.CONFIG,json.dumps(config))
                with self.subTest(method=method,modules=modules):
                    self.refuse_readiness("Ebpf.ModulesPath drift")
        self.ctx.write(common.CONFIG,self.ctx.path(common.LEGACY_REFERENCE).read_text())
        self.refuse_readiness("Server.Address drift")

    def test_listener_and_legacy_process_conflicts(self):
        self.ctx.system_config();self.ctx.tcp='LISTEN 0 128 127.0.0.1:50051 0.0.0.0:* users:(("legacy",pid=999,fd=3))\n'
        self.refuse_readiness("legacy TCP listener")
        self.ctx.tcp="";self.ctx.unix='u_str LISTEN /run/user/1000/snitchwatch/bridge.sock\n'
        self.refuse_readiness("legacy per-user")
        self.ctx.unix="";proc=self.ctx.path("/proc/999");proc.mkdir();(proc/"exe").symlink_to("../../usr/bin/snitchwatch-bridge-cli");(proc/"cmdline").write_bytes(b'/home/gate/.local/bin/snitchwatch-bridge-cli\0')
        self.refuse_readiness("competing bridge process")

    def test_process_identity_ignores_spoofed_argv0_and_uses_resolved_exe(self):
        # argv[0] is attacker-controlled (`exec -a`); only the resolved /proc/<pid>/exe counts.
        self.ctx.system_config();self.ctx.tcp="";self.ctx.unix=""
        spoof=self.ctx.path("/proc/998");spoof.mkdir();(spoof/"exe").symlink_to("../../usr/bin/sleep")
        (spoof/"cmdline").write_bytes(b"snitchwatch-bridge\0")
        common.legacy_absent(self.ctx, 420)
        deleted=self.ctx.path("/proc/997");deleted.mkdir();(deleted/"exe").symlink_to("../../usr/bin/snitchwatch-bridge (deleted)")
        (deleted/"cmdline").write_bytes(b"innocuous\0")
        # Pass the running bridge's PID (420) again: without it the scan also reports 420, and which PID it
        # names first depends on directory iteration order (it differed between a laptop and the CI runner).
        with self.assertRaisesRegex(common.Refusal, "competing bridge process remains: PID997"):
            common.legacy_absent(self.ctx, 420)

    def test_legacy_enabled_and_local_override(self):
        self.ctx.system_config();self.ctx.global_legacy="enabled"
        self.refuse_readiness("legacy global")
        self.ctx.global_legacy="masked"
        self.ctx.write("/var/home/gate/.config/systemd/user/default.target.wants/snitchwatch-bridge.service", "enabled")
        self.refuse_readiness("enabled legacy")

    def test_all_default_user_unit_load_paths_refuse(self):
        self.ctx.system_config()
        paths = ["/var/home/gate/.local/share/systemd/user", "/var/home/gate/.config/systemd/user.control",
                 "/run/user/1000/systemd/user", "/run/user/1000/systemd/user.control", "/run/user/1000/systemd/transient",
                 "/run/user/1000/systemd/generator.early", "/run/user/1000/systemd/generator", "/run/user/1000/systemd/generator.late",
                 "/usr/local/lib/systemd/user", "/usr/local/share/systemd/user", "/etc/xdg/systemd/user", "/run/systemd/user", "/usr/share/systemd/user"]
        for directory in paths:
            with self.subTest(directory=directory):
                planted = self.ctx.write(directory+"/snitchwatch-bridge.service", "[Service]\nExecStart=/legacy\n")
                self.refuse_readiness("local unit override")
                planted.unlink()
        planted = self.ctx.write("/run/user/1000/systemd/user/default.target.requires/snitchwatch-bridge.service", "enabled")
        self.refuse_readiness("enabled legacy")
        planted.unlink()

    def test_system_control_and_generator_overrides_refuse(self):
        self.ctx.system_config()
        for directory in ("/etc/systemd/system.control", "/run/systemd/system.control", "/run/systemd/transient", "/run/systemd/generator.early", "/run/systemd/generator", "/run/systemd/generator.late", "/usr/local/lib/systemd/system"):
            with self.subTest(directory=directory):
                planted = self.ctx.write(directory+"/"+common.SERVICE, "[Service]\nExecStart=/unsafe\n")
                self.refuse_readiness("local unit override")
                planted.unlink()

    def test_exact_bazzite_base_global_override_without_or_with_gui(self):
        path = self.ctx.write(common.BASE_GLOBAL_OVERRIDE, BASE_GLOBAL_CONTENT)
        self.assertEqual(common.digest(path), common.BASE_GLOBAL_OVERRIDE_SHA256)
        common.flatpak_profiles(self.ctx)
        self.ctx.system_config();self.ctx.flatpak()
        common.runtime_readiness(self.ctx)

    def test_base_global_override_drift_symlink_owner_mode_and_scope_refuse(self):
        for fault in ("network", "socket", "token-env", "bytes", "symlink", "writable", "owner", "group", "user-global", "app", "other-store", "empty-user"):
            with self.subTest(fault=fault):
                path = self.ctx.write(common.BASE_GLOBAL_OVERRIDE, BASE_GLOBAL_CONTENT)
                self.ctx.owners[common.BASE_GLOBAL_OVERRIDE] = (0, 0)
                other = None;original_runner=self.ctx.runner
                if fault == "network":path.write_text(BASE_GLOBAL_CONTENT+"shared=network;\n")
                elif fault == "socket":path.write_text(BASE_GLOBAL_CONTENT+"filesystems=/run/snitchwatch:rw;\n")
                elif fault == "token-env":path.write_text(BASE_GLOBAL_CONTENT+"\n[Environment]\nSNITCHWATCH_WS_TOKEN_PATH=/tmp/token\n")
                elif fault == "bytes":path.write_text(BASE_GLOBAL_CONTENT+"\n")
                elif fault == "symlink":
                    other=self.ctx.write("/tmp/base-global-copy", BASE_GLOBAL_CONTENT);path.unlink();path.symlink_to(other)
                elif fault == "writable":path.chmod(0o666)
                elif fault == "owner":self.ctx.owners[common.BASE_GLOBAL_OVERRIDE]=(1000,0)
                elif fault == "group":self.ctx.owners[common.BASE_GLOBAL_OVERRIDE]=(0,1000)
                elif fault in ("user-global", "empty-user"):
                    other=self.ctx.write("/var/home/gate/.local/share/flatpak/overrides/global", "" if fault=="empty-user" else BASE_GLOBAL_CONTENT)
                elif fault == "app":other=self.ctx.write("/var/lib/flatpak/overrides/"+common.APP, BASE_GLOBAL_CONTENT)
                elif fault == "other-store":
                    other=self.ctx.write("/srv/extra-flatpak/overrides/global", BASE_GLOBAL_CONTENT)
                    def installations(argv, **kwargs):
                        if argv == ["flatpak", "--installations"]:
                            return SimpleNamespace(returncode=0, stderr="", stdout="/var/lib/flatpak\n/srv/extra-flatpak\n")
                        return original_runner(argv, **kwargs)
                    self.ctx.runner=installations
                with self.assertRaises(common.Refusal):common.flatpak_profiles(self.ctx)
                self.ctx.runner=original_runner
                if other is not None:other.unlink()
                if path.is_symlink():path.unlink()

    def canonical_flatpak(self):
        fixture = json.loads((REPO/"tests/fixtures/r13-installed-branch-metadata.json").read_text())
        text = fixture["app/"+common.APP+"/x86_64/r13-candidate"]["--show-metadata"]
        self.ctx.manifest["flatpak"]["runtimeRef"] = "org.kde.Platform/x86_64/6.11"
        self.ctx.write(common.MANIFEST, json.dumps(self.ctx.manifest))
        return self.ctx.flatpak(text)

    def test_flatpak_historical_sockets_do_not_require_version_detection(self):
        self.ctx.system_config();self.ctx.flatpak()
        original = self.ctx.runner
        def no_version(argv, **kwargs):
            if argv == ["flatpak", "--version"]:
                raise FileNotFoundError("Flatpak version unavailable")
            return original(argv, **kwargs)
        self.ctx.runner = no_version
        common.runtime_readiness(self.ctx)
        self.assertNotIn(["flatpak", "--version"], self.ctx.commands)

    def test_flatpak_duplicate_key_metadata_is_a_clean_refusal(self):
        self.ctx.system_config()
        self.ctx.flatpak(self.ctx.flatpak().read_text().replace("sockets=wayland;fallback-x11;\n", "sockets=wayland;fallback-x11;\nsockets=x11;\n"))
        with self.assertRaisesRegex(common.Refusal, r"unreadable Flatpak metadata .*sockets"):
            common.flatpak_profiles(self.ctx)

    def test_flatpak_malformed_metadata_is_a_clean_refusal(self):
        self.ctx.system_config()
        for text in ("no section header\n", "[Application]\nname=a\n[Application]\nname=b\n"):
            with self.subTest(text=text):
                self.ctx.flatpak(text)
                with self.assertRaisesRegex(common.Refusal, "unreadable Flatpak metadata"):
                    common.flatpak_profiles(self.ctx)

    def refuse_metadata_without_hanging(self):
        def expired(_signal, _frame):
            raise AssertionError("Flatpak metadata read blocked or was unbounded")
        previous = signal.signal(signal.SIGALRM, expired)
        signal.alarm(10)
        try:
            with self.assertRaisesRegex(common.Refusal, "unreadable Flatpak metadata"):
                common.flatpak_profiles(self.ctx)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

    def test_flatpak_fifo_metadata_refuses_without_hanging(self):
        self.ctx.system_config()
        path = self.ctx.flatpak()
        path.unlink()
        os.mkfifo(path)
        self.refuse_metadata_without_hanging()

    def test_flatpak_symlinked_metadata_refuses(self):
        self.ctx.system_config()
        path = self.ctx.flatpak()
        real = path.with_name("real-metadata")
        path.rename(real)
        path.symlink_to(real)
        self.refuse_metadata_without_hanging()

    def test_flatpak_symlink_to_dev_zero_refuses(self):
        self.ctx.system_config()
        path = self.ctx.flatpak()
        path.unlink()
        path.symlink_to("/dev/zero")
        self.refuse_metadata_without_hanging()

    def test_flatpak_directory_metadata_refuses(self):
        self.ctx.system_config()
        path = self.ctx.flatpak()
        path.unlink()
        path.mkdir()
        self.refuse_metadata_without_hanging()

    def test_flatpak_metadata_read_is_bounded_to_cap_plus_one(self):
        self.ctx.system_config()
        path = self.ctx.flatpak()
        sizes = []
        real_fdopen = os.fdopen
        class Spy:
            def __init__(self, handle):
                self.handle = handle
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return self.handle.__exit__(*exc)
            def fileno(self):
                return self.handle.fileno()
            def read(self, *size):
                sizes.append(size)
                return self.handle.read(*size)
        with mock.patch.object(common.os, "fdopen", side_effect=lambda *a, **k: Spy(real_fdopen(*a, **k))):
            common.read_user_metadata(path)
        self.assertEqual(sizes, [(common.METADATA_MAX_BYTES+1,)])

    def test_flatpak_oversized_metadata_refuses(self):
        self.ctx.system_config()
        path = self.ctx.flatpak()
        path.write_text(path.read_text()+"# "+"x"*(64*1024)+"\n")
        self.refuse_metadata_without_hanging()

    def test_scanner_bus_grant_requires_verified_image_profile(self):
        self.ctx.system_config(); path = self.ctx.flatpak()
        text = path.read_text() + "org.snitchwatch.Scanner=talk\n"
        path.write_text(text)
        with self.assertRaises(common.Refusal): common.flatpak_profiles(self.ctx)
        self.ctx.manifest['flatpak']['finishArgs'] = ['--talk-name=org.snitchwatch.Scanner']
        self.ctx.write(common.MANIFEST, json.dumps(self.ctx.manifest))
        common.flatpak_profiles(self.ctx)
        for changed in (text.replace('org.snitchwatch.Scanner=talk', 'org.snitchwatch.Scanner=own'),
                        text + 'org.snitchwatch.Scanner.Other=talk\n',
                        text + 'org.snitchwatch.*=talk\n'):
            path.write_text(changed)
            with self.assertRaises(common.Refusal): common.flatpak_profiles(self.ctx)

    def test_flatpak_actual_canonical_metadata_on_reviewed_version(self):
        self.ctx.system_config();self.canonical_flatpak()
        common.runtime_readiness(self.ctx)
        self.assertIn(["flatpak", "--version"], self.ctx.commands)

    def installed_flatpak(self, finish_args=None):
        # Verbatim [Context] etc. of the r15.1-candidate GUI as installed on the host.
        pins = json.loads((REPO/"build_files/firewall/snitchwatch-system-pins.json").read_text())
        self.ctx.manifest["flatpak"]["runtimeRef"] = "org.kde.Platform/x86_64/6.11"  # the fixture's own runtime, independent of later repins
        self.ctx.manifest["flatpak"]["finishArgs"] = pins["flatpakFinishArgs"] if finish_args is None else finish_args
        self.ctx.write(common.MANIFEST, json.dumps(self.ctx.manifest))
        original = self.ctx.runner
        def version(argv, **kwargs):
            if argv == ["flatpak", "--version"]:
                return SimpleNamespace(stdout="Flatpak 1.18.4\n", stderr="", returncode=0)
            return original(argv, **kwargs)
        self.ctx.runner = version
        return self.ctx.flatpak((REPO/"tests/fixtures/flatpak-installed-metadata").read_text())

    def test_flatpak_installed_metadata_with_pinned_icon_exports_passes(self):
        self.ctx.system_config();self.installed_flatpak()
        common.flatpak_profiles(self.ctx)
        common.runtime_readiness(self.ctx)

    def test_flatpak_noncanonical_lines_refuse_because_parsers_disagree(self):
        # configparser folds an indented line into the previous value; GKeyFile reads a new key.
        # A leading \r/\f is indentation to configparser but stripped (a new key) by GLib, and
        # str.splitlines() would hide it, so every such line must refuse.
        path = self.installed_flatpak();text = path.read_text()
        for indent in (" ", "  ", "\t", "\r", "\f", "\v", "\x85", "\u2028", "\x1c"):
            with self.subTest(indent=repr(indent)):
                path.write_text(text.replace("shared=ipc;\n", "shared=ipc;\n"+indent+"features=devel;\n"))
                with self.assertRaisesRegex(common.Refusal, "non-canonical line"):common.flatpak_profiles(self.ctx)
        payload = "FOO=x\n\r[Context]\n\rshared=network;ipc;\n\rfilesystems=host;\n\rdevices=all;\n"
        path.write_text(text.replace("SNITCHWATCH_SYSTEM_BRIDGE=1\n", "SNITCHWATCH_SYSTEM_BRIDGE=1\n"+payload))
        with self.assertRaisesRegex(common.Refusal, "non-canonical line"):common.flatpak_profiles(self.ctx)
        for line in ("  \t", "key = value", "a:b", "\ufeff[Context]"):
            with self.subTest(line=repr(line)):
                path.write_text(text.replace("\n[Environment]", "\n"+line+"\n[Environment]"))
                with self.assertRaisesRegex(common.Refusal, "non-canonical line"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_flatpak_value_edge_whitespace_refuses_because_glib_keeps_it(self):
        path = self.installed_flatpak();text = path.read_text()
        for edge in (" ", "\t", "\u00a0", "\u3000", "\x85", "\u2028"):
            for old, new in (("SNITCHWATCH_SYSTEM_BRIDGE=1", "SNITCHWATCH_SYSTEM_BRIDGE=1"+edge),
                             ("SNITCHWATCH_SYSTEM_BRIDGE=1", "SNITCHWATCH_SYSTEM_BRIDGE="+edge+"1"),
                             ("shared=ipc;", "shared=ipc;"+edge)):
                with self.subTest(edge=repr(edge), line=new):
                    path.write_text(text.replace(old, new))
                    with self.assertRaisesRegex(common.Refusal, "non-canonical line"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_flatpak_unreviewed_metadata_sections_refuse(self):
        path = self.installed_flatpak();text = path.read_text()
        for section in ("USB Devices", "Policy Tracker3", "Extension org.example.Other", "context", "Instance"):
            with self.subTest(section=section):
                path.write_text(text+"\n["+section+"]\nenumerable-devices=all;\n")
                with self.assertRaisesRegex(common.Refusal, "unreviewed metadata section"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_flatpak_unreviewed_environment_keys_refuse(self):
        path = self.installed_flatpak();text = path.read_text()
        for line in ("LD_PRELOAD=/tmp/x.so", "FOO=bar", "SNITCHWATCH_WS_TOKEN=x", "QT_QUICK_CONTROLS_STYLE=Basic"):
            with self.subTest(line=line):
                path.write_text(text.replace("SNITCHWATCH_SYSTEM_BRIDGE=1\n", "SNITCHWATCH_SYSTEM_BRIDGE=1\n"+line+"\n"))
                with self.assertRaisesRegex(common.Refusal, "unreviewed \\[Environment\\] key"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_flatpak_glob_character_in_section_header_is_non_canonical(self):
        path = self.installed_flatpak();text = path.read_text()
        for section in ("*", "Context*", "?", "Con[text", " Context", "Context "):
            with self.subTest(section=section):
                path.write_text(text+"\n["+section+"]\nx=1\n")
                with self.assertRaisesRegex(common.Refusal, "non-canonical line"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_flatpak_unreviewed_context_keys_refuse(self):
        path = self.installed_flatpak();text = path.read_text()
        for line in ("features=devel;", "unset-environment=FOO;", "agent=x;", "x-unknown=1"):
            with self.subTest(line=line):
                path.write_text(text.replace("shared=ipc;\n", "shared=ipc;\n"+line+"\n"))
                with self.assertRaisesRegex(common.Refusal, "unreviewed \\[Context\\] key"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_flatpak_filesystems_outside_pinned_finish_args_refuse(self):
        path = self.installed_flatpak();text = path.read_text()
        line = next(item for item in text.splitlines() if item.startswith("filesystems="))
        extras = ("host-os", "host-os:ro", "host", "home", "home:ro", "/tmp", "xdg-data/icons:create", "xdg-data/icons",
                  "xdg-data:ro", "xdg-data/icons/hicolor:ro", "/var/lib/flatpak:ro", "/var/lib/flatpak/exports/share/x:ro",
                  "xdg-config/kdeglobals", "xdg-config/snitchwatch:ro", "/run/snitchwatch")
        for extra in extras:
            with self.subTest(extra=extra):
                path.write_text(text.replace(line, line+extra+";"))
                with self.assertRaisesRegex(common.Refusal, "filesystem profile mismatch"):common.flatpak_profiles(self.ctx)
        for entry, variant in (("/var/lib/flatpak/exports/share:ro", "/var/lib/flatpak/exports/share:rw"),
                               ("/var/lib/flatpak/exports/share:ro", "/var/lib/flatpak/exports/share"),
                               ("xdg-data/icons:ro", "xdg-data/icons:create"), ("xdg-data/applications:ro", "xdg-data/applications"),
                               ("xdg-config/snitchwatch:create", "xdg-config/snitchwatch")):
            with self.subTest(variant=variant):
                path.write_text(text.replace(entry+";", variant+";"))
                with self.assertRaisesRegex(common.Refusal, "filesystem profile mismatch"):common.flatpak_profiles(self.ctx)
        for required in ("/run/snitchwatch:ro", "/run/snitchwatch-auth:ro", "xdg-config/snitchwatch:create"):
            with self.subTest(missing=required):
                path.write_text(text.replace(required+";", "", 1))
                with self.assertRaisesRegex(common.Refusal, "filesystem profile mismatch"):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        common.flatpak_profiles(self.ctx)

    def test_pinned_filesystem_grants_stay_within_reviewed_ceiling(self):
        pins = json.loads((REPO/"build_files/firewall/snitchwatch-system-pins.json").read_text())["flatpakFinishArgs"]
        granted = {arg.split("=", 1)[1] for arg in pins if arg.startswith("--filesystem=")}
        self.assertEqual(granted, {"/run/snitchwatch:ro", "/run/snitchwatch-auth:ro", "xdg-config/snitchwatch:create",
                                   "/var/lib/flatpak/exports/share:ro", "xdg-data/flatpak/exports/share:ro",
                                   "xdg-data/applications:ro", "xdg-data/icons:ro"})
        system_bus = [arg for arg in pins if arg.startswith(("--system-talk-name=", "--system-own-name=")) or arg.endswith("=system-bus")]
        self.assertEqual(system_bus, ["--system-talk-name=org.fedoraproject.FirewallD1"])

    def test_flatpak_icon_exports_require_pinned_finish_args(self):
        pins = json.loads((REPO/"build_files/firewall/snitchwatch-system-pins.json").read_text())["flatpakFinishArgs"]
        icons = ["--filesystem=/var/lib/flatpak/exports/share:ro", "--filesystem=xdg-data/flatpak/exports/share:ro",
                 "--filesystem=xdg-data/applications:ro", "--filesystem=xdg-data/icons:ro"]
        self.assertTrue(set(icons) <= set(pins))
        variants = [[arg for arg in pins if arg not in icons]]
        variants += [[arg for arg in pins if arg != icon] for icon in icons]
        variants += [[arg.replace(":ro", ":rw") if arg in icons else arg for arg in pins]]
        variants += [[arg.replace("--filesystem=", "--filesystem=/") if arg in icons else arg for arg in pins]]
        for finish_args in variants:
            with self.subTest(finish_args=finish_args):
                self.installed_flatpak(finish_args)
                with self.assertRaisesRegex(common.Refusal, "filesystem profile mismatch"):common.flatpak_profiles(self.ctx)
        for malformed in ("--filesystem=xdg-data/icons:ro", {"--filesystem=xdg-data/icons:ro": 1}, [None], [["--filesystem=host"]]):
            with self.subTest(malformed=malformed):
                self.installed_flatpak(malformed)
                with self.assertRaises(common.Refusal):common.flatpak_profiles(self.ctx)

    def test_flatpak_canonical_sockets_accept_every_reviewed_version(self):
        self.canonical_flatpak()
        original = self.ctx.runner
        for patch in (1, 2, 3, 4, 5, 6):
            for suffix in ("", "\n"):
                with self.subTest(patch=patch, newline=bool(suffix)):
                    def version(argv, **kwargs):
                        if argv == ["flatpak", "--version"]:
                            return SimpleNamespace(stdout=f"Flatpak 1.18.{patch}{suffix}", stderr="", returncode=0)
                        return original(argv, **kwargs)
                    self.ctx.runner = version
                    common.flatpak_profiles(self.ctx)

    def test_flatpak_canonical_sockets_refuse_unreviewed_or_failed_version(self):
        self.canonical_flatpak()
        original = self.ctx.runner
        cases = ["Flatpak 1.14.6\n", "Flatpak 1.16.9\n", "Flatpak 1.17.0\n", "Flatpak 1.17.9\n",
                 "Flatpak 1.18.0\n", "Flatpak 1.18.7\n", "Flatpak 1.18.9\n", "Flatpak 1.18.10\n",
                 "Flatpak 1.19.0\n", "Flatpak 1.20.0\n", "Flatpak 2.0.0\n", "Flatpak 11.18.1\n",
                 "Flatpak 1.18.4.vendor\n", "Flatpak 1.18.1.vendor\n", "1.18.1\n", "1.18.4\n", "", "garbled\n",
                 "Flatpak 1.18.1\nFlatpak 1.18.2\n", "Flatpak 1.18.1 \n", "Flatpak 1.18.4 \n",
                 "failed", FileNotFoundError("missing"), subprocess.TimeoutExpired("flatpak", 5)]
        for reply in cases:
            with self.subTest(reply=str(reply)):
                def version(argv, **kwargs):
                    if argv == ["flatpak", "--version"]:
                        if isinstance(reply, Exception):raise reply
                        return SimpleNamespace(stdout=reply, stderr="version failure" if reply == "failed" else "",
                                               returncode=1 if reply == "failed" else 0)
                    return original(argv, **kwargs)
                self.ctx.runner = version
                with self.assertRaises(common.Refusal):common.flatpak_profiles(self.ctx)

    def test_flatpak_socket_authority_variants_refuse(self):
        path = self.canonical_flatpak();text = path.read_text()
        for sockets in ("x11", "wayland;x11", "fallback-x11;x11", "wayland", "fallback-x11", "",
                        "wayland;fallback-x11;x11;pulseaudio", "wayland;fallback-x11;x11;unknown",
                        "wayland;fallback-x11;!x11", "wayland;!fallback-x11;x11",
                        "wayland;if:has-wayland:x11;fallback-x11", "wayland;fallback-x11;x11:!has-wayland"):
            with self.subTest(sockets=sockets):
                path.write_text(text.replace("sockets=x11;wayland;fallback-x11;", "sockets="+sockets+";"))
                with self.assertRaisesRegex(common.Refusal, "network/socket/device authority"):
                    common.flatpak_profiles(self.ctx)

    def test_flatpak_firewalld_talk_requires_exact_pin(self):
        firewall = "org.fedoraproject.FirewallD1"
        other = "org.freedesktop.systemd1"
        pin = "--system-talk-name=" + firewall
        other_pin = "--system-talk-name=" + other
        path = self.canonical_flatpak()
        original = path.read_text()
        policy = original + "\n[System Bus Policy]\n"
        for args, entries in (
            ([], firewall + "=talk"),
            ([pin], firewall + "=own"),
            ([pin], firewall + "=see"),
            ([other_pin], other + "=talk"),
            ([pin, other_pin], firewall + "=talk\n" + other + "=talk"),
            ([pin], firewall + ".config=talk"),
            (["--system-own-name=" + firewall], firewall + "=talk"),
            (["--system-talk-name=org.fedoraproject.*"], firewall + "=talk"),
        ):
            with self.subTest(args=args, entries=entries):
                self.ctx.manifest["flatpak"]["finishArgs"] = args
                self.ctx.write(common.MANIFEST, json.dumps(self.ctx.manifest))
                path.write_text(policy + entries + "\n")
                with self.assertRaisesRegex(common.Refusal, "system bus authority"):
                    common.flatpak_profiles(self.ctx)

        self.ctx.manifest["flatpak"]["finishArgs"] = [pin]
        self.ctx.write(common.MANIFEST, json.dumps(self.ctx.manifest))
        path.write_text(original)
        common.flatpak_profiles(self.ctx)
        path.write_text(policy + firewall + "=talk\n")
        common.flatpak_profiles(self.ctx)

    def test_flatpak_real_pins_accept_their_system_bus_grant(self):
        path = self.canonical_flatpak()
        pins = json.loads((REPO/"build_files/firewall/snitchwatch-system-pins.json").read_text())["flatpakFinishArgs"]
        self.ctx.manifest["flatpak"]["finishArgs"] = pins
        self.ctx.write(common.MANIFEST, json.dumps(self.ctx.manifest))
        path.write_text(path.read_text() + "\n[System Bus Policy]\norg.fedoraproject.FirewallD1=talk\n")
        common.flatpak_profiles(self.ctx)

    def test_flatpak_canonical_metadata_preserves_other_authority_refusals(self):
        path = self.canonical_flatpak();text = path.read_text()
        changes = [text.replace("shared=ipc;", "shared=ipc;network;"),
                   text.replace("devices=dri;", "devices=dri;all;"),
                   text.replace("/run/snitchwatch:ro", "/run/snitchwatch:rw"),
                   text.replace("/run/snitchwatch-auth:ro", "/run/snitchwatch-auth:rw"),
                   text.replace("persistent=.local/share/snitchwatch;.local/state/snitchwatch;", "persistent=.;"),
                   text.replace("SNITCHWATCH_SYSTEM_BRIDGE=1", "SNITCHWATCH_SYSTEM_BRIDGE=1\nSNITCHWATCH_WS_TOKEN_PATH=/tmp/token"),
                   text.replace("org.freedesktop.Notifications=talk", "org.freedesktop.Notifications=own"),
                   text+"\n[System Bus Policy]\norg.freedesktop.systemd1=talk\n"]
        for changed in changes:
            with self.subTest(changed=changes.index(changed)):
                path.write_text(changed)
                with self.assertRaises(common.Refusal):common.flatpak_profiles(self.ctx)
        path.write_text(text)
        for store in ("/var/lib/flatpak", "/var/home/gate/.local/share/flatpak"):
            for name in ("global", common.APP):
                with self.subTest(store=store, name=name):
                    override = self.ctx.write(store+"/overrides/"+name, "[Context]\nsockets=x11;\n")
                    with self.assertRaises(common.Refusal):common.flatpak_profiles(self.ctx)
                    override.unlink()

    def test_flatpak_mismatch_and_overrides(self):
        self.ctx.system_config();path=self.ctx.flatpak()
        text=path.read_text()
        for changed in (text.replace("SNITCHWATCH_SYSTEM_BRIDGE=1","SNITCHWATCH_SYSTEM_BRIDGE=0"), text.replace("shared=ipc;","shared=ipc;network;"), text.replace("/run/snitchwatch:ro","/run/snitchwatch:rw"), text+"\n[System Bus Policy]\norg.freedesktop.systemd1=talk\n"):
            path.write_text(changed);self.refuse_readiness("same-ID Flatpak")
        path.write_text(text);self.ctx.write("/var/home/gate/.local/share/flatpak/overrides/"+common.APP,"[Context]\nshared=network;\n")
        self.refuse_readiness("Flatpak overrides")

    def test_flatpak_environment_cannot_redirect_system_ipc(self):
        self.ctx.system_config();path=self.ctx.flatpak();original=path.read_text()
        for name, expected, bad in (("SNITCHWATCH_WS_SOCKET", "/run/snitchwatch/bridge.sock", "/run/user/1000/snitchwatch/bridge.sock"), ("SNITCHWATCH_WS_TOKEN_PATH", "/run/snitchwatch-auth/token", "/tmp/legacy-token")):
            for value in (bad, ""):
                with self.subTest(name=name,value=value):
                    path.write_text(original.replace("SNITCHWATCH_SYSTEM_BRIDGE=1", "SNITCHWATCH_SYSTEM_BRIDGE=1\n"+name+"="+value))
                    self.refuse_readiness("redirects protected system IPC")
            path.write_text(original.replace("SNITCHWATCH_SYSTEM_BRIDGE=1", "SNITCHWATCH_SYSTEM_BRIDGE=1\n"+name+"="+expected))
            common.runtime_readiness(self.ctx)
        path.write_text(original)

    def test_flatpak_default_group_refuses_because_parsers_disagree(self):
        # configparser copies [DEFAULT] keys into every section; GLib ignores the group.
        self.ctx.system_config();path=self.ctx.flatpak();original=path.read_text()
        bridge = "SNITCHWATCH_SYSTEM_BRIDGE=1\n"
        for header in ("[DEFAULT]", "[default]", "[Default]"):
            for payload in (bridge, "foo=bar\n", ""):
                with self.subTest(header=header, payload=payload):
                    path.write_text(original.replace("[Environment]\n"+bridge, header+"\n"+payload+"[Environment]\n"))
                    self.refuse_readiness(r"\[DEFAULT\] group" if header == "[DEFAULT]" else "unreviewed metadata section|DEFAULT")
        path.write_text(original)
        common.runtime_readiness(self.ctx)

    def test_flatpak_environment_key_allowlist(self):
        # Intent change: the old test accepted an arbitrary extra key (QT_QUICK_CONTROLS_STYLE);
        # only the reviewed [Environment] keys may now appear.
        self.ctx.system_config();path=self.ctx.flatpak();original=path.read_text()
        anchor = "SNITCHWATCH_SYSTEM_BRIDGE=1"
        for extra in ("QT_QUICK_CONTROLS_STYLE=Basic", "LD_PRELOAD=/tmp/x.so", "snitchwatch_system_bridge=1", "SNITCHWATCH_WS_URL=x"):
            with self.subTest(extra=extra):
                path.write_text(original.replace(anchor, anchor+"\n"+extra))
                self.refuse_readiness(r"unreviewed \[Environment\] key")
        path.write_text(original.replace(anchor, anchor+"\nSNITCHWATCH_WS_SOCKET=/run/snitchwatch/bridge.sock\nSNITCHWATCH_WS_TOKEN_PATH=/run/snitchwatch-auth/token"))
        common.runtime_readiness(self.ctx)
        path.write_text(original)
        common.runtime_readiness(self.ctx)

    def test_extended_runtime_acl_refuses_outsider_grants(self):
        self.ctx.system_config()
        def xattrs(path):
            return ["system.posix_acl_access"] if Path(path)==self.ctx.path("/run/snitchwatch-auth") else []
        with mock.patch.object(common.os,"listxattr",side_effect=xattrs):
            self.refuse_readiness("runtime ACL")

    def test_migration_conflicts_refuse_before_any_mutation(self):
        cases=("enabled", "override", "flatpak", "listener", "user-unit")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix="sw-conflict-") as root:
                ctx=Fixture(Path(root))
                try:
                    if case=="enabled":
                        ctx.global_legacy="enabled"
                    elif case=="override":
                        ctx.write("/run/systemd/system/opensnitch.service.d/operator.conf","[Service]\nEnvironment=DRIFT=1\n")
                    elif case=="flatpak":
                        path=ctx.flatpak();path.write_text(path.read_text().replace("SNITCHWATCH_SYSTEM_BRIDGE=1","SNITCHWATCH_SYSTEM_BRIDGE=0"))
                    elif case=="listener":
                        ctx.tcp="LISTEN 127.0.0.1:50051"
                    else:
                        ctx.write("/var/home/gate/.config/systemd/user/snitchwatch-bridge.service","[Service]\nExecStart=/legacy\n")
                    with self.assertRaises(common.Refusal):
                        migration.Migration(ctx).apply()
                    self.assertFalse(ctx.path(migration.STATE).exists())
                    self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in ctx.commands))
                finally:
                    ctx.close()

    def test_interrupted_prepared_journal_restores_known_baseline(self):
        operator=migration.Migration(self.ctx);original=self.ctx.path(common.CONFIG).read_bytes();states=copy.deepcopy(self.ctx.states)
        record=operator.apply();record["status"]="prepared";operator.save(record)
        self.assertEqual(operator.rollback()["status"],"rolled-back")
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(),original);self.assertEqual(self.ctx.states,states)

    def test_hangup_or_term_during_apply_restores_the_baseline(self):
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
            for point in ("stop", "exchange", "start"):
                with self.subTest(sig=sig, point=point), tempfile.TemporaryDirectory(prefix="sw-signal-") as root:
                    ctx = Fixture(Path(root))
                    try:
                        original = ctx.path(common.CONFIG).read_bytes();states = copy.deepcopy(ctx.states)
                        operator = migration.Migration(ctx)
                        fired = [];handler = signal.getsignal(sig)
                        def fire():
                            # Fail instead of killing the test runner when unhandled.
                            self.assertNotIn(signal.getsignal(sig), (signal.SIG_DFL, signal.default_int_handler))
                            fired.append(1);signal.raise_signal(sig)
                        real_run, real_exchange = ctx.runner, migration.exchange_files
                        def runner(argv, **kwargs):
                            result = real_run(argv, **kwargs)
                            if argv[:2] == ["systemctl", point] and not fired:
                                fire()
                            elif argv[:2] == ["systemctl", "stop"] and fired:
                                signal.raise_signal(sig)  # a repeat while restoring is ignored
                            return result
                        def exchange(left, right):
                            real_exchange(left, right)
                            if point == "exchange" and not fired:
                                fire()
                        ctx.runner = runner
                        with mock.patch.object(migration, "exchange_files", side_effect=exchange), \
                                self.assertRaisesRegex(common.Refusal, "status=failed-restored: terminated by signal"):
                            operator.apply()
                        self.assertEqual(ctx.path(common.CONFIG).read_bytes(), original)
                        self.assertEqual(ctx.states, states)
                        self.assertEqual(json.loads(operator.current.read_text())["status"], "failed-restored")
                        self.assertIs(signal.getsignal(sig), handler)
                    finally:
                        ctx.close()

    def test_a_signal_while_the_journal_is_published_still_restores(self):
        original = self.ctx.path(common.CONFIG).read_bytes();states = copy.deepcopy(self.ctx.states)
        operator = migration.Migration(self.ctx)
        real = operator.save
        fired = []
        def save(record):
            real(record)
            if not fired:
                fired.append(1)
                # Fail instead of killing the test runner when not held.
                self.assertIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, []))
                signal.raise_signal(signal.SIGTERM)
        with mock.patch.object(operator, "save", side_effect=save), \
                self.assertRaisesRegex(common.Refusal, "status=failed-restored"):
            operator.apply()
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), original)
        self.assertEqual(self.ctx.states, states)
        self.assertNotIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, []))
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)

    def test_signals_during_rollback_do_not_interrupt_the_restore(self):
        original = self.ctx.path(common.CONFIG).read_bytes();states = copy.deepcopy(self.ctx.states)
        real_run = self.ctx.runner
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
            with self.subTest(sig=sig):
                operator = migration.Migration(self.ctx)
                operator.apply()
                handler = signal.getsignal(sig)
                def runner(argv, **kwargs):
                    result = real_run(argv, **kwargs)
                    if argv[:2] == ["systemctl", "stop"]:
                        # Fail instead of killing the test runner when unhandled.
                        self.assertEqual(signal.getsignal(sig), signal.SIG_IGN)
                        signal.raise_signal(sig)
                    return result
                self.ctx.runner = runner
                try:
                    self.assertEqual(operator.rollback()["status"], "rolled-back")
                finally:
                    self.ctx.runner = real_run
                self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), original)
                self.assertEqual(self.ctx.states, states)
                self.assertIs(signal.getsignal(sig), handler)

    def test_hangup_and_term_together_during_apply_still_restore(self):
        original = self.ctx.path(common.CONFIG).read_bytes();states = copy.deepcopy(self.ctx.states)
        operator = migration.Migration(self.ctx)
        real_exchange = migration.exchange_files
        fired = []
        def exchange(left, right):
            real_exchange(left, right)
            if not fired:
                fired.append(1)
                for sig in (signal.SIGHUP, signal.SIGTERM):
                    self.assertNotEqual(signal.getsignal(sig), signal.SIG_DFL)
                    signal.raise_signal(sig)
        with mock.patch.object(migration, "exchange_files", side_effect=exchange), \
                self.assertRaisesRegex(common.Refusal, "status=failed-restored"):
            operator.apply()
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), original)
        self.assertEqual(self.ctx.states, states)

    def test_signal_during_a_drifted_publication_keeps_manual_recovery(self):
        operator = migration.Migration(self.ctx)
        real_exchange = migration.exchange_files
        def exchange(left, right):
            self.ctx.path(common.CONFIG).write_text("operator edit")
            real_exchange(left, right)
            self.assertNotEqual(signal.getsignal(signal.SIGHUP), signal.SIG_DFL)
            signal.raise_signal(signal.SIGHUP)
        with mock.patch.object(migration, "exchange_files", side_effect=exchange), \
                self.assertRaisesRegex(common.Refusal, "status=recovery-required"):
            operator.apply()
        record = json.loads(operator.current.read_text())
        self.assertEqual(Path(record["recoveryFile"]).read_text(), "operator edit")
        self.assertEqual(self.ctx.states["opensnitch.service"]["active"], "inactive")

    def test_rollback_alone_tolerates_a_per_user_flatpak_override(self):
        original = self.ctx.path(common.CONFIG).read_bytes()
        for name in ("global", common.APP):
            with self.subTest(override=name):
                operator = migration.Migration(self.ctx)
                self.assertEqual(operator.apply()["status"], "applied")
                override = self.ctx.write("/var/home/gate/.local/share/flatpak/overrides/"+name, "[Context]\nshared=network;\n")
                with self.assertRaisesRegex(common.Refusal, "Flatpak overrides"):
                    common.flatpak_profiles(self.ctx)
                with self.assertRaisesRegex(common.Refusal, "Flatpak overrides"):
                    operator.check()
                self.assertEqual(operator.rollback()["status"], "rolled-back")
                self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), original)
                with self.assertRaisesRegex(common.Refusal, "Flatpak overrides"):
                    operator.apply()
                override.unlink()

    def test_rollback_keeps_every_other_check_beside_a_user_override(self):
        operator = migration.Migration(self.ctx)
        operator.apply()
        self.ctx.write("/var/home/gate/.local/share/flatpak/overrides/global", "[Context]\n")
        def refused(text):
            count = len(self.ctx.commands)
            with self.assertRaisesRegex(common.Refusal, text):
                operator.rollback()
            self.assertFalse(any(cmd[:2] in (["systemctl","start"], ["systemctl","stop"]) for cmd in self.ctx.commands[count:]))
        self.ctx.tcp = "LISTEN 127.0.0.1:50051"
        refused("port50051")
        self.ctx.tcp = ""
        system = self.ctx.write("/var/lib/flatpak/overrides/"+common.APP, "[Context]\n")
        refused("Flatpak overrides")
        system.unlink()
        metadata = self.ctx.flatpak()
        metadata.write_text(metadata.read_text().replace("SNITCHWATCH_SYSTEM_BRIDGE=1", "SNITCHWATCH_SYSTEM_BRIDGE=0"))
        refused("bridge profile")

    def test_corrupt_recorded_config_refuses_recovery(self):
        operator=migration.Migration(self.ctx);record=operator.apply();record["configSha256"]="0"*64;operator.save(record)
        count=len(self.ctx.commands)
        with self.assertRaisesRegex(common.Refusal,"corrupted"):
            operator.rollback()
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands[count:]))

    def assert_journal_refusal_preserves_baseline(self, operator, action, error, message):
        def baseline():
            config = self.ctx.path(common.CONFIG).read_bytes()
            journal = {
                str(path.relative_to(operator.directory)): (
                    path.read_bytes() if path.is_file() else None,
                    stat.S_IMODE(path.stat().st_mode),
                )
                for path in (operator.directory, *sorted(operator.directory.rglob("*")))
            }
            return (config, common.digest(self.ctx.path(common.CONFIG)),
                    migration.config_metadata(self.ctx), copy.deepcopy(self.ctx.states),
                    copy.deepcopy(self.ctx.properties), journal)

        before = baseline()
        count = len(self.ctx.commands)
        with mock.patch.object(operator, "mutate", wraps=operator.mutate) as mutate, \
                mock.patch.object(migration, "conditional_config_write", wraps=migration.conditional_config_write) as publish, \
                mock.patch.object(operator, "save", wraps=operator.save) as save:
            with self.assertRaisesRegex(error, message):
                getattr(operator, action)()
            mutate.assert_not_called()
            publish.assert_not_called()
            save.assert_not_called()
        self.assertEqual(baseline(), before)
        if action == "rollback":
            self.assertEqual(self.ctx.commands[count:], [])
        mutations = {"start", "stop", "restart", "reload", "enable", "disable", "mask", "unmask"}
        self.assertFalse(any(cmd[0] == "systemctl" and any(arg in mutations for arg in cmd[1:])
                             for cmd in self.ctx.commands[count:]))

    def test_rollback_refuses_malformed_or_truncated_journal_without_mutation(self):
        operator = migration.Migration(self.ctx)
        operator.apply()
        for data in (b"{not-json}", b'{"schemaVersion": 1, "status": "applied",'):
            with self.subTest(journal=data):
                operator.current.write_bytes(data)
                self.assert_journal_refusal_preserves_baseline(
                    operator, "rollback", ValueError, "Expecting")

    def test_rollback_refuses_unknown_journal_schema_or_status_without_mutation(self):
        operator = migration.Migration(self.ctx)
        original = operator.apply()
        for key, value in (("schemaVersion", 2), ("status", "unknown")):
            with self.subTest(field=key):
                record = copy.deepcopy(original)
                record[key] = value
                operator.save(record)
                self.assert_journal_refusal_preserves_baseline(
                    operator, "rollback", common.Refusal, "no active recorded transaction")

    def test_rollback_refuses_missing_recorded_config_before_mutation(self):
        operator = migration.Migration(self.ctx)
        record = operator.apply()
        del record["configBytes"]
        operator.save(record)
        self.assert_journal_refusal_preserves_baseline(
            operator, "rollback", KeyError, "configBytes")

    def test_repeated_rollback_refuses_and_preserves_restored_baseline(self):
        operator = migration.Migration(self.ctx)
        config = self.ctx.path(common.CONFIG).read_bytes()
        states = copy.deepcopy(self.ctx.states)
        operator.apply()
        self.assertEqual(operator.rollback()["status"], "rolled-back")
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), config)
        self.assertEqual(self.ctx.states, states)
        self.assert_journal_refusal_preserves_baseline(
            operator, "rollback", common.Refusal, "no active recorded transaction")

    def test_repeated_apply_refuses_without_mutating_active_transaction(self):
        operator = migration.Migration(self.ctx)
        record = operator.apply()
        self.assert_journal_refusal_preserves_baseline(
            operator, "apply", common.Refusal, "already system-configured")
        # Restore only the recorded policy so preflight reaches the active-journal
        # guard, as after interruption before policy publication.
        self.ctx.path(common.CONFIG).write_bytes(migration.base64.b64decode(record["configBytes"]))
        for status in ("applied", "prepared", "recovery-required"):
            with self.subTest(status=status):
                record["status"] = status
                operator.save(record)
                self.assert_journal_refusal_preserves_baseline(
                    operator, "apply", common.Refusal, "transaction already exists")

    def test_missing_privileged_proc_visibility_refuses(self):
        self.ctx.system_config();proc=self.ctx.path("/proc/999");proc.mkdir();(proc/"exe").symlink_to("../../usr/bin/snitchwatch-bridge-cli")
        with mock.patch.object(common.os,"readlink",side_effect=PermissionError("no permission")):
            with self.assertRaises((PermissionError, common.Refusal)):
                common.runtime_readiness(self.ctx)

    def test_apply_and_exact_rollback_preserve_policy_and_service_baseline(self):
        original=self.ctx.path(common.CONFIG).read_bytes();states=copy.deepcopy(self.ctx.states)
        operator=migration.Migration(self.ctx)
        applied=operator.apply()
        self.assertEqual(applied["status"],"applied")
        self.assertEqual(json.loads(self.ctx.path(common.CONFIG).read_text())["DefaultAction"],"allow")
        self.assertEqual(json.loads(self.ctx.path(common.CONFIG).read_text())["ProcMonitorMethod"],"ebpf")
        self.assertEqual(json.loads(self.ctx.path(common.CONFIG).read_text()), json.loads(self.ctx.path(common.REFERENCE).read_text()))
        rolled=operator.rollback();self.assertEqual(rolled["status"],"rolled-back")
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), original)
        self.assertEqual(self.ctx.states, states)
        self.assertEqual(stat.S_IMODE(operator.current.stat().st_mode),0o600)
        self.assertFalse(any(cmd[0] in ("usermod","groupmod","systemd-sysusers") for cmd in self.ctx.commands))

    def test_unupgraded_proc_references_still_migrate_and_other_methods_do_not(self):
        legacy=json.loads(self.ctx.path(common.LEGACY_REFERENCE).read_text())
        legacy["ProcMonitorMethod"]="proc";del legacy["Ebpf"]["ModulesPath"]
        self.ctx.write(common.CONFIG,json.dumps(legacy))
        operator=migration.Migration(self.ctx)
        self.assertEqual(operator.apply()["status"],"applied")
        self.assertEqual(json.loads(self.ctx.path(common.CONFIG).read_text())["ProcMonitorMethod"],"proc")  # the operator's method is preserved
        self.assertEqual(json.loads(self.ctx.path(common.CONFIG).read_text())["Ebpf"]["ModulesPath"],common.EBPF_MODULES_PATH)
        operator.rollback()
        for method in ("audit","ebpf"):
            drifted=dict(legacy,ProcMonitorMethod=method)  # ebpf without ModulesPath is not a reference
            self.ctx.write(common.CONFIG,json.dumps(drifted))
            with self.assertRaisesRegex(common.Refusal,"unexpected live config"):
                migration.Migration(self.ctx).check()

    def legacy_config(self, **changes):
        config=json.loads(self.ctx.path(common.LEGACY_REFERENCE).read_text());config.update(changes)
        return config

    def test_proc_fallback_state_with_modules_path_migrates_and_keeps_proc(self):
        self.ctx.write(common.CONFIG,json.dumps(self.legacy_config(ProcMonitorMethod="proc")))
        operator=migration.Migration(self.ctx)
        operator.check()
        self.assertEqual(operator.apply()["status"],"applied")
        applied=json.loads(self.ctx.path(common.CONFIG).read_text())
        self.assertEqual((applied["ProcMonitorMethod"],applied["Ebpf"]["ModulesPath"]),("proc",common.EBPF_MODULES_PATH))
        self.assertEqual(operator.rollback()["status"],"rolled-back")

    def test_unupgraded_proc_without_modules_path_migrates_and_gains_the_pinned_path(self):
        legacy=self.legacy_config(ProcMonitorMethod="proc");del legacy["Ebpf"]["ModulesPath"]
        self.ctx.write(common.CONFIG,json.dumps(legacy))
        self.assertEqual(migration.Migration(self.ctx).apply()["status"],"applied")
        applied=json.loads(self.ctx.path(common.CONFIG).read_text())
        self.assertEqual((applied["ProcMonitorMethod"],applied["Ebpf"]["ModulesPath"]),("proc",common.EBPF_MODULES_PATH))

    def test_migration_still_refuses_modules_path_method_and_garbage_drift(self):
        cases=dict(ebpf_other_path=lambda c:c["Ebpf"].update(ModulesPath="/usr/local/lib/opensnitchd/ebpf"),
                   ebpf_missing_path=lambda c:c["Ebpf"].pop("ModulesPath"),
                   proc_other_path=lambda c:c.update(ProcMonitorMethod="proc",Ebpf=dict(c["Ebpf"],ModulesPath="/x")),
                   audit=lambda c:c.update(ProcMonitorMethod="audit"),
                   missing_method=lambda c:c.pop("ProcMonitorMethod"),
                   garbage=lambda c:c.update(ProcMonitorMethod=["proc"]))
        for name,mutate in cases.items():
            with self.subTest(case=name):
                config=self.legacy_config();mutate(config)
                self.ctx.write(common.CONFIG,json.dumps(config))
                with self.assertRaisesRegex(common.Refusal,"unexpected live config|policy required"):
                    migration.Migration(self.ctx).check()
                with self.assertRaises(common.Refusal):
                    migration.Migration(self.ctx).apply()
                self.assertFalse(self.ctx.path(migration.STATE).exists())

    def migrate_with_script(self, script):
        self.ctx.ebpf_script=list(script)
        clock=FakeClock()
        operator=migration.Migration(self.ctx)
        operator.pause,operator.clock=clock.sleep,clock
        return operator,clock

    def helper_calls(self):
        return [cmd for cmd in self.ctx.commands if cmd==[common.EBPF_CHECK,"--runtime"]]

    def test_apply_settles_while_the_daemon_has_not_loaded_its_modules_yet(self):
        operator,clock=self.migrate_with_script([ZERO_FD,ZERO_FD,ZERO_FD,PASS_RUNTIME])
        record=operator.apply()
        self.assertEqual(record["status"],"applied")
        self.assertEqual(len(self.helper_calls()),5);self.assertEqual(clock.slept,[1,1,1,common.EBPF_CONFIRM_SECONDS])
        self.assertTrue(record["ebpfRuntime"].startswith("PASS:"),record["ebpfRuntime"])
        self.assertNotIn("provisional",record["ebpfRuntime"]);self.assertNotIn("gate A",record["ebpfRuntime"])

    def settled(self, script):
        self.ctx.ebpf_script=list(script);clock=FakeClock()
        return common.ebpf_runtime(self.ctx,common.EBPF_SETTLE_SECONDS,clock.sleep,clock),clock

    def test_a_good_verdict_after_zero_fd_needs_a_confirming_second_run(self):
        result,clock=self.settled([ZERO_FD,PASS_RUNTIME,PASS_RUNTIME])
        self.assertTrue(result.startswith("PASS: "));self.assertEqual(len(self.helper_calls()),3);self.assertEqual(clock.slept,[1,common.EBPF_CONFIRM_SECONDS])

    def test_a_worse_confirming_run_wins(self):
        with self.assertRaisesRegex(common.Refusal,"eBPF runtime check FAIL.*proc fallback"):
            self.settled([ZERO_FD,PASS_RUNTIME,EXPLICIT_FALLBACK])
        partial=("WARN",common.EBPF_PARTIAL_LOG+" partial",0)
        result,_=self.settled([ZERO_FD,PASS_RUNTIME,partial])
        self.assertTrue(result.startswith("WARN: "));self.assertIn(common.EBPF_PARTIAL_LOG,result)

    def test_a_zero_fd_confirming_run_keeps_polling_and_needs_a_new_confirmation(self):
        result,clock=self.settled([ZERO_FD,PASS_RUNTIME,ZERO_FD,PASS_RUNTIME,PASS_RUNTIME])
        self.assertTrue(result.startswith("PASS: "));self.assertEqual(len(self.helper_calls()),5)

    def test_a_first_run_pass_with_no_zero_fd_seen_is_not_confirmed(self):
        result,clock=self.settled([PASS_RUNTIME])
        self.assertTrue(result.startswith("PASS: "));self.assertEqual(len(self.helper_calls()),1);self.assertEqual(clock.slept,[])

    def test_apply_rolls_back_immediately_on_an_explicit_fallback_warning(self):
        original=self.ctx.path(common.CONFIG).read_bytes()
        operator,clock=self.migrate_with_script([ZERO_FD,EXPLICIT_FALLBACK,PASS_RUNTIME])
        with self.assertRaisesRegex(common.Refusal,"failed-restored"):
            operator.apply()
        self.assertEqual(len(self.helper_calls()),2);self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(),original)

    def test_apply_rolls_back_on_any_other_fail_without_polling(self):
        operator,clock=self.migrate_with_script([("FAIL","daemon pid changed during the check; re-run it",1),PASS_RUNTIME])
        with self.assertRaisesRegex(common.Refusal,"failed-restored"):
            operator.apply()
        self.assertEqual(len(self.helper_calls()),1);self.assertEqual(clock.slept,[])

    def test_apply_rolls_back_when_zero_fd_persists_past_the_settle_window(self):
        original=self.ctx.path(common.CONFIG).read_bytes()
        operator,clock=self.migrate_with_script([])
        self.ctx.ebpf_runtime=ZERO_FD
        with self.assertRaisesRegex(common.Refusal,"failed-restored.*holds no"):
            operator.apply()
        self.assertGreaterEqual(sum(clock.slept),common.EBPF_SETTLE_SECONDS);self.assertLess(sum(clock.slept),common.EBPF_SETTLE_SECONDS+5)
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(),original)

    def test_readiness_never_polls_and_the_final_verdict_decides(self):
        self.ctx.system_config();self.ctx.flatpak()
        self.ctx.ebpf_script=[ZERO_FD,PASS_RUNTIME]
        self.refuse_readiness("holds no")
        self.assertEqual(len(self.helper_calls()),1)

    def test_specific_daemon_state_is_reported_before_the_ebpf_verdict(self):
        self.ctx.system_config();self.ctx.flatpak()
        self.ctx.ebpf_runtime=("FAIL","silent /proc fallback: MainPID 0",1)
        self.ctx.properties["opensnitch.service"]["MainPID"]="0"
        self.refuse_readiness("patched daemon not active")
        self.assertEqual(self.helper_calls(),[])

    def test_runtime_check_timeout_is_a_refusal(self):
        self.ctx.system_config();self.ctx.flatpak()
        self.ctx.ebpf_hang=True
        self.refuse_readiness("timed out")

    def test_helper_reason_constants_match_the_helper_script(self):
        helper=load("ebpf_check_constants",LIBEXEC/"bazzite-tower-opensnitch-ebpf-check")
        self.assertEqual(common.EBPF_PARTIAL_LOG,helper.PARTIAL_LOG)
        self.assertIn(common.EBPF_PROG_LINK,common.EBPF_NO_PROGRAMS);self.assertEqual(common.EBPF_PROG_LINK,helper.BPF_PROG_LINK)
        verdict,reason=helper.decide(method="ebpf",config="c",log="l",pid=1,problem=None,count=0,fallback=0,partial=0,log_readable=True,covered=True,started_label="x",programs=[],floor=1)
        self.assertEqual(verdict,"FAIL");self.assertIn(common.EBPF_NO_PROGRAMS,reason)
        verdict,reason=helper.decide(method="ebpf",config="c",log="l",pid=1,problem=None,count=3,fallback=0,partial=1,log_readable=True,covered=True,started_label="x",programs=[],floor=1)
        self.assertEqual(verdict,"WARN");self.assertIn(repr(common.EBPF_PARTIAL_LOG),reason)
        verdict,reason=helper.decide(method="ebpf",config="c",log="l",pid=1,problem=None,count=0,fallback=1,partial=0,log_readable=True,covered=True,started_label="x",programs=[],floor=1)
        self.assertNotIn(common.EBPF_NO_PROGRAMS,reason)

    def test_read_only_migration_check_no_journal_or_unit_mutation(self):
        migration.Migration(self.ctx).check()
        self.assertFalse(self.ctx.path(migration.STATE).exists())
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_activation_failure_restores_exact_baseline(self):
        original=self.ctx.path(common.CONFIG).read_bytes();states=copy.deepcopy(self.ctx.states)
        self.ctx.fail_start=common.SERVICE
        operator=migration.Migration(self.ctx)
        with self.assertRaisesRegex(common.Refusal,"failed-restored"):
            operator.apply()
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(),original)
        self.assertEqual(self.ctx.states,states)
        self.assertEqual(json.loads(operator.current.read_text())["status"],"failed-restored")

    def test_concurrent_policy_edit_is_not_overwritten_on_failure(self):
        self.ctx.fail_start=common.SERVICE;self.ctx.drift_on_start=True
        operator=migration.Migration(self.ctx)
        with self.assertRaisesRegex(common.Refusal,"recovery-required"):
            operator.apply()
        self.assertEqual(json.loads(self.ctx.path(common.CONFIG).read_text())["DefaultAction"],"deny")
        with self.assertRaisesRegex(common.Refusal,"rollback refuses"):
            operator.rollback()

    def publication_edit(self, edit):
        real = migration.exchange_files
        fired = False
        def exchange(left, right):
            nonlocal fired
            if not fired and Path(right) == self.ctx.path(common.CONFIG):
                fired = True
                edit()
            return real(left, right)
        return mock.patch.object(migration, "exchange_files", side_effect=exchange)

    def assert_retained_policy(self, operator, expected):
        record = json.loads(operator.current.read_text())
        self.assertEqual(record["status"], "recovery-required")
        retained = Path(record["recoveryFile"])
        self.assertEqual(retained.read_bytes(), expected)
        self.assertEqual(retained.parent, operator.directory)
        self.assertEqual(self.ctx.states["opensnitch.service"]["active"], "inactive")
        with self.assertRaisesRegex(common.Refusal, "manual recovery"):
            operator.rollback()
        return retained

    def test_patched_daemon_immutable_artifact_tampering_refuses(self):
        self.ctx.system_config()
        for name in (common.DAEMON,common.DAEMON_CANDIDATE,common.DAEMON_PATCH):
            with self.subTest(name=name):
                original=self.ctx.path(name).read_bytes();self.ctx.path(name).write_bytes(b"unreviewed artifact")
                self.refuse_readiness("patched daemon artifact hash")
                self.ctx.path(name).write_bytes(original)
        self.ctx.daemon_proof_failure=True
        self.refuse_readiness("command failed")

    def test_patched_daemon_wrong_manifest_or_staging_only_proof_refuses(self):
        self.ctx.system_config();original=copy.deepcopy(self.ctx.daemon_manifest)
        variants=[]
        for mutate in (lambda m:m["source"].update(commit="f"*40),lambda m:m["binary"].update(version="1.8.0"),lambda m:m["binary"].update(path="/tmp/daemon"),lambda m:m["patch"].update(path="/tmp/patch")):
            changed=copy.deepcopy(original);mutate(changed);variants.append(changed)
        for changed in variants:
            self.ctx.path(common.DAEMON_MANIFEST).write_text(json.dumps(changed))
            with self.assertRaises(common.Refusal):common.runtime_readiness(self.ctx)
        self.ctx.path(common.DAEMON_MANIFEST).write_text(json.dumps(original))
        self.ctx.daemon_proof["installedBinaryChecked"]=False
        self.refuse_readiness("did not establish installed patched")
        self.ctx.daemon_proof["installedBinaryChecked"]=True
        for version in ("1.8.0", "1.9.0-unreviewed"):
            self.ctx.daemon_version=version
            self.refuse_readiness("patched daemon version")

    def test_actual_daemon_pid_path_hash_uid_and_exec_contract_refuse_drift(self):
        self.ctx.system_config()
        daemon=self.ctx.properties["opensnitch.service"]
        daemon["MainPID"]="0";self.refuse_readiness("daemon not active");daemon["MainPID"]="501"
        daemon["ExecStart"]="{ path=/tmp/daemon ; argv[]=/tmp/daemon ; }";self.refuse_readiness("daemon ExecStart");daemon["ExecStart"]="{ path=/usr/bin/opensnitchd ; argv[]=/usr/bin/opensnitchd ; }"
        self.ctx.daemon_process_path="/usr/bin/opensnitchd (deleted)";self.refuse_readiness("daemon executable path");self.ctx.daemon_process_path=common.DAEMON
        proc=self.ctx.path("/proc/501");(proc/"exe").unlink();old=self.ctx.write("/old-running-daemon","old unrepaired image");(proc/"exe").symlink_to(old)
        self.refuse_readiness("daemon executable hash")
        (proc/"exe").unlink();(proc/"exe").symlink_to("../../usr/bin/opensnitchd")
        (proc/"status").write_text("Uid:\t1000\t1000\t1000\t1000\n");self.refuse_readiness("root NFQUEUE account")

    def test_stopped_daemon_argv_override_refuses_before_migration(self):
        self.ctx.states["opensnitch.service"]["active"]="inactive"
        self.ctx.properties["opensnitch.service"]["MainPID"]="0"
        self.ctx.properties["opensnitch.service"]["ExecStart"]="{ path=/usr/bin/opensnitchd ; argv[]=/usr/bin/opensnitchd -config-file /tmp/deny.json ; ignore_errors=no ; }"
        original=self.ctx.path(common.CONFIG).read_bytes()
        with self.assertRaisesRegex(common.Refusal,"CLI config/IPC/policy overrides"):
            migration.Migration(self.ctx).apply()
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(),original)
        self.assertFalse(self.ctx.path(migration.STATE).exists())
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_live_daemon_argv_only_drift_refuses(self):
        self.ctx.system_config()
        self.ctx.path("/proc/501/cmdline").write_bytes(common.DAEMON.encode()+b"\0-config-file\0/tmp/deny.json\0")
        self.refuse_readiness("command-line config/IPC/policy override")
        self.ctx.path("/proc/501/cmdline").write_bytes(common.DAEMON.encode()+b"\0")
        self.ctx.properties["opensnitch.service"]["ExecStart"]="{ path=/usr/bin/opensnitchd ; argv[]=/usr/bin/opensnitchd -ui-socket unix:/tmp/legacy.sock ; }"
        self.refuse_readiness("CLI config/IPC/policy overrides")

    def test_missing_daemon_manifest_fails_migration_before_mutation(self):
        self.ctx.path(common.DAEMON_MANIFEST).unlink()
        with self.assertRaises((FileNotFoundError,common.Refusal)):migration.Migration(self.ctx).apply()
        self.assertFalse(self.ctx.path(migration.STATE).exists())
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_operator_edit_between_preflight_and_baseline_capture_refuses(self):
        operator=migration.Migration(self.ctx);real=operator.check
        config=json.loads(self.ctx.path(common.CONFIG).read_text());config["DefaultAction"]="deny"
        edited=(json.dumps(config)+"\n").encode()
        def checked_then_edited():
            result=real()
            self.ctx.path(common.CONFIG).write_bytes(edited)
            return result
        with mock.patch.object(operator,"check",side_effect=checked_then_edited):
            with self.assertRaisesRegex(common.Refusal,"between preflight and baseline capture"):
                operator.apply()
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(),edited)
        self.assertFalse(operator.current.exists())
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_apply_final_publication_boundary_preserves_operator_edit(self):
        operator = migration.Migration(self.ctx)
        config = json.loads(self.ctx.path(common.CONFIG).read_text());config["DefaultAction"]="deny"
        edited = (json.dumps(config)+"\n").encode()
        with self.publication_edit(lambda: self.ctx.path(common.CONFIG).write_bytes(edited)):
            with self.assertRaisesRegex(common.Refusal, "recovery-required"):
                operator.apply()
        self.assert_retained_policy(operator, edited)
        self.assertFalse(any(cmd[:2]==["systemctl","start"] for cmd in self.ctx.commands))

    def test_rollback_final_publication_boundary_preserves_operator_edit(self):
        operator = migration.Migration(self.ctx);operator.apply()
        config = json.loads(self.ctx.path(common.CONFIG).read_text());config["DefaultAction"]="deny"
        edited = (json.dumps(config)+"\n").encode()
        count = len(self.ctx.commands)
        with self.publication_edit(lambda: self.ctx.path(common.CONFIG).write_bytes(edited)):
            with self.assertRaises(migration.PublicationDrift):
                operator.rollback()
        self.assert_retained_policy(operator, edited)
        self.assertFalse(any(cmd[:2]==["systemctl","start"] for cmd in self.ctx.commands[count:]))

    def test_failed_activation_recovery_boundary_preserves_operator_edit(self):
        operator = migration.Migration(self.ctx);self.ctx.fail_start=common.SERVICE
        real = migration.exchange_files
        calls = 0
        edited = b'{"DefaultAction":"deny","operator":"recovery-boundary"}\n'
        def exchange(left, right):
            nonlocal calls
            calls += 1
            if calls==2:
                self.ctx.path(common.CONFIG).write_bytes(edited)
            return real(left, right)
        with mock.patch.object(migration, "exchange_files", side_effect=exchange):
            with self.assertRaisesRegex(common.Refusal, "recovery-required"):
                operator.apply()
        self.assert_retained_policy(operator, edited)

    def test_atomic_exchange_unavailable_refuses_before_activation(self):
        original=self.ctx.path(common.CONFIG).read_bytes()
        operator=migration.Migration(self.ctx)
        with mock.patch.object(migration, "exchange_files", side_effect=OSError(95,"unsupported")):
            with self.assertRaises(common.Refusal):
                operator.apply()
        self.assertEqual(self.ctx.path(common.CONFIG).read_bytes(), original)
        self.assertFalse(any(cmd[:2]==["systemctl","start"] for cmd in self.ctx.commands))

    def test_drift_refuses_before_mutation_or_journal(self):
        config=json.loads(self.ctx.path(common.CONFIG).read_text());config["DefaultDuration"]="always";self.ctx.write(common.CONFIG,json.dumps(config))
        with self.assertRaisesRegex(common.Refusal,"config/policy/address drift"):
            migration.Migration(self.ctx).apply()
        self.assertFalse(self.ctx.path(migration.STATE).exists())
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands))

    def test_rollback_refuses_later_policy_edit(self):
        operator=migration.Migration(self.ctx);operator.apply()
        config=json.loads(self.ctx.path(common.CONFIG).read_text());config["DefaultAction"]="deny";self.ctx.write(common.CONFIG,json.dumps(config))
        count=len(self.ctx.commands)
        with self.assertRaisesRegex(common.Refusal,"rollback refuses"):
            operator.rollback()
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands[count:]))

    def test_rollback_refuses_enablement_drift(self):
        operator=migration.Migration(self.ctx);operator.apply();self.ctx.states[common.SOCKETS[0]]["enabled"]="disabled"
        with self.assertRaisesRegex(common.Refusal,"enablement changed"):
            operator.rollback()

    def test_journal_symlink_refuses_without_mutation(self):
        destination=self.ctx.path(migration.STATE);destination.parent.mkdir(parents=True);destination.symlink_to(self.ctx.path("/var/home/gate"))
        with self.assertRaisesRegex(common.Refusal,"journal directory"):
            migration.Migration(self.ctx).apply()
        self.assertFalse(any(cmd[:2] in (["systemctl","start"],["systemctl","stop"]) for cmd in self.ctx.commands))


class CommandResolution(unittest.TestCase):
    """Privileged helpers run by fixed absolute path with a minimal environment."""

    def spawn(self, argv, **kwargs):
        calls = []
        def fake_run(call, **options):
            calls.append((call, options))
            return subprocess.CompletedProcess(call, 0, "", "")
        with mock.patch.object(common.subprocess, "run", fake_run), mock.patch.object(common.os, "access", return_value=True):
            common.Context().command(argv, **kwargs)
        return calls[0]

    def test_every_bare_name_resolves_to_a_fixed_absolute_path(self):
        self.assertEqual(set(common.COMMANDS), {"flatpak", "systemctl", "ss", "busctl", "getent", "python3", "systemd-run"})
        for name, path in common.COMMANDS.items():
            with self.subTest(name=name):
                call, _ = self.spawn([name, "x"])
                self.assertEqual(call, [path, "x"])
                self.assertTrue(path.startswith(("/usr/bin/", "/usr/sbin/")))

    def test_environment_is_minimal_and_ignores_caller_environment(self):
        hostile = dict(PATH="/tmp/evil", LD_PRELOAD="/tmp/evil.so", LD_LIBRARY_PATH="/tmp", PYTHONPATH="/tmp", PYTHONSTARTUP="/tmp/s", LANG="de_DE.UTF-8", LC_ALL="de_DE.UTF-8")
        with mock.patch.dict(common.os.environ, hostile):
            _, options = self.spawn(["flatpak", "--version"])
        self.assertEqual(options["env"], dict(PATH="/usr/sbin:/usr/bin", LC_ALL="C"))

    def test_absolute_argv0_is_kept_and_unknown_bare_name_refuses(self):
        call, options = self.spawn([common.BINARY, "--version"])
        self.assertEqual(call, [common.BINARY, "--version"])
        self.assertEqual(options["env"], dict(PATH="/usr/sbin:/usr/bin", LC_ALL="C"))
        with self.assertRaisesRegex(common.Refusal, "not a trusted command"):
            self.spawn(["curl", "x"])

    def test_missing_trusted_command_fails_closed_with_clear_message(self):
        with mock.patch.object(common.os, "access", return_value=False), mock.patch.object(common.subprocess, "run") as run:
            with self.assertRaisesRegex(common.Refusal, r"required command missing: /usr/bin/flatpak"):
                common.Context().command(["flatpak", "--version"])
        run.assert_not_called()

    def test_path_planted_fake_is_never_executed(self):
        with tempfile.TemporaryDirectory(prefix="sw-planted-") as temp:
            marker = Path(temp)/"ran"
            for name in ("flatpak", "ss"):
                fake = Path(temp)/name
                fake.write_text("#!/bin/sh\ntouch "+str(marker)+"\necho Flatpak 1.18.1\n");fake.chmod(0o755)
            with mock.patch.dict(common.os.environ, dict(PATH=temp+":"+common.os.environ.get("PATH", ""))):
                checked = 0
                for name, argv in (("flatpak", ["flatpak", "--version"]), ("ss", ["ss", "-H", "-ltn"])):
                    with self.subTest(command=name):
                        if not common.os.access(common.COMMANDS[name], common.os.X_OK):
                            self.skipTest(common.COMMANDS[name]+" is not installed on this host")
                        checked += 1
                        try:
                            common.Context().command(argv, okay=(0, 1, 2))
                        except (common.Refusal, OSError):
                            pass
                        self.assertFalse(marker.exists(), "a PATH-planted command was executed: "+name)
                if not checked:
                    self.skipTest("no trusted helper is installed on this host")

    def test_root_entry_scripts_run_isolated_from_caller_python_environment(self):
        for name in ("readiness", "migrate", "deny", "resources"):
            with self.subTest(name=name):
                first = (LIBEXEC/("bazzite-tower-snitchwatch-"+name)).read_text().splitlines()[0]
                self.assertEqual(first, "#!/usr/bin/python3 -I")

    def test_planted_pythonpath_module_is_not_imported_by_readiness(self):
        if not os.access("/usr/bin/python3", os.X_OK):
            self.skipTest("/usr/bin/python3 is not installed on this host")
        with tempfile.TemporaryDirectory(prefix="sw-pythonpath-") as temp:
            plant, bindir = Path(temp)/"plant", Path(temp)/"bin"
            plant.mkdir();bindir.mkdir()
            marker = Path(temp)/"imported"
            (plant/"json.py").write_text("open("+repr(str(marker))+", 'w').close()\n")
            script = bindir/"bazzite-tower-snitchwatch-readiness"
            script.write_text((LIBEXEC/"bazzite-tower-snitchwatch-readiness").read_text())
            script.chmod(0o755)
            (bindir/"bazzite-tower-snitchwatch-common.py").write_text((LIBEXEC/"bazzite-tower-snitchwatch-common.py").read_text())
            result = subprocess.run([str(script)], env=dict(PATH="/usr/bin:/bin", PYTHONPATH=str(plant), PYTHONDONTWRITEBYTECODE="1"),
                                    capture_output=True, text=True, timeout=30, cwd=temp)
            # Isolated imports succeed; the non-root run then stops at the root check.
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("NOT READY: all-UID inspection requires explicit root", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(marker.exists(), "PYTHONPATH module was imported by a root entry script")


if __name__ == "__main__":
    unittest.main(verbosity=2)
