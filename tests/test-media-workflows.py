#!/usr/bin/env python3
"""ISO/disk media must be built from one cosign-verified digest, never a mutable tag."""
import os
from pathlib import Path
import re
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

    def test_local_recipe_uses_verifier(self):
        i = JUSTFILE.index('build-iso-live $base_image')
        body = JUSTFILE[i:i + 1800]
        self.assertIn('ci/verify-media-source.sh', body)
        self.assertNotIn('BASE_IMAGE="${base_image}:${tag}"', body)


if __name__ == '__main__':
    unittest.main()
