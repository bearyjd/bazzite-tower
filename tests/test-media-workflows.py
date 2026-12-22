#!/usr/bin/env python3
"""ISO/disk media must be built from one cosign-verified digest, never a mutable tag."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(os.environ.get('WORKFLOW_ROOT') or Path(__file__).resolve().parents[1])
ISO = (ROOT / '.github/workflows/build-iso.yml').read_text()
ISO_DOC = yaml.safe_load(ISO)
STEPS = ISO_DOC['jobs']['build-iso']['steps']
CONTAINERFILE = (ROOT / 'installer/Containerfile').read_text()
BUILD_SH = (ROOT / 'installer/src/build.sh').read_text()
JUSTFILE = (ROOT / 'Justfile').read_text()


def code(text):
    return '\n'.join(l for l in text.splitlines() if not l.lstrip().startswith('#'))


def step(name):
    return next(s for s in STEPS if s.get('name') == name)


DISK_DOC = yaml.safe_load((ROOT / '.github/workflows/build-disk.yml').read_text())
DISK_STEPS = {s['id']: s for s in DISK_DOC['jobs']['build']['steps'] if 'id' in s}
DIGEST = 'sha256:' + 'a' * 64


def run_step(script, stubs, env):
    """Run a workflow step the way Actions does (bash -e) with stub commands on PATH.

    Returns (exit status, lines the step wrote to GITHUB_OUTPUT, the stubs' log)."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name, body in stubs.items():
            path = work / name
            path.parent.mkdir(exist_ok=True)
            path.write_text('#!/usr/bin/env bash\n' + body + '\n')
            path.chmod(0o755)
        (work / 'out').write_text('')
        (work / 'log').write_text('')
        result = subprocess.run(['bash', '-e', '-c', script], cwd=work, capture_output=True, text=True, timeout=20,
                                env={**os.environ, 'PATH': f'{work}:{os.environ["PATH"]}',
                                     'GITHUB_OUTPUT': str(work / 'out'), 'LOG': str(work / 'log'), **env})
        return result.returncode, (work / 'out').read_text().splitlines(), (work / 'log').read_text().splitlines()


def command_lines(script):
    """Non-comment shell lines with backslash continuations joined."""
    return [l.strip() for l in code(script.replace('\\\n', ' ')).splitlines()]


class MediaVerified(unittest.TestCase):
    def test_published_media_defaults_to_system_profile(self):
        disk = yaml.safe_load((ROOT / '.github/workflows/build-disk.yml').read_text())
        for workflow in (ISO_DOC, disk):
            self.assertEqual(workflow['env']['DEFAULT_TAG'], 'snitchwatch-system')
        self.assertIn('media_tag := env("DEFAULT_TAG", "snitchwatch-system")', JUSTFILE)
        self.assertRegex(JUSTFILE, r'build-iso-live [^\n]*\$tag=media_tag:')
        self.assertIn('default_tag := env("DEFAULT_TAG", "latest")', JUSTFILE)
        self.assertIn('ghcr.io/bearyjd/bazzite-tower snitchwatch-system cosign.pub', CONTAINERFILE)

    def test_iso_verifies_before_privileged_build(self):
        names = [s.get('name') for s in STEPS]
        v, b = names.index('Resolve and verify source image'), names.index('Build live-ISO payload')
        self.assertLess(v, b)
        self.assertIn('ci/verify-media-source.sh', code(STEPS[v]['run']))
        self.assertIn('cosign.pub', STEPS[v]['run'])
        self.assertLess(names.index('Install Cosign for source verification'), v)

    def test_iso_builds_only_from_verified_digest(self):
        run = code(step('Build live-ISO payload')['run'])
        self.assertIn('--build-arg BASE_IMAGE="${SOURCE_IMAGE}"', run)
        self.assertNotIn(':${DEFAULT_TAG}"', run.split('--build-arg')[1].split('\n')[0])
        self.assertEqual(step('Build live-ISO payload')['env']['SOURCE_IMAGE'],
                         '${{ steps.source_image.outputs.image }}')

    def test_disk_still_verifies(self):
        self.assertIn('cosign verify --key cosign.pub', (ROOT / '.github/workflows/build-disk.yml').read_text())

    def test_iso_is_dispatch_only_while_media_builds_are_paused(self):
        on = ISO_DOC.get('on', ISO_DOC.get(True))
        self.assertEqual(set(on), {'workflow_dispatch'})

    def test_containerfile_has_no_mutable_default(self):
        self.assertNotRegex(code(CONTAINERFILE), r'ARG BASE_IMAGE=\S*:latest')
        self.assertNotIn(':latest', code(CONTAINERFILE))
        self.assertIn('INSTALL_IMAGE="${BASE_IMAGE}"', code(CONTAINERFILE))

    def test_build_sh_requires_digest_and_has_no_latest_default(self):
        c = code(BUILD_SH)
        self.assertNotIn(':latest', c)
        self.assertRegex(c, r'INSTALL_IMAGE:\?')
        self.assertRegex(c, r'@sha256:\[0-9a-f\]\{64\}')
        self.assertLess(c.index('@sha256:[0-9a-f]{64}'), c.index('podman pull'))

    def test_no_job_or_verify_step_can_be_skipped_or_fail_softly(self):
        verify = (step('Resolve and verify source image'), DISK_STEPS['source_image'])
        for item in verify:
            self.assertNotIn('if', item)
        for item in (*verify, ISO_DOC['jobs']['build-iso'], DISK_DOC['jobs']['build']):
            self.assertNotIn('continue-on-error', item)

    def test_disk_verify_step_fails_closed_and_exports_only_the_verified_digest(self):
        script = DISK_STEPS['source_image']['run']
        repo = 'ghcr.io/example/tower'
        env = {'IMAGE_REGISTRY': 'ghcr.io/example', 'IMAGE_NAME': 'tower', 'SOURCE_IMAGE': f'{repo}:snitchwatch-system'}
        podman = 'echo "podman $*" >> "$LOG"\n[ "$1" != image ] || echo "$RESOLVED"\n[ "$1" != pull ] || exit "$PULL_RC"'
        stubs = {'podman': podman, 'cosign': 'echo "cosign $*" >> "$LOG"\nexit "$COSIGN_RC"'}

        def go(resolved=f'{repo}@{DIGEST}', pull=0, cosign=0):
            return run_step(script, stubs, {**env, 'RESOLVED': resolved, 'PULL_RC': str(pull), 'COSIGN_RC': str(cosign)})

        rc, out, log = go()
        self.assertEqual((rc, out), (0, [f'image={repo}@{DIGEST}']))
        self.assertEqual([l for l in log if l.startswith('cosign')], [f'cosign verify --key cosign.pub {repo}@{DIGEST}'])
        for case in ({'cosign': 1}, {'pull': 1}, {'resolved': f'ghcr.io/evil/tower@{DIGEST}'}, {'resolved': ''}):
            rc, out, log = go(**case)
            self.assertNotEqual(rc, 0, case)
            self.assertEqual(out, [], case)
            if 'cosign' not in case:
                self.assertFalse([l for l in log if l.startswith('cosign')], case)

    def test_disk_builder_is_given_only_the_verified_image(self):
        run = DISK_STEPS['build']['run']
        builder = [l for l in command_lines(run) if l.startswith('sudo podman run ')]
        self.assertEqual(len(builder), 1)
        self.assertEqual(shlex.split(builder[0])[-1], '${SOURCE_IMAGE}')
        for other in ('ghcr.io', 'IMAGE_REGISTRY', 'IMAGE_NAME', 'DEFAULT_TAG', 'SOURCE_IMAGE='):
            self.assertNotIn(other, code(run))

    def test_iso_verify_step_exports_what_the_verifier_printed_or_nothing(self):
        script = step('Resolve and verify source image')['run']
        env = {'IMAGE_REGISTRY': 'ghcr.io/example', 'IMAGE_NAME': 'tower', 'DEFAULT_TAG': 'snitchwatch-system'}
        verifier = 'echo "$*" >> "$LOG"\n[ "$VERIFY_RC" = 0 ] || exit "$VERIFY_RC"\necho "ghcr.io/example/tower@' + DIGEST + '"'
        stubs = {'ci/verify-media-source.sh': verifier}
        rc, out, log = run_step(script, stubs, {**env, 'VERIFY_RC': '0'})
        self.assertEqual((rc, out), (0, [f'image=ghcr.io/example/tower@{DIGEST}']))
        self.assertEqual(log, ['ghcr.io/example/tower snitchwatch-system cosign.pub'])
        rc, out, _ = run_step(script, stubs, {**env, 'VERIFY_RC': '1'})
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, [])

    def test_iso_payload_and_titanoboa_use_only_the_verified_build(self):
        run = step('Build live-ISO payload')['run']
        self.assertEqual(re.findall(r'--build-arg[ =](\S+)', code(run)), ['BASE_IMAGE="${SOURCE_IMAGE}"'])
        tag = re.search(r'-t "([^"]+)"', code(run)).group(1)
        self.assertEqual(tag, 'localhost/${IMAGE_NAME}-payload:${DEFAULT_TAG}')
        self.assertEqual(step('Build live ISO')['with']['image-ref'],
                         'localhost/${{ env.IMAGE_NAME }}-payload:${{ env.DEFAULT_TAG }}')

    def test_local_recipe_cannot_fall_back_to_an_unverified_image(self):
        start = JUSTFILE.index('build-iso-live $base_image')
        recipe = JUSTFILE[start:JUSTFILE.index('\nrebuild-qcow2 ', start)]
        lines = command_lines(recipe)
        verify = 'source_image="$(ci/verify-media-source.sh "${base_image}" "${tag}" cosign.pub)"'
        self.assertEqual([l for l in lines if 'source_image=' in l], [verify])
        self.assertLess(lines.index('set -euo pipefail'), lines.index(verify))
        self.assertEqual(re.findall(r'--build-arg[ =](\S+)', recipe), ['BASE_IMAGE="${source_image}"'])
        self.assertEqual(re.findall(r'TITANOBOA_CTR_IMAGE=(\S+)', recipe), ['"localhost/bazzite-tower-payload:${tag}"'])

    def test_payload_containerfile_takes_its_base_from_the_caller_only(self):
        lines = [l.strip() for l in code(CONTAINERFILE).splitlines()]
        self.assertEqual({l for l in lines if l.startswith('ARG ')}, {'ARG BASE_IMAGE'})
        self.assertEqual([l for l in lines if l.startswith('FROM ')], ['FROM ${BASE_IMAGE}'])

    def test_build_sh_guard_accepts_only_a_digest_reference(self):
        guard = BUILD_SH[:BUILD_SH.index('\nfi\n') + len('\nfi\n')]
        self.assertNotIn('podman', code(guard))

        def go(value):
            env = {k: v for k, v in os.environ.items() if k != 'INSTALL_IMAGE'}
            if value is not None:
                env['INSTALL_IMAGE'] = value
            return subprocess.run(['bash', '-c', guard], env=env, capture_output=True, timeout=10).returncode

        good = f'ghcr.io/bearyjd/bazzite-tower@{DIGEST}'
        self.assertEqual(go(good), 0)
        for bad in (None, '', 'ghcr.io/bearyjd/bazzite-tower:stable', good + '0', good + ' x', good[:-1],
                    'x ' + good, 'ghcr.io/bearyjd/bazzite-tower@sha256:' + 'g' * 64):
            self.assertNotEqual(go(bad), 0, bad)

    def test_build_sh_embeds_exactly_the_checked_reference(self):
        lines = command_lines(BUILD_SH)
        self.assertEqual([l for l in lines if 'podman pull' in l], ['podman pull "${INSTALL_IMAGE}"'])
        self.assertEqual([l for l in lines if l.startswith('ostreecontainer ')],
                         ['ostreecontainer --url=${INSTALL_IMAGE} --transport=containers-storage '
                          '--no-signature-verification'])
        self.assertEqual(sum(l.startswith('INSTALL_IMAGE=') for l in lines), 1)

    def test_local_recipe_uses_verifier(self):
        i = JUSTFILE.index('build-iso-live $base_image')
        body = JUSTFILE[i:i + 1800]
        self.assertIn('ci/verify-media-source.sh', body)
        self.assertNotIn('BASE_IMAGE="${base_image}:${tag}"', body)


if __name__ == '__main__':
    unittest.main()
