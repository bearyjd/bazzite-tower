#!/usr/bin/env python3
"""Offline tests for scripts/tower-acceptance.sh: stubbed commands, fixture root.

The script gets a PATH that holds only the stubs and the few real tools it
needs, so nothing here reads the machine running the test.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/tower-acceptance.sh'
BOOTED = 'sha256:' + 'a' * 64
STAGED = 'sha256:' + 'b' * 64
SOCKET = '/run/snitchwatch/opensnitchd.sock'
REAL_TOOLS = ('bash', 'jq', 'timeout', 'python3', 'cat', 'uname')
EBPF_PASS = 'RESULT: PASS: 17 fds'

SYSTEMCTL = '''#!/bin/bash
[[ $1 == show ]] || { echo "systemctl $*" >>"$STUB/forbidden"; exit 99; }
[[ -e $STUB/systemctl.fail ]] && exit 1
if [[ -e $STUB/unit.$2 ]]; then cat "$STUB/unit.$2"; exit 0; fi
printf 'Result=success\\nLoadState=loaded\\nActiveState=active\\n'
case $2 in
    *.socket) printf 'SubState=listening\\nUnitFileState=enabled\\n' ;;
    opensnitch.service) printf 'SubState=running\\nNRestarts=0\\nUnitFileState=enabled\\n' ;;
    *) printf 'SubState=running\\nNRestarts=0\\nUnitFileState=disabled\\n' ;;
esac
'''


def stub(name):
    return f'#!/bin/bash\n[[ -e $STUB/{name}.fail ]] && exit 1\ncat "$STUB/{name}.out"\n'


def deployment(digest, booted=False, staged=False):
    return {'booted': booted, 'staged': staged, 'version': '45.1',
            'container-image-reference': 'ostree-image-signed:docker://example.invalid/x:y',
            'container-image-reference-digest': digest}


class Acceptance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'root'
        self.stub = Path(temp.name) / 'stub'
        self.bin = Path(temp.name) / 'bin'
        self.stub.mkdir()
        self.bin.mkdir()
        for tool in REAL_TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        for name in ('rpm-ostree', 'ss', 'flatpak'):
            self.command(name, stub(name))
        self.command('systemctl', SYSTEMCTL)
        self.command('id', '#!/bin/bash\ncat "$STUB/uid"\n')
        self.command('sudo', '#!/bin/bash\necho "sudo $*" >>"$STUB/forbidden"\nexit 99\n')

        self.deployments(deployment(STAGED, staged=True), deployment(BOOTED, booted=True))
        self.put('ss.out', f'u_str 0 0 {SOCKET} 1 * 2\n')
        self.put('flatpak.out', 'org.snitchwatch.Snitchwatch\tr1\tabc123\norg.other.App\tstable\tdef\n')
        self.put('uid', '1000\n')

        share = 'usr/share/snitchwatch/'
        self.file('usr/share/bazzite-tower/snitchwatch-bridge-profile', 'system\n')
        self.file(share + 'system-bridge-manifest.json', json.dumps({'source': {'commit': 'bridgecommit'}}))
        self.file(share + 'system-daemon-manifest.json',
                  json.dumps({'source': {'commit': 'daemoncommit'}, 'patch': {'sha256': 'patchsum'}}))
        self.verifier('manifest', {'profile': 'system'})
        self.verifier('daemon', {'profile': 'system', 'installedBinaryChecked': True})
        self.file('etc/opensnitchd/default-config.json',
                  json.dumps({'DefaultAction': 'allow', 'ProcMonitorMethod': 'ebpf'}))
        self.file('proc/sys/kernel/random/boot_id', 'boot-1\n')
        self.snapshot()
        self.ebpf(EBPF_PASS, 0)

    def command(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def put(self, name, text):
        (self.stub / name).write_text(text)

    def file(self, relative, text, mode=0o644):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)

    def deployments(self, *items):
        self.put('rpm-ostree.out', json.dumps({'deployments': list(items)}))

    def verifier(self, which, result=None, error=None, code=1):
        body = (f'import sys\nprint({error!r}, file=sys.stderr)\nsys.exit({code})\n' if error
                else f'print({json.dumps(json.dumps(result))})\n')
        self.file(f'usr/libexec/snitchwatch/verify-system-{which}.py', body)

    def snapshot(self, boot='boot-1', pending=False, expired=False):
        self.file('run/snitchwatch/deny-status.json', json.dumps(
            {'bootId': boot, 'pending': pending, 'expired': expired, 'defaultAction': 'allow'}))

    def ebpf(self, line, code):
        self.file('usr/libexec/bazzite-tower-opensnitch-ebpf-check',
                  f'#!/bin/bash\necho detail\necho {line!r}\nexit {code}\n', 0o755)

    def run_script(self, code, *lines):
        env = {'PATH': str(self.bin), 'STUB': str(self.stub),
               'TOWER_ACCEPTANCE_ROOT': str(self.root), 'LC_ALL': 'C'}
        done = subprocess.run([str(self.bin / 'bash'), str(SCRIPT)], env=env, text=True,
                              capture_output=True, timeout=60)
        out = done.stdout
        self.assertEqual(done.returncode, code, out + done.stderr)
        self.assertEqual(done.stderr, '')
        self.assertFalse((self.stub / 'forbidden').exists(), 'sudo or a mutating systemctl verb ran')
        self.assertIn('TEST ROOT', out)
        for line in lines:
            self.assertRegex(out, '(?m)^' + line)
        return out

    def test_healthy_unprivileged_run_is_incomplete_not_passed(self):
        out = self.run_script(
            2, f'INFO     booted image {BOOTED} version 45.1', f'INFO     staged image {STAGED}',
            'INFO     bridge source commit bridgecommit', 'INFO     daemon source commit daemoncommit',
            'INFO     daemon patch sha256 patchsum', 'INFO     GUI Flatpak installed: branch r1 commit abc123',
            'PASS     installed bridge', 'PASS     installed daemon', 'PASS     opensnitch.service',
            'PASS     snitchwatch-system-bridge-gui.socket', 'PASS     a client is connected',
            'UNKNOWN  eBPF runtime needs root', '== Summary: 0 FAIL, 1 UNKNOWN, 0 WARN')
        self.assertNotIn('org.other.App', out)
        for manual in ('Reconnect:', 'Replacement:', 'Rule edit, same count:', 'Refused list update:'):
            self.assertIn(manual, out)

    def test_root_run_cannot_report_the_desktop_users_gui(self):
        self.put('uid', '0\n')
        out = self.run_script(2, 'PASS     eBPF runtime: 17 fds', 'UNKNOWN  GUI Flatpak revisions: run without sudo',
                              '== Summary: 0 FAIL, 1 UNKNOWN, 0 WARN')
        self.assertNotIn('GUI Flatpak installed', out)

    def test_ebpf_results(self):
        self.put('uid', '0\n')
        cases = (('RESULT: WARN: proc fallback', 0, 2, 'WARN     eBPF runtime: proc fallback'),
                 ('RESULT: FAIL: silent /proc fallback', 1, 1, 'FAIL     eBPF runtime: silent /proc fallback'),
                 ('RESULT: PASS: ignored', 1, 2, 'UNKNOWN  eBPF runtime: no usable RESULT line'),
                 ('nothing', 0, 2, 'UNKNOWN  eBPF runtime: no usable RESULT line'))
        for line, helper_rc, code, expected in cases:
            with self.subTest(line=line, helper_rc=helper_rc):
                self.ebpf(line, helper_rc)
                self.run_script(code, expected)

    def test_no_staged_deployment_is_a_fact_not_an_unknown(self):
        self.deployments(deployment(BOOTED, booted=True))
        self.run_script(2, 'INFO     staged image: none', '== Summary: 0 FAIL, 1 UNKNOWN, 0 WARN')

    def test_missing_digest_is_unknown_and_the_ostree_manifest_digest_is_a_fallback(self):
        entry = deployment(BOOTED, booted=True)
        del entry['container-image-reference-digest']
        self.deployments(entry)
        self.run_script(2, 'UNKNOWN  booted image digest is not reported')
        entry['base-commit-meta'] = {'ostree.manifest-digest': BOOTED}
        self.deployments(entry)
        self.run_script(2, f'INFO     booted image {BOOTED}')

    def test_unreadable_deployment_status(self):
        for text, expected in (('{not json', 'UNKNOWN  booted and staged images: .*not understood'),
                               ('{}', 'UNKNOWN  booted and staged images: .*not understood'),
                               ('{"deployments": []}', 'UNKNOWN  expected one booted deployment, found 0')):
            with self.subTest(text=text):
                self.put('rpm-ostree.out', text)
                self.run_script(2, expected)

    def test_large_status_document_is_piped(self):
        entry = deployment(BOOTED, booted=True)
        entry['packages'] = ['x' * 100] * 4000
        self.deployments(entry)
        self.run_script(2, f'INFO     booted image {BOOTED}')

    def test_failing_commands_are_unknown(self):
        cases = {'rpm-ostree': 'UNKNOWN  booted and staged images',
                 'systemctl': 'UNKNOWN  opensnitch.service: systemctl show failed',
                 'ss': 'UNKNOWN  connection on',
                 'flatpak': 'UNKNOWN  GUI Flatpak revisions'}
        for name, expected in cases.items():
            with self.subTest(command=name):
                self.put(name + '.fail', '')
                self.run_script(2, expected)
                (self.stub / (name + '.fail')).unlink()

    def test_missing_commands_are_unknown(self):
        # Root baseline has no UNKNOWN, so each one counted comes from the missing tool.
        self.put('uid', '0\n')
        for name in ('rpm-ostree', 'systemctl', 'ss', 'flatpak', 'id'):
            with self.subTest(command=name):
                saved = (self.bin / name).read_text()
                (self.bin / name).unlink()
                # A missing `id` must not be taken for root.
                out = self.run_script(2)
                self.assertRegex(out, r'(?m)^== Summary: 0 FAIL, [1-9]')
                self.command(name, saved)

    def test_unit_states(self):
        cases = (
            ('opensnitch.service', 'LoadState=not-found\nActiveState=inactive\n', 1, 'FAIL'),
            ('opensnitch.service', 'LoadState=loaded\nActiveState=failed\nSubState=failed\nResult=exit-code\n', 1, 'FAIL'),
            ('opensnitch.service', 'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\nNRestarts=3\n', 1, 'FAIL'),
            ('opensnitch.service', 'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\n', 2, 'UNKNOWN'),
            ('opensnitch.service', '', 2, 'UNKNOWN'),
            ('opensnitch.service', 'LoadState=masked\nActiveState=active\nSubState=running\nResult=success\nNRestarts=0\n', 1, 'FAIL'),
            ('snitchwatch-system-bridge-gui.socket', 'LoadState=loaded\nActiveState=active\nSubState=listening\nResult=success\nUnitFileState=disabled\n', 1, 'FAIL'),
        )
        for unit, text, code, level in cases:
            with self.subTest(unit=unit, text=text):
                self.put('unit.' + unit, text)
                self.run_script(code, f'{level} +{unit}:')
                (self.stub / ('unit.' + unit)).unlink()

    def unit(self, name, **changes):
        state = {'LoadState': 'loaded', 'ActiveState': 'active', 'Result': 'success', 'NRestarts': '0',
                 'SubState': 'listening' if name.endswith('.socket') else 'running', 'UnitFileState': 'enabled'}
        state.update(changes)
        self.put('unit.' + name, ''.join(f'{k}={v}\n' for k, v in state.items()))

    def test_each_unit_is_checked_and_each_property_matters(self):
        cases = [('snitchwatch-system-bridge.service', {'ActiveState': 'failed'}, 'FAIL'),
                 ('snitchwatch-system-bridge-grpc.socket', {'ActiveState': 'inactive'}, 'FAIL'),
                 ('snitchwatch-system-bridge-grpc.socket', {'UnitFileState': ''}, 'UNKNOWN'),
                 ('snitchwatch-system-bridge.service', {'SubState': 'exited'}, 'FAIL'),
                 ('snitchwatch-system-bridge.service', {'Result': 'exit-code'}, 'FAIL'),
                 ('opensnitch.service', {'UnitFileState': 'disabled'}, 'FAIL')]
        for name, changes, verdict in cases:
            with self.subTest(name=name, changes=changes):
                self.unit(name, **changes)
                self.run_script(1 if verdict == 'FAIL' else 2, f'{verdict} +{name}:')
                (self.stub / ('unit.' + name)).unlink()

    def test_verifier_timeout_is_unknown(self):
        self.verifier('manifest', error='slow', code=124)
        self.run_script(2, 'UNKNOWN  installed bridge')

    def test_verifier_success_without_the_expected_result_is_unknown(self):
        self.verifier('manifest', {'profile': 'none'})
        self.run_script(2, 'UNKNOWN  installed bridge')

    def test_two_staged_deployments_are_unknown(self):
        self.deployments(deployment(STAGED, staged=True), deployment(STAGED, staged=True),
                         deployment(BOOTED, booted=True))
        self.run_script(2, 'UNKNOWN  expected at most one staged')

    def test_dockerenv_alone_counts_as_a_container(self):
        self.file('.dockerenv', '')
        self.run_script(2, 'UNKNOWN  running inside a container')

    def test_no_connected_peer_fails(self):
        self.put('ss.out', '')
        self.run_script(1, 'FAIL     no established connection')

    def test_verifier_mismatch_fails_and_unreadable_is_unknown(self):
        self.verifier('daemon', error='system-daemon: daemon binary differs from pin')
        self.run_script(1, 'FAIL     installed daemon: verifier refused')
        self.verifier('daemon', error="system-daemon: [Errno 13] Permission denied: '/x'")
        self.run_script(2, 'UNKNOWN  installed daemon: verifier could not run or read')
        self.verifier('daemon', {'profile': 'system', 'installedBinaryChecked': False})
        self.run_script(2, 'UNKNOWN  installed daemon: verifier exited 0 without')
        (self.root / 'usr/libexec/snitchwatch/verify-system-daemon.py').unlink()
        self.run_script(2, 'UNKNOWN  installed daemon: verifier .* is not readable')

    def test_deny_snapshot(self):
        for kwargs, code, expected in (
                ({'boot': 'boot-0'}, 2, 'UNKNOWN  deny status snapshot is not from this boot'),
                ({'pending': True}, 2, 'UNKNOWN  a deny trial is pending'),
                ({'pending': True, 'expired': True}, 1, 'FAIL     deny trial expired')):
            with self.subTest(**kwargs):
                self.snapshot(**kwargs)
                self.run_script(code, expected)
        (self.root / 'run/snitchwatch/deny-status.json').unlink()
        self.run_script(2, 'UNKNOWN  deny status snapshot is missing')

    def test_unreadable_files_are_unknown(self):
        for relative, expected in (
                ('usr/share/bazzite-tower/snitchwatch-bridge-profile', 'UNKNOWN  image Snitchwatch profile'),
                ('usr/share/snitchwatch/system-bridge-manifest.json', 'UNKNOWN  bridge source commit'),
                ('etc/opensnitchd/default-config.json', 'UNKNOWN  on-disk daemon config')):
            with self.subTest(file=relative):
                path = self.root / relative
                saved = path.read_text()
                path.unlink()
                self.run_script(2, expected)
                self.file(relative, saved)

    def test_wrong_profile_fails(self):
        self.file('usr/share/bazzite-tower/snitchwatch-bridge-profile', 'none\n')
        self.run_script(1, "FAIL     image Snitchwatch profile is 'none'")

    def test_inside_a_container_nothing_is_reported(self):
        self.file('run/.containerenv', '')
        out = self.run_script(2, 'UNKNOWN  running inside a container')
        self.assertNotIn('PASS', out)

    def test_arguments_are_refused(self):
        done = subprocess.run([str(SCRIPT), '--fix'], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 64)


if __name__ == '__main__':
    unittest.main()
