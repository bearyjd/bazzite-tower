#!/usr/bin/env python3
"""Exercise readiness dispatch with an isolated marker and system helper."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
READINESS = ROOT / 'system_files/usr/libexec/bazzite-tower-opensnitch-readiness'


class ReadinessDispatch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='opensnitch-readiness-')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.profile = root / 'profile'
        helper = root / 'system-helper'
        helper.write_text('#!/bin/sh\nprintf "<%s>\\n" "$@"\nexit 42\n')
        helper.chmod(0o755)
        self.script = root / 'readiness'
        self.script.write_text(READINESS.read_text()
                               .replace('/usr/share/bazzite-tower/snitchwatch-bridge-profile', str(self.profile))
                               .replace('/usr/libexec/bazzite-tower-snitchwatch-readiness', str(helper)))

    def run_check(self, *args):
        return subprocess.run(['bash', str(self.script), *args], text=True, capture_output=True, timeout=10)

    def test_system_dispatch_preserves_arguments_and_exit_status(self):
        self.profile.write_text('system\n')
        result = self.run_check('--json', 'argument with spaces')
        self.assertEqual(result.returncode, 42)
        self.assertEqual(result.stdout, '<--json>\n<argument with spaces>\n')

    def test_retired_missing_and_invalid_profiles_are_refused(self):
        for profile in (None, '', 'legacy', 'none', 'bogus'):
            with self.subTest(profile=profile):
                if profile is not None:
                    self.profile.write_text(profile + '\n')
                result = self.run_check()
                self.assertEqual(result.returncode, 1)
                self.assertIn('invalid image Snitchwatch profile', result.stderr)
                self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
