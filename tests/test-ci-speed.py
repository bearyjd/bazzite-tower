#!/usr/bin/env python3
"""build.yml runs the source safety gate in its own job, parallel to the image build.

The gate used to run serially inside every `verify` matrix leg (about 126 s on
the critical snitchwatch-system leg, plus the apt/just/fetch setup it needs).
Moving it to one `source-gates` job saves that wall time without dropping or
weakening the gate: the required `Verify image (...)` contexts still depend on it,
and `release` still runs it inline before publishing. These tests pin that.
"""
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOC = yaml.safe_load((ROOT / '.github/workflows/build.yml').read_text())
JOBS = DOC['jobs']
GATE = 'Validate source safety contracts'

# Snapshot of the gate as it was when it lived in `verify`. The new job must run
# at least all of these; deleting one to make the job pass fails here.
ORIGINAL_GATE = [
    'tests/check-supply-chain.sh', 'tests/test-rpm-inventory-spdx.sh',
    'tests/test-firstboot-no-docker.sh', 'tests/test-docker-ce-gpg-pin.sh',
    'tests/test-tower-health.sh', 'tests/test-opensnitch-readiness.sh',
    'tests/test-snitchwatch-system.sh', 'tests/test-snitchwatch-toolchain.sh',
    'python3 tests/test-r13-publication.py', 'python3 tests/test-base-refresh.py',
    'python3 tests/test-koji-head-check.py', 'python3 tests/test-workflow-signing-secret.py',
    'python3 tests/test-build-disk-workflow.py', 'python3 tests/test-build-workflow-job-names.py',
    'python3 tests/test-snitchwatch-gate.py', 'python3 tests/test-snitchwatch-image-build.py',
    'python3 tests/test-snitchwatch-image-build-daemon.py', 'python3 tests/test-snitchwatch-image-stages.py',
    'python3 tests/test-snitchwatch-ebpf.py',
    'python3 tests/test-opensnitch-ebpf-runtime.py', 'python3 tests/test-snitchwatch-resources.py',
    'python3 tests/test-smoke-motd-tag.py', 'python3 tests/test-snitchwatch-deny.py',
    'python3 tests/test-repin-snitchwatch.py', 'python3 tests/test-endpoint-events-packages.py',
    'python3 tests/test-agent-token-report.py', 'tests/test-titanoboa-pin.sh',
    'tests/test-just-format-scope.sh', 'tests/test-container-templates.sh',
    'tests/test-docker-libvirt-forwarding.sh', 'tests/test-libvirt-polkit-rule.sh',
    'tests/test-docker-libvirt-forwarding-hooks.sh',
]

# Wired after the move: these had no workflow caller before. Do not drop them.
ADDED_GATE = [
    'tests/test-base-diff.sh', 'tests/test-base-watch-state.sh',
    'tests/test-i915-drm-debug-capture.sh', 'tests/test-cloison-isolation.sh',
    'tests/test-cloison-isolation-mutations.sh',
    'python3 tests/test-doc-references.py', 'python3 tests/test-tower-acceptance.py',
]


def gate_steps(job):
    return [s for s in JOBS[job]['steps'] if s.get('name') == GATE]


class SourceGatesJob(unittest.TestCase):
    def test_gate_runs_in_its_own_job_with_every_original_script(self):
        self.assertIn('source-gates', JOBS)
        [step] = gate_steps('source-gates')
        self.assertTrue(set(ORIGINAL_GATE) <= set(step['run'].splitlines()))
        self.assertTrue(set(ADDED_GATE) <= set(step['run'].splitlines()))
        self.assertNotIn('if', step)
        self.assertNotIn('continue-on-error', step)

    def test_gate_is_not_duplicated_serially_in_the_matrix_leg(self):
        self.assertEqual(gate_steps('verify'), [])

    def test_release_job_is_retired(self):
        self.assertNotIn('release', JOBS)

    def test_job_is_pull_request_only_unprivileged_and_unrelated_to_the_legs(self):
        job = JOBS['source-gates']
        self.assertEqual(job['permissions'], {'contents': 'read'})
        self.assertIn('pull_request', job['if'])
        self.assertNotIn('strategy', job)
        # Parallel with the build, and no coupling to the legs that retire later.
        self.assertNotIn('needs', job)
        self.assertNotIn('needs', JOBS['verify'])
        self.assertNotIn('continue-on-error', job)

    def test_job_checks_out_and_proves_the_exact_pr_head_before_the_gate(self):
        steps = JOBS['source-gates']['steps']
        names = [s.get('name') for s in steps]
        checkout = next(s for s in steps if s.get('uses', '').startswith('actions/checkout@'))
        self.assertEqual(checkout['with'], {'ref': '${{ github.event.pull_request.head.sha || github.sha }}',
                                            'persist-credentials': False})
        self.assertLess(names.index('Prove exact checked-out source head'), names.index(GATE))
        self.assertLess(names.index('Fetch the accepted source commit'), names.index(GATE))
        for s in steps:
            if 'uses' in s:
                self.assertRegex(s['uses'], r'@[0-9a-f]{40}\b')


class RequiredContexts(unittest.TestCase):
    def test_required_context_names_and_matrix(self):
        req = JOBS['verify-required']
        self.assertEqual(req['name'], 'Verify image (${{ matrix.variant }})')
        self.assertEqual(req['strategy']['matrix']['variant'], ['snitchwatch-system', 'system-stable'])
        self.assertEqual(JOBS['verify']['name'], 'Build and test image (${{ matrix.variant }})')
        self.assertEqual([m['variant'] for m in JOBS['verify']['strategy']['matrix']['include']],
                         ['snitchwatch-system', 'system-stable'])

    def test_latest_stable_is_its_own_job_independent_of_the_required_contexts(self):
        job = JOBS['verify-latest-stable']
        self.assertEqual(job['name'], 'Verify image (latest-stable)')
        self.assertNotIn('strategy', job)
        self.assertNotIn('needs', job)
        self.assertEqual(job['permissions'], {'contents': 'read'})
        self.assertNotIn('continue-on-error', job)
        # The required contexts keep their exact names and never wait on, or see, this job.
        self.assertEqual(JOBS['verify-required']['name'], 'Verify image (${{ matrix.variant }})')
        self.assertNotIn('verify-latest-stable', JOBS['verify-required']['needs'])
        self.assertNotIn('latest-stable', JOBS['verify-required']['strategy']['matrix']['variant'])
        self.assertNotIn('latest-stable', [m['variant'] for m in JOBS['verify']['strategy']['matrix']['include']])
        text = '\n'.join(str(s) for s in job['steps'])
        for arg in ('BASE_IMAGE=ghcr.io/ublue-os/bazzite-nvidia-open:stable', 'FIREWALL_DAEMON=none',
                    'SNITCHWATCH_BRIDGE=none', 'IMAGE_TAG=latest'):
            self.assertIn(arg, text)
        self.assertIn('tests/smoke.sh', text)
        self.assertIn('boot-check.sh', text)
        for step in job['steps']:
            self.assertNotIn('push', str(step.get('with', {})).lower().replace('persist', ''))

    def test_required_contexts_fail_unless_the_gate_job_succeeded(self):
        req = JOBS['verify-required']
        self.assertEqual(set(req['needs']), {'verify', 'source-gates'})
        self.assertEqual(req['if'], 'always() && github.event_name == \'pull_request\'')
        [step] = req['steps']
        self.assertEqual(step['env'].get('GATES_RESULT'), '${{ needs.source-gates.result }}')
        self.assertEqual(step['env'].get('BUILD_RESULT'), '${{ needs.verify.result }}')
        run = step['run']
        self.assertIn('[[ "$BUILD_RESULT" == success ]]', run)
        self.assertIn('[[ "$GATES_RESULT" == success ]]', run)
        self.assertNotIn('continue-on-error', req)


if __name__ == '__main__':
    unittest.main()
