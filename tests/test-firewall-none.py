#!/usr/bin/env python3
"""Offline tests for the `none` firewall profile (plain Bazzite, no OpenSnitch/Snitchwatch).

Pins: the mode.sh pairing rules, that 95-firewall.sh's delete list is exactly the
OpenSnitch/Snitchwatch files `COPY system_files/` brings in, and that the ujust
recipe block can be stripped by its markers. What only a real image build proves
is listed in docs/CODEMAPS/image-build.md.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = ROOT / 'build_files/firewall/snitchwatch-system-mode.sh'
FIREWALL = ROOT / 'build_files/build.d/95-firewall.sh'
JUSTFILE = ROOT / 'system_files/usr/share/ublue-os/just/60-custom.just'
SYSTEM_FILES = ROOT / 'system_files'
# Files under system_files/ that mention snitch but legitimately stay in `none`.
KEPT_IN_NONE = {'usr/lib/systemd/system-preset/00-bazzite-tower-endpoint-events.preset',
                'usr/libexec/bazzite-tower-health'}  # health prints N/A for the firewall check in none


def mode(bridge, daemon):
    env = {k: v for k, v in os.environ.items() if k not in ('SNITCHWATCH_BRIDGE', 'FIREWALL_DAEMON')}
    if bridge is not None:
        env['SNITCHWATCH_BRIDGE'] = bridge
    if daemon is not None:
        env['FIREWALL_DAEMON'] = daemon
    return subprocess.run(['bash', str(MODE)], env=env, capture_output=True, text=True).returncode


def none_branch():
    text = FIREWALL.read_text()
    start = text.index('if [[ "${FIREWALL_DAEMON:-opensnitch}" == "none" ]]; then')
    return text[start:text.index('\nfi\n', start)]


def system_file_paths():
    return [p for p in SYSTEM_FILES.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc']


def listed_paths():
    return set(re.findall(r'^\s+(/\S+?)(?: \\)?$', none_branch().split('rmdir')[0], re.M))


class ModePairing(unittest.TestCase):
    def test_none_requires_none_both_ways(self):
        self.assertEqual(mode('none', 'none'), 0)
        self.assertNotEqual(mode('none', 'opensnitch'), 0)
        self.assertNotEqual(mode('none', None), 0)
        self.assertNotEqual(mode('system', 'none'), 0)
        self.assertNotEqual(mode('legacy', 'none'), 0)
        self.assertNotEqual(mode(None, 'none'), 0)

    def test_system_is_default_and_legacy_is_refused(self):
        self.assertEqual(mode('system', 'opensnitch'), 0)
        self.assertEqual(mode(None, None), 0)
        self.assertNotEqual(mode('legacy', 'opensnitch'), 0)
        self.assertNotEqual(mode('bogus', 'opensnitch'), 0)
        self.assertNotEqual(mode('system', 'portmaster'), 0)


class DeleteList(unittest.TestCase):
    def test_delete_list_matches_a_scan_of_system_files(self):
        scanned = {'/' + p.relative_to(SYSTEM_FILES).as_posix() for p in system_file_paths()
                   if re.search('snitch', p.relative_to(SYSTEM_FILES).as_posix(), re.I)}
        self.assertEqual(listed_paths(), scanned)

    def test_content_mentions_outside_the_list_are_known(self):
        listed = listed_paths()
        for p in system_file_paths():
            rel = p.relative_to(SYSTEM_FILES).as_posix()
            if '/' + rel in listed or rel in KEPT_IN_NONE or p == JUSTFILE:
                continue
            if re.search(rb'snitch', p.read_bytes(), re.I):
                self.fail('unlisted system_files path mentions snitch: ' + rel)

    def test_failed_deletes_fail_the_build(self):
        body = none_branch()
        self.assertNotIn('|| true', body)
        self.assertNotIn('rm -f', body)
        self.assertNotIn('rm -rf', body)
        self.assertIn('exit 0', body)
        self.assertIn('set -euo pipefail', FIREWALL.read_text())

    def test_other_none_skips(self):
        for name in ('96-snitchwatch-deny-guard.sh', '64-endpoint-events-packages.sh'):
            text = (ROOT / 'build_files/build.d' / name).read_text()
            self.assertIn('== "none" ]]; then\n    exit 0', text, name)


class RecipeMarkers(unittest.TestCase):
    SED = r'/^# BEGIN snitchwatch$/,/^# END snitchwatch$/d'

    def strip(self, text):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / '60-custom.just'
            f.write_text(text)
            subprocess.run(['sed', '-i', self.SED, str(f)], check=True)
            return f.read_text()

    def test_sed_is_the_one_in_the_build_script(self):
        self.assertIn("sed -i '" + self.SED + "'", FIREWALL.read_text())

    def test_stripping_removes_every_firewall_recipe_and_nothing_else(self):
        text = JUSTFILE.read_text()
        self.assertEqual(text.count('# BEGIN snitchwatch\n'), 1)
        self.assertEqual(text.count('# END snitchwatch\n'), 1)
        out = self.strip(text)
        self.assertNotRegex(out, r'(?i)snitch')
        for recipe in ('opensnitch-readiness', 'snitchwatch-system-readiness', 'snitchwatch-system-migrate', 'snitchwatch-deny'):
            self.assertNotRegex(out, r'(?m)^' + recipe + r'[ :]')
            self.assertRegex(text, r'(?m)^' + recipe + r'[ :]')
        for recipe in ('tower-health', 'enable-waydroid'):
            self.assertRegex(out, r'(?m)^' + recipe + r'[ :]')

    def test_missing_markers_are_detected_by_the_build_script(self):
        body = none_branch()
        self.assertIn("grep -qxF '# BEGIN snitchwatch'", body)
        self.assertIn("grep -qxF '# END snitchwatch'", body)

    @unittest.skipUnless(shutil.which('just'), 'just not installed')
    def test_just_parses_both_forms(self):
        text = JUSTFILE.read_text()
        for label, body in (('full', text), ('stripped', self.strip(text))):
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / 'justfile'
                f.write_text(body)
                r = subprocess.run(['just', '--justfile', str(f), '--list'], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, (label, r.stderr))
                self.assertEqual('snitchwatch-deny' in r.stdout, label == 'full', label)


if __name__ == '__main__':
    unittest.main()
