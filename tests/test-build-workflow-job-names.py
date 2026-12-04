#!/usr/bin/env python3
"""build.yml is a pull-request verification workflow only: no release/notify jobs."""
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOC = yaml.safe_load((ROOT / '.github/workflows/build.yml').read_text())


class NoPublishJobs(unittest.TestCase):
    """The :latest-kernel release lane is retired; build.yml only verifies PRs.

    Accepted-product channels are owned by base-refresh.yml. If a release or
    notify job reappears here it would publish outside that policy.
    """

    def test_release_and_notify_jobs_are_gone(self):
        self.assertEqual(set(DOC['jobs']), {'source-gates', 'verify-required', 'verify', 'verify-latest-stable'})

    def test_workflow_is_pull_request_only(self):
        on = DOC.get('on', DOC.get(True))
        self.assertEqual(set(on), {'pull_request'})

    def test_no_job_still_claims_the_original_r13_label(self):
        for name in ('build.yml', 'boot-test.yml'):
            text = (ROOT / '.github/workflows' / name).read_text()
            self.assertNotIn('Verify original r13 immutable candidate', text, name)


class SourceSafetyStep(unittest.TestCase):
    def test_gate_step_cannot_be_skipped_or_ignored(self):
        # A condition or continue-on-error would let a required context pass a failure.
        [step] = [s for s in DOC['jobs']['source-gates']['steps']
                  if s.get('name') == 'Validate source safety contracts']
        self.assertNotIn('if', step)
        self.assertNotIn('continue-on-error', step)


if __name__ == '__main__':
    unittest.main()
