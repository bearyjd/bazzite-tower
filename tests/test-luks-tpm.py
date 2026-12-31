#!/usr/bin/env python3
"""Offline tests for bazzite-tower-luks-tpm: no TPM, no LUKS volume, no root needed."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'system_files/usr/libexec/bazzite-tower-luks-tpm'
RECIPES = ROOT / 'system_files/usr/share/ublue-os/just/60-custom.just'
A = '94bb8ac3-b999-41fe-8e9a-ff4b5d7da3f3'
B = 'ec85f6b2-1799-4a81-a16c-fb0959ec572e'


def load():
    loader = importlib.machinery.SourceFileLoader('luks_tpm', str(HELPER))
    spec = importlib.util.spec_from_loader('luks_tpm', loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def header(tpm=False, passphrase=True, recovery=True):
    slots, tokens = {}, {}
    if passphrase:
        slots['0'] = {}
    if recovery:
        slots['1'] = {}
    if tpm:
        slots['2'] = {}
        tokens['0'] = {'type': 'systemd-tpm2', 'keyslots': ['2'], 'tpm2-pcrs': [7], 'tpm2-pin': False}
    return {'keyslots': slots, 'tokens': tokens}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.mod = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.mod.ROOT = str(root)
        (root / 'proc').mkdir()
        (root / 'dev/disk/by-uuid').mkdir(parents=True)
        (root / 'dev/tpmrm0').write_text('')
        for u in (A, B):
            (root / 'dev/disk/by-uuid' / u).write_text('')
        self.root = root
        self.cmdline(f'quiet rd.luks.uuid=luks-{A} rd.luks.uuid=luks-{B} rw')
        self.headers = {A: header(), B: header()}
        self.luks2 = {A: True, B: True}
        self.enroll_rc = {}
        self.dump_rc = {}
        self.journal_rc = 0
        self.calls = []
        self.journal = ''
        self.euid = 0
        self.tty = True
        self.answer = 'yes'
        for patcher in (
            mock.patch.object(self.mod, 'run', self.fake_run),
            mock.patch.object(self.mod.os, 'geteuid', lambda: self.euid),
            mock.patch.object(self.mod.sys.stdin, 'isatty', lambda: self.tty),
            mock.patch('builtins.input', lambda prompt='': self.answer),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def cmdline(self, text):
        (self.root / 'proc/cmdline').write_text(text)

    def uuid_of(self, dev):
        return Path(dev).name

    def fake_run(self, argv, **kwargs):
        self.calls.append(list(argv))
        prog, dev = Path(argv[0]).name, argv[-1]
        done = lambda rc=0, out='': subprocess.CompletedProcess(argv, rc, out, '')
        if prog == 'cryptsetup' and argv[1] == 'isLuks':
            return done(0 if self.luks2[self.uuid_of(dev)] else 1)
        if prog == 'cryptsetup' and argv[1] == 'luksDump':
            header_ = self.headers[self.uuid_of(dev)]
            text = header_ if isinstance(header_, str) else json.dumps(header_)
            return done(self.dump_rc.get(self.uuid_of(dev), 0), text)
        if prog == 'journalctl':
            return done(self.journal_rc, self.journal)
        if prog == 'systemd-cryptenroll':
            return done(self.enroll_rc.get(self.uuid_of(dev), 0))
        raise AssertionError(f'unexpected command {argv}')

    def enroll_calls(self):
        return [c for c in self.calls if c[0] == 'systemd-cryptenroll']

    def go(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.mod.main(['helper', *args])
        return rc, out.getvalue(), err.getvalue()


class Discovery(Fixture):
    def test_every_volume_on_the_command_line_is_found_once(self):
        self.cmdline(f'rd.luks.uuid=luks-{A} rd.luks.uuid={B} rd.luks.uuid=luks-{A}')
        self.assertEqual(self.mod.volumes(self.cmdline_text()), [A, B])

    def cmdline_text(self):
        return (self.root / 'proc/cmdline').read_text()

    def test_a_malformed_uuid_is_refused(self):
        with self.assertRaises(self.mod.Fail):
            self.mod.volumes('rd.luks.uuid=luks-../../etc/passwd')

    def test_no_volume_is_an_error(self):
        with self.assertRaises(self.mod.Fail):
            self.mod.volumes('quiet rw')


class Status(Fixture):
    def test_reports_enrolled_and_missing_keys_and_changes_nothing(self):
        self.headers[B] = header(tpm=True)
        rc, out, _ = self.go('status')
        self.assertEqual(rc, 0)
        self.assertIn(f'{A}: no TPM2 key', out)
        self.assertIn(f'{B}: TPM2 enrolled', out)
        self.assertEqual(self.enroll_calls(), [])

    def test_names_the_refusal_and_the_fix(self):
        self.journal = 'x TPM policy does not match current system state'
        _, out, _ = self.go('status')
        self.assertIn('reenroll', out)

    def test_default_action_is_status_and_needs_root(self):
        self.euid = 1000
        rc, _, err = self.go()
        self.assertEqual(rc, 1)
        self.assertIn('needs root', err)
        self.assertEqual(self.calls, [])


class Changes(Fixture):
    def test_enroll_runs_cryptenroll_on_each_volume_with_pcr7_and_no_wipe(self):
        rc, _, _ = self.go('enroll')
        self.assertEqual(rc, 0)
        self.assertEqual(self.enroll_calls(), [
            ['systemd-cryptenroll', '--tpm2-device=auto', '--tpm2-pcrs=7', f'{self.mod.ROOT}/dev/disk/by-uuid/{A}'],
            ['systemd-cryptenroll', '--tpm2-device=auto', '--tpm2-pcrs=7', f'{self.mod.ROOT}/dev/disk/by-uuid/{B}'],
        ])

    def test_enroll_skips_a_volume_that_already_has_a_key(self):
        self.headers[A] = header(tpm=True)
        self.go('enroll')
        self.assertEqual([c[-1][-36:] for c in self.enroll_calls()], [B])

    def test_reenroll_wipes_only_the_tpm2_type_and_only_where_one_exists(self):
        self.headers[A] = header(tpm=True)
        rc, _, _ = self.go('reenroll')
        self.assertEqual(rc, 0)
        calls = self.enroll_calls()
        self.assertEqual(calls[0][1:4], ['--tpm2-device=auto', '--tpm2-pcrs=7', '--wipe-slot=tpm2'])
        self.assertNotIn('--wipe-slot=tpm2', calls[1])
        for call in calls:
            for arg in call:
                if arg.startswith('--wipe-slot'):
                    self.assertEqual(arg, '--wipe-slot=tpm2')

    def test_remove_only_wipes_the_tpm2_type(self):
        self.headers[A] = header(tpm=True)
        self.headers[B] = header(tpm=True)
        self.go('remove')
        for call in self.enroll_calls():
            self.assertEqual(call[:-1], ['systemd-cryptenroll', '--wipe-slot=tpm2'])

    def test_a_volume_with_only_a_tpm_slot_blocks_everything(self):
        self.headers[B] = header(tpm=True, passphrase=False, recovery=False)
        rc, _, err = self.go('reenroll')
        self.assertEqual(rc, 1)
        self.assertIn('no passphrase or recovery keyslot', err)
        self.assertEqual(self.enroll_calls(), [])

    def test_a_token_sharing_the_tpm_keyslot_blocks_everything(self):
        # Seen with real systemd-cryptenroll: --wipe-slot=tpm2 then also wiped slot 1.
        self.headers[A] = header(tpm=True)
        self.headers[A]['tokens']['1'] = {'type': 'other', 'keyslots': ['2', '1']}
        for action in ('reenroll', 'remove'):
            rc, _, err = self.go(action)
            self.assertEqual(rc, 1)
            self.assertIn('shares a keyslot', err)
        self.assertEqual(self.enroll_calls(), [])

    def test_a_tpm_token_with_several_keyslots_blocks_everything(self):
        self.headers[B] = header(tpm=True)
        self.headers[B]['tokens']['0']['keyslots'] = ['2', '1']
        self.assertEqual(self.go('reenroll')[0], 1)
        self.assertEqual(self.enroll_calls(), [])

    def test_a_recovery_token_on_its_own_slot_is_fine(self):
        self.headers[A] = header(tpm=True)
        self.headers[A]['tokens']['1'] = {'type': 'systemd-recovery', 'keyslots': ['1']}
        self.assertEqual(self.go('reenroll')[0], 0)

    def test_reenroll_refuses_to_drop_a_pin(self):
        self.headers[A] = header(tpm=True)
        self.headers[A]['tokens']['0']['tpm2-pin'] = True
        rc, _, err = self.go('reenroll')
        self.assertEqual(rc, 1)
        self.assertIn('PIN', err)
        self.assertEqual(self.enroll_calls(), [])

    def test_a_fido2_or_orphan_slot_is_not_a_fallback(self):
        self.headers[A] = header(tpm=True, passphrase=False, recovery=False)
        self.headers[A]['keyslots']['3'] = {}
        self.headers[A]['tokens']['1'] = {'type': 'systemd-fido2', 'keyslots': ['3']}
        self.assertEqual(self.go('reenroll')[0], 1)
        self.assertEqual(self.enroll_calls(), [])

    def test_one_bad_volume_means_no_volume_is_changed(self):
        self.luks2[B] = False
        rc, _, err = self.go('enroll')
        self.assertEqual(rc, 1)
        self.assertIn('not a LUKS2 volume', err)
        self.assertEqual(self.enroll_calls(), [])

    def test_missing_device_or_tpm_blocks_everything(self):
        (self.root / 'dev/disk/by-uuid' / B).unlink()
        self.assertEqual(self.go('enroll')[0], 1)
        (self.root / 'dev/disk/by-uuid' / B).write_text('')
        (self.root / 'dev/tpmrm0').unlink()
        self.assertEqual(self.go('enroll')[0], 1)
        self.assertEqual(self.enroll_calls(), [])

    def test_needs_root_a_terminal_and_a_typed_yes(self):
        self.euid = 1000
        self.assertEqual(self.go('enroll')[0], 1)
        self.euid, self.tty = 0, False
        self.assertEqual(self.go('enroll')[0], 1)
        self.tty, self.answer = True, 'y'
        self.assertEqual(self.go('enroll')[0], 1)
        self.assertEqual(self.enroll_calls(), [])

    def test_a_cryptenroll_failure_stops_before_the_next_volume(self):
        self.enroll_rc[A] = 1
        rc, _, err = self.go('enroll')
        self.assertEqual(rc, 1)
        self.assertIn(A, err)
        self.assertEqual(len(self.enroll_calls()), 1)

    def test_unknown_action_is_a_usage_error(self):
        self.assertEqual(self.go('wipe-all')[0], 2)
        self.assertEqual(self.calls, [])

    def refused(self, *args):
        """The action exits 1 and no volume is changed."""
        rc, _, err = self.go(*args)
        self.assertEqual(rc, 1, args)
        self.assertEqual(self.enroll_calls(), [], args)
        return err

    def test_an_unreadable_header_blocks_everything_even_with_plausible_output(self):
        self.dump_rc[B] = 1
        self.assertIn('cannot read the LUKS header', self.refused('enroll'))

    def test_header_metadata_that_is_not_json_blocks_everything(self):
        self.headers[B] = 'not json'
        self.assertIn('unreadable LUKS metadata', self.refused('enroll'))

    def test_a_tpm_token_without_a_keyslot_blocks_everything(self):
        self.headers[B] = header(tpm=True)
        self.headers[B]['tokens']['0']['keyslots'] = []
        for action in ('enroll', 'reenroll', 'remove'):
            self.assertIn('exactly one keyslot', self.refused(action))

    def test_a_recovery_key_alone_is_a_fallback(self):
        self.headers[A] = header(tpm=True, passphrase=False)
        self.headers[A]['tokens']['1'] = {'type': 'systemd-recovery', 'keyslots': ['1']}
        self.assertEqual(self.go('reenroll')[0], 0)
        self.assertEqual(len(self.enroll_calls()), 2)

    def test_remove_leaves_a_volume_without_a_key_alone(self):
        self.headers[A] = header(tpm=True)
        self.assertEqual(self.go('remove')[0], 0)
        self.assertEqual([c[-1][-36:] for c in self.enroll_calls()], [A])
        self.calls.clear()
        self.headers[A] = header()
        self.answer = 'no'
        rc, out, _ = self.go('remove')
        self.assertEqual(rc, 0)
        self.assertIn('nothing to do', out)
        self.assertEqual(self.enroll_calls(), [])

    def test_only_the_exact_word_yes_confirms_every_action(self):
        self.headers[A] = header(tpm=True)
        for action in ('enroll', 'reenroll', 'remove'):
            for answer in ('', 'no', 'y', 'YES', 'Yes', 'yes please'):
                self.answer = answer
                self.refused(action)

    def test_end_of_input_or_interrupt_at_the_prompt_cancels(self):
        self.headers[A] = header(tpm=True)
        for stop in (EOFError, KeyboardInterrupt):
            def abort(prompt='', stop=stop):
                raise stop
            with mock.patch('builtins.input', abort):
                for action in ('enroll', 'reenroll', 'remove'):
                    self.refused(action)

    def test_a_cryptenroll_killed_by_a_signal_is_a_failure(self):
        self.enroll_rc[A] = -9
        rc, _, _ = self.go('enroll')
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.enroll_calls()), 1)

    def test_extra_arguments_are_a_usage_error(self):
        self.assertEqual(self.go('enroll', '--now')[0], 2)
        self.assertEqual(self.calls, [])


class StatusDetail(Fixture):
    def test_probes_are_luks2_only_and_scoped_to_this_boot_and_unit(self):
        self.assertEqual(self.go('status')[0], 0)
        by_uuid = f'{self.mod.ROOT}/dev/disk/by-uuid'
        self.assertEqual(self.calls, [
            ['cryptsetup', 'isLuks', '--type', 'luks2', f'{by_uuid}/{A}'],
            ['cryptsetup', 'luksDump', '--dump-json-metadata', f'{by_uuid}/{A}'],
            ['cryptsetup', 'isLuks', '--type', 'luks2', f'{by_uuid}/{B}'],
            ['cryptsetup', 'luksDump', '--dump-json-metadata', f'{by_uuid}/{B}'],
            ['journalctl', '-b', '-t', 'systemd-cryptsetup', '_UID=0', '-o', 'cat', '--no-pager'],
        ])

    def test_default_action_as_root_is_status_and_changes_nothing(self):
        rc, out, _ = self.go()
        self.assertEqual(rc, 0)
        self.assertIn('TPM2 device: present', out)
        self.assertEqual(self.enroll_calls(), [])

    def test_a_bad_volume_or_a_missing_tpm_is_reported(self):
        self.luks2[B] = False
        (self.root / 'dev/tpmrm0').unlink()
        rc, out, _ = self.go('status')
        self.assertEqual(rc, 1)
        self.assertIn(f'{B}: ERROR', out)
        self.assertIn('TPM2 device: MISSING', out)

    def test_a_pin_is_shown(self):
        self.headers[A] = header(tpm=True)
        self.headers[A]['tokens']['0']['tpm2-pin'] = True
        _, out, _ = self.go('status')
        self.assertIn('+PIN', out)

    def test_the_refusal_advice_needs_a_readable_journal_that_says_so(self):
        self.assertNotIn('reenroll', self.go('status')[1])
        self.journal, self.journal_rc = 'TPM policy does not match', 1
        self.assertNotIn('reenroll', self.go('status')[1])


class Shipped(unittest.TestCase):
    """Properties of the helper as installed, with nothing patched but subprocess."""

    def test_runs_isolated_and_ignores_the_environment_for_its_root(self):
        self.assertEqual(HELPER.read_text().splitlines()[0], '#!/usr/bin/python3 -I')
        with mock.patch.dict('os.environ', {'ROOT': '/tmp/elsewhere'}):
            self.assertEqual(load().ROOT, '')

    def test_privileged_commands_are_run_by_absolute_path(self):
        mod = load()
        with mock.patch.object(mod.subprocess, 'run') as spawned:
            for name in ('cryptsetup', 'systemd-cryptenroll', 'journalctl'):
                mod.run([name, 'arg'])
        self.assertEqual([call.args[0] for call in spawned.call_args_list], [
            ['/usr/sbin/cryptsetup', 'arg'],
            ['/usr/bin/systemd-cryptenroll', 'arg'],
            ['/usr/bin/journalctl', 'arg'],
        ])

    def test_a_uuid_with_anything_after_it_is_refused(self):
        mod = load()
        for tail in ('x', '/../sda', ';reboot'):
            with self.assertRaises(mod.Fail, msg=tail):
                mod.volumes(f'rd.luks.uuid=luks-{A}{tail}')

    def test_the_recipe_quotes_the_action_it_passes_to_sudo(self):
        lines = [line.strip() for line in RECIPES.read_text().splitlines() if 'bazzite-tower-luks-tpm' in line]
        self.assertEqual(lines, ['@sudo /usr/libexec/bazzite-tower-luks-tpm {{ quote(action) }}'])


if __name__ == '__main__':
    unittest.main()
