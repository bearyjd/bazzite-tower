#!/usr/bin/env python3
"""Negative identity, privilege and downgrade checks for accepted-source refresh."""
import base64
import contextlib
import copy
import importlib.util
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import yaml

# Hooks and `git rebase -x` export GIT_DIR and friends, which override -C and would
# send the fixture commits below to the real repository.
for _name in [k for k in os.environ if k.startswith('GIT_')]:
    del os.environ[_name]

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('refresh', ROOT / 'ci/base-refresh.py')
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.pub.canonical(value))


def archive(path):
    blobs = {}
    def blob(value):
        data = r.pub.canonical(value); digest = 'sha256:' + r.pub.sha(data)
        blobs['blobs/sha256/' + digest[7:]] = data
        return {'digest': digest, 'size': len(data)}
    config = blob({'architecture': 'amd64', 'os': 'linux'})
    layer = blob({'arbitrary': 'fixture data'})
    manifest = blob({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json', 'config': config, 'layers': [layer]})
    blobs['index.json'] = r.pub.canonical({'schemaVersion': 2, 'manifests': [manifest]})
    blobs['oci-layout'] = r.pub.canonical({'imageLayoutVersion': '1.0.0'})
    with tarfile.open(path, 'w') as tar:
        for name, data in blobs.items():
            info = tarfile.TarInfo(name); info.size = len(data); tar.addfile(info, io.BytesIO(data))


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'control'; self.root.mkdir()
        self.policy = json.loads((ROOT / '.github/base-refresh-policy.json').read_bytes())
        self.path = self.root / '.github/base-refresh-policy.json'; write(self.path, self.policy)
        for path in [*r.TRUST.values(), 'build_files/firewall/snitchwatch-system-pins.json', 'build_files/firewall/snitchwatch-system-daemon-pins.json']:
            dest = self.root / path; dest.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(ROOT / path, dest)
        # Product preparation can advance main's bridge pins while refresh
        # continues using a separate, explicitly accepted product checkout.
        self.accepted = Path(self.tmp.name) / 'accepted-source'
        shutil.copytree(self.root, self.accepted)
        accepted_pins = self.accepted / 'build_files/firewall/snitchwatch-system-pins.json'
        value = json.loads(accepted_pins.read_bytes())
        for key, field in [('commit', 'sourceCommit'), ('tree', 'sourceTree'), ('submoduleCommit', 'submoduleCommit')]:
            value[field] = self.policy['nativeSource'][key]
        write(accepted_pins, value)
        # Same for the daemon pins: main may carry a new daemon patch before the
        # policy accepts it, so the accepted fixture takes its identity from policy.
        accepted_daemon = self.accepted / 'build_files/firewall/snitchwatch-system-daemon-pins.json'
        value = json.loads(accepted_daemon.read_bytes())
        for key in ['commit', 'tree']:
            value['source' + key.title()] = self.policy['daemonSource'][key]
        value['patchSha256'] = self.policy['daemonPatchSha256']
        write(accepted_daemon, value)
        self.env = patch.dict(os.environ, {'CONTROL': str(self.root), 'GITHUB_REPOSITORY': 'bearyjd/bazzite-tower',
                      'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_SHA': 'a' * 40,
                      'GITHUB_RUN_ID': '17', 'GITHUB_RUN_NUMBER': '2', 'GITHUB_RUN_ATTEMPT': '1',
                      'GITHUB_WORKFLOW_REF': 'bearyjd/bazzite-tower/.github/workflows/base-refresh.yml@refs/heads/main'})
        self.env.start(); self.addCleanup(self.env.stop)
        self.data = Path(self.tmp.name) / 'data'; self.data.mkdir()
        archive(self.data / 'image.oci.tar')
        (self.data / 'rpms.tsv').write_text('kernel-core\t0\t7.2.15\togc1.1.fc45\tx86_64\n')
        records = r.rpm.parse_inventory(self.data / 'rpms.tsv')
        write(self.data / 'sbom.json', r.rpm.make_document(records, self.policy['sourceCreated']))
        self.base = self.policy['upstream'] + '@sha256:' + 'b' * 64
        self.version = '45.20261105'
        active = self.merged_policy()
        write(self.data / 'installed.json', {'profile': 'system', 'trust': {name: r.pub.file_sha(self.root / path) for name, path in r.TRUST.items()}, 'activePolicy': active.decode(), 'activePolicySha256': r.pub.sha(active), **self.native_manifests()})
        self.proof = r.evidence(self.policy, 'system', self.base, self.version, r.pub.image_identity(self.data / 'image.oci.tar'), r.pub.file_sha(self.data / 'sbom.json'), '7.2.15-ogc1.1.fc45')
        self.proof['installedSha256'] = r.pub.file_sha(self.data / 'installed.json')
        write(self.data / 'build-provenance.json', self.proof)

    def native_manifests(self, sha=None):
        return {'bridge': {'profile': 'system', 'source': self.policy['nativeSource'], 'binary': {'path': '/usr/bin/snitchwatch-bridge-cli', 'sha256': sha or 'b' * 64}},
                'daemon': {'profile': 'system', 'source': self.policy['daemonSource'], 'binary': {'path': '/usr/bin/opensnitchd', 'sha256': sha or 'd' * 64}, 'patch': {'sha256': self.policy['daemonPatchSha256']}}}

    def merged_policy(self):
        # Execute the accepted installer's merge against a realistic upstream
        # policy fixture, entirely inside the test temporary directory.
        upstream = {'default': [{'type': 'insecureAcceptAnything'}], 'transports': {
            'docker': {'': [{'type': 'reject'}], 'quay.io/example': [{'type': 'reject'}]},
            'atomic': {'example': [{'type': 'insecureAcceptAnything'}]}}}
        destination = Path(self.tmp.name) / 'merged-policy.json'
        write(destination, upstream)
        installer = (ROOT / 'build_files/build.d/15-signature-policy.sh').read_text()
        program = installer.split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
        with patch.object(sys, 'argv', ['policy-merge', str(self.root / r.TRUST['policy.json']), str(destination)]):
            exec(compile(program, 'accepted-policy-installer', 'exec'), {'__name__': '__main__'})
        return destination.read_bytes()

    def installed_files(self):
        files = {'/usr/share/bazzite-tower/snitchwatch-bridge-profile': b'system\n',
                 '/etc/containers/policy.json': self.merged_policy()}
        for kind, binary in [('bridge', '/usr/bin/snitchwatch-bridge-cli'), ('daemon', '/usr/bin/opensnitchd')]:
            files[binary] = kind.encode() + b' binary'
            manifest = self.native_manifests(r.pub.sha(files[binary]))[kind]
            files['/usr/share/snitchwatch/system-' + kind + '-manifest.json'] = r.pub.canonical(manifest)
        for name, path in r.TRUST.items():
            staged = {'cosign.pub': '/usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub', 'policy.json': '/usr/share/bazzite-tower/containers/policy.json', 'bazzite-tower.yaml': '/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml'}[name]
            files[staged] = (self.root / path).read_bytes()
        files['/etc/pki/containers/bazzite-tower-cosign.pub'] = files['/usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub']
        files['/etc/containers/registries.d/bazzite-tower.yaml'] = files['/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml']
        return files

    def extract_fixture(self, files, profile='system', firewalld_enabled=True):
        def run(argv, **kwargs):
            if argv[:2] == ['podman', 'cp']:
                self.assertTrue(argv[2].startswith('fixture-cid:'))
                Path(argv[3]).write_bytes(files[argv[2].split(':', 1)[1]])
            elif argv[:2] == ['podman', 'run']:
                self.assertEqual(argv[-2:], ['--', profile])
                if not firewalld_enabled:
                    raise subprocess.CalledProcessError(1, argv)
            else:
                self.assertEqual(argv, ['podman', 'rm', 'fixture-cid'])
        with patch.object(r, 'command', return_value='fixture-cid'), patch.object(r.subprocess, 'run', side_effect=run):
            return r.installed_profile('fixture-image', profile, self.root)

    def test_realistic_installed_merge_keeps_exact_staged_hashes(self):
        files = self.installed_files()
        self.assertNotEqual(files['/etc/containers/policy.json'], files['/usr/share/bazzite-tower/containers/policy.json'])
        result = self.extract_fixture(files)
        self.assertEqual(result['trust']['policy.json'], r.pub.file_sha(self.root / r.TRUST['policy.json']))
        self.assertEqual(result['activePolicySha256'], r.pub.sha(files['/etc/containers/policy.json']))
        merged = json.loads(result['activePolicy'])
        self.assertEqual(merged['transports']['docker']['quay.io/example'], [{'type': 'reject'}])
        self.assertEqual(merged['transports']['docker'][''], [{'type': 'reject'}])
        self.assertIn('atomic', merged['transports'])

    def test_realistic_installed_file_substitution_is_refused(self):
        originals = self.installed_files()
        for location in ['/usr/share/bazzite-tower/containers/policy.json', '/usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub', '/etc/pki/containers/bazzite-tower-cosign.pub', '/etc/containers/registries.d/bazzite-tower.yaml']:
            files = dict(originals); files[location] += b'changed'
            with self.subTest(location=location), self.assertRaises(ValueError): self.extract_fixture(files)
        for mutate in [lambda p: p.update(default=[{'type': 'insecureAcceptAnything'}]),
                       lambda p: p['transports']['docker'].update({r.DEST: [{'type': 'insecureAcceptAnything'}]}),
                       lambda p: p['transports']['docker'][r.DEST][0].update(signedIdentity={'type': 'exactRepository', 'dockerRepository': 'attacker/image'}),
                       lambda p: p['transports']['docker'].update({r.DEST + ':stable': [{'type': 'insecureAcceptAnything'}]}),
                       lambda p: p['transports']['docker'].update({r.DEST + '@sha256:' + 'a' * 64: [{'type': 'insecureAcceptAnything'}]}),
                       lambda p: p['transports']['docker'].update({r.DEST + '/child': [{'type': 'insecureAcceptAnything'}]})]:
            current = json.loads(originals['/etc/containers/policy.json']); mutate(current)
            files = dict(originals); files['/etc/containers/policy.json'] = r.pub.canonical(current)
            with self.assertRaises(ValueError): self.extract_fixture(files)

    def valid(self):
        return r.validate(self.root, self.data, 'system', self.base, self.version)

    def test_valid_artifact_and_stable_alias_identity(self):
        proof, hashes = self.valid()
        self.assertEqual(proof['channels'], ['snitchwatch-system'])
        self.assertEqual(proof['sourceCommit'], '9b10fb8c0c163c170d6843ec22211aeed39eec89')
        self.assertEqual(set(hashes), r.FILES)

    def test_policy_schema_dest_ref_profile_fail_closed(self):
        mutations = [('ref', 'refs/heads/feature'), ('destination', 'ghcr.io/attacker/image'), ('sourceCommit', 'HEAD'),
                     ('sourceTree', 'f' * 39), ('profiles', {**self.policy['profiles'], 'legacy': {'imageTag': 'latest', 'channels': ['stable', 'latest']}}),
                     ('bootstrap', {**self.policy['bootstrap'], 'legacy': {'allowMissing': True, 'digest': None}})]
        for key, value in mutations:
            with self.subTest(key=key):
                p = copy.deepcopy(self.policy); p[key] = value; write(self.path, p)
                with self.assertRaises(ValueError): r.policy(self.root)
        write(self.path, {**self.policy, 'extra': True})
        with self.assertRaises(ValueError): r.policy(self.root)

    def test_context_main_repo_and_event_guards(self):
        r.context()
        for key, value in [('GITHUB_REF', 'refs/heads/feature'), ('GITHUB_REPOSITORY', 'attacker/fork'), ('GITHUB_SHA', 'main'), ('GITHUB_EVENT_NAME', 'push'),
                           ('GITHUB_WORKFLOW_REF', 'bearyjd/bazzite-tower/.github/workflows/other.yml@refs/heads/main'),
                           ('GITHUB_WORKFLOW_REF', 'bearyjd/bazzite-tower/.github/workflows/base-refresh.yml@refs/heads/feature')]:
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(ValueError): r.context()

    def test_missing_or_noncanonical_run_identity_refused(self):
        for key in ['GITHUB_RUN_ID', 'GITHUB_RUN_NUMBER', 'GITHUB_RUN_ATTEMPT']:
            for value in ['', '0', '-1', '01', '1.0', '1e0', ' 1', '1\n']:
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                    r.context()
            with patch.dict(os.environ):
                del os.environ[key]
                with self.assertRaises(ValueError): r.context()
        with patch.dict(os.environ):
            del os.environ['GITHUB_WORKFLOW_REF']
            with self.assertRaises(ValueError): r.context()

    def test_mutable_and_wrong_repository_base_refused(self):
        for value in ['ghcr.io/ublue-os/bazzite-nvidia-open:stable', 'ghcr.io/evil/base@sha256:' + 'f' * 64]:
            with self.assertRaises(ValueError): r.immutable_base(value, self.policy)

    def test_floor_and_signed_baseline_downgrades_refused(self):
        for kernel, version in [('7.1.99-ogc9.1.fc45', self.version), ('7.2.14-ogc9.1.fc45', self.version), ('7.2.15-ogc1.0.fc45', self.version), ('7.2.15-ogc0.9.fc45', self.version), ('7.2.15-ogc1.1.fc44', self.version), ('7.2.15-ogc1.1.fc45', '45.20261104')]:
            with self.subTest(kernel=kernel, version=version), self.assertRaises(ValueError):
                r.evidence(self.policy, 'system', self.base, version, self.proof['image'], self.proof['sbomSha256'], kernel)
        previous = copy.deepcopy(self.proof); previous['kernel'] = '7.2.16-ogc1.1.fc45'
        with self.assertRaises(ValueError): r.monotonic(self.policy, self.proof, previous)
        previous = copy.deepcopy(self.proof); previous['baseVersion'] = '45.20261106'
        with self.assertRaises(ValueError): r.monotonic(self.policy, self.proof, previous)
        newer = copy.deepcopy(self.proof); newer['kernel'] = '7.3.0-ogc1.1.fc45'; newer['baseVersion'] = '45.20261106'
        r.monotonic(self.policy, newer, self.proof)

    def previous_and_new(self, previous, new):
        a = copy.deepcopy(self.proof); a['baseVersion'] = previous
        b = copy.deepcopy(self.proof); b['baseVersion'] = new
        return a, b

    def test_monotonic_orders_revision_suffixed_versions(self):
        a, b = self.previous_and_new('45.20261115', '45.20261117.1')
        r.monotonic(self.policy, b, a)
        a, b = self.previous_and_new('45.20261117.1', '45.20261117.2')
        r.monotonic(self.policy, b, a)
        a, b = self.previous_and_new('45.20261117.1', '45.20261117')
        with self.assertRaisesRegex(ValueError, 'below signed channel baseline'): r.monotonic(self.policy, b, a)

    def test_policy_and_evidence_accept_a_revision_floor(self):
        policy = copy.deepcopy(self.policy); policy['minimumBaseVersion'] = '45.20261105.1'
        write(self.path, policy)
        self.assertEqual(r.policy(self.root)['minimumBaseVersion'], '45.20261105.1')
        args = (self.base, None, self.proof['image'], self.proof['sbomSha256'], self.proof['kernel'])
        r.evidence(policy, 'system', self.base, '45.20261105.1', *args[2:])
        r.evidence(policy, 'system', self.base, '45.20261117.1', *args[2:])
        for low in ['45.20261105', '45.20261104.9']:
            with self.subTest(low=low), self.assertRaisesRegex(ValueError, 'below accepted floor'):
                r.evidence(policy, 'system', self.base, low, *args[2:])

    def test_unsafe_artifact_inventory_and_symlink_refused(self):
        extra = self.data / 'extra'; extra.write_text('bad')
        with self.assertRaises(ValueError): self.valid()
        extra.unlink(); path = self.data / 'rpms.tsv'; saved = path.read_bytes(); path.unlink(); path.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError): self.valid()
        path.unlink(); path.write_bytes(saved)

    def test_sbom_inventory_and_provenance_substitution_refused(self):
        for key, value in [('sourceCommit', 'c' * 40), ('sourceTree', 'd' * 40), ('profile', 'legacy'), ('baseImage', self.base.replace('b' * 64, 'c' * 64)), ('kernel', '7.3.0-ogc1.1.fc45')]:
            proof = copy.deepcopy(self.proof); proof[key] = value; write(self.data / 'build-provenance.json', proof)
            with self.subTest(key=key), self.assertRaises(ValueError): self.valid()
        write(self.data / 'build-provenance.json', self.proof)
        sbom = json.loads((self.data / 'sbom.json').read_bytes()); sbom['packages'][0]['versionInfo'] = '0:99.0.0-fake.x86_64'
        write(self.data / 'sbom.json', sbom)
        with self.assertRaises(ValueError): self.valid()

    def test_blob_tamper_refused(self):
        raw = (self.data / 'image.oci.tar').read_bytes().replace(b'fixture data', b'changed data')
        (self.data / 'image.oci.tar').write_bytes(raw)
        with self.assertRaises(ValueError): self.valid()

    def test_revalidation_requires_exact_fresh_validator_hashes(self):
        proof, hashes = self.valid()
        with patch.dict(os.environ, {'VALIDATED_HASHES': json.dumps(hashes), 'VALIDATED_DIGEST': proof['image']['manifestDigest']}):
            with patch.object(r, 'installed_profile', side_effect=AssertionError('publisher must not execute image')):
                r.revalidate(self.root, self.data, 'system', self.base, self.version)
            hashes['sbom.json'] = '0' * 64
            with patch.dict(os.environ, {'VALIDATED_HASHES': json.dumps(hashes)}), self.assertRaises(ValueError):
                r.revalidate(self.root, self.data, 'system', self.base, self.version)

    def test_stale_main_policy_refuses_pointer_gate(self):
        current = Path(self.tmp.name) / 'current.json'; current.write_bytes(self.path.read_bytes())
        r.fresh(self.root, current)
        current.write_bytes(current.read_bytes() + b'\n')
        with self.assertRaises(ValueError): r.fresh(self.root, current)

    def test_source_tree_and_dirty_source_refused(self):
        outputs = [self.policy['sourceCommit'], self.policy['sourceTree'], '', self.policy['sourceCreated']]
        with patch.object(r, 'command', side_effect=outputs): r.source(self.root, self.accepted)
        for outputs in [['c' * 40], [self.policy['sourceCommit'], 'd' * 40], [self.policy['sourceCommit'], self.policy['sourceTree'], '?? injected'],
                        [self.policy['sourceCommit'], self.policy['sourceTree'], '', '2026-10-24T01:20:24Z']]:
            with patch.object(r, 'command', side_effect=outputs), self.assertRaises(ValueError): r.source(self.root, self.accepted)

    def test_refresh_rejects_new_control_pins_as_accepted_product_source(self):
        outputs = [self.policy['sourceCommit'], self.policy['sourceTree'], '', self.policy['sourceCreated']]
        path = self.accepted / 'build_files/firewall/snitchwatch-system-pins.json'
        value = json.loads(path.read_bytes()); value['sourceCommit'] = 'e' * 40; write(path, value)
        with patch.object(r, 'command', side_effect=outputs), self.assertRaisesRegex(ValueError, 'accepted native source pins differ'):
            r.source(self.root, self.accepted)

    def test_refresh_rejects_accepted_daemon_pins_that_differ_from_policy(self):
        path = self.accepted / 'build_files/firewall/snitchwatch-system-daemon-pins.json'
        original = json.loads(path.read_bytes())
        for field, value in [('patchSha256', 'e' * 64), ('sourceCommit', 'e' * 40), ('sourceTree', 'e' * 40)]:
            with self.subTest(field=field):
                write(path, {**original, field: value})
                outputs = [self.policy['sourceCommit'], self.policy['sourceTree'], '', self.policy['sourceCreated']]
                with patch.object(r, 'command', side_effect=outputs), self.assertRaisesRegex(ValueError, 'accepted daemon source/patch differs'):
                    r.source(self.root, self.accepted)

    def test_installed_trust_substitution_refused(self):
        installed = json.loads((self.data / 'installed.json').read_bytes())
        installed['trust']['cosign.pub'] = '0' * 64
        write(self.data / 'installed.json', installed)
        with self.assertRaises(ValueError): self.valid()

    def test_baseline_missing_tag_auth_and_network_fail_closed(self):
        from subprocess import CompletedProcess
        def result(error): return CompletedProcess([], 1, b'', error)
        for error in [b'manifest unknown', b'unauthorized', b'connection reset', b'timeout', b'404 proxy error']:
            with patch.object(r.subprocess, 'run', return_value=result(error)), self.assertRaises(ValueError):
                r.baseline(self.root, self.data, 'system', self.root)

    def test_reviewed_system_release_requires_exact_digest_and_signature(self):
        digest = 'sha256:3f9a0d238e69917a33a23710a53963e70b64526cc8e44f9d24787944dcca1f27'
        self.assertEqual(self.policy['bootstrap']['system'], {'allowMissing': False, 'digest': digest})
        manifest = subprocess.CompletedProcess([], 0, b'reviewed release manifest', b'')
        signature = subprocess.CompletedProcess([], 0)
        with patch.object(r.pub, 'sha', return_value=digest[7:]), patch.object(r.subprocess, 'run', side_effect=[manifest, signature]) as run, patch.object(r.subprocess, 'check_output') as attestation:
            r.baseline(self.root, self.data, 'system', self.root)
            self.assertEqual(run.call_args_list[0].args[0], ['skopeo', 'inspect', '--raw', 'docker://' + r.DEST + ':snitchwatch-system'])
            self.assertEqual(run.call_args_list[1].args[0], ['timeout', '180', 'cosign', 'verify', '--key', str(self.root / 'cosign.pub'), r.DEST + '@' + digest])
            self.assertTrue(run.call_args_list[1].kwargs['check'])
            attestation.assert_not_called()
        failure = subprocess.CalledProcessError(1, ['cosign', 'verify'])
        with patch.object(r.pub, 'sha', return_value=digest[7:]), patch.object(r.subprocess, 'run', side_effect=[manifest, failure]), patch.object(r.subprocess, 'check_output') as attestation, self.assertRaises(subprocess.CalledProcessError):
            r.baseline(self.root, self.data, 'system', self.root)
        attestation.assert_not_called()

    def test_old_arbitrary_and_wrong_profile_digests_have_no_release_exception(self):
        old = 'sha256:df4ec1239abae0cbe1d4d4e27bce85d54f17e2b5155e431c2727c724aa879bf7'
        for profile, digest in [('system', old), ('system', 'sha256:' + 'f' * 64)]:
            with self.subTest(profile=profile, digest=digest), patch.object(r.pub, 'sha', return_value=digest[7:]), patch.object(r.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'manifest', b'')), patch.object(r.subprocess, 'check_output', return_value=b'[]') as attestation, self.assertRaisesRegex(ValueError, 'no destination-bound signed refresh baseline'):
                r.baseline(self.root, self.data, profile, self.root)
            self.assertIn('verify-attestation', attestation.call_args.args[0])

    def test_system_release_exception_policy_cannot_be_widened(self):
        for mutate in [lambda p: p['bootstrap']['system'].update(allowMissing=True),
                       lambda p: p['bootstrap']['system'].update(digest='sha256:df4ec1239abae0cbe1d4d4e27bce85d54f17e2b5155e431c2727c724aa879bf7'),
                       lambda p: p['bootstrap']['system'].update(digest='sha256:' + 'f' * 64),
                       lambda p: p['bootstrap'].update(legacy={'allowMissing': False, 'digest': p['bootstrap']['system']['digest']})]:
            p = copy.deepcopy(self.policy); mutate(p); write(self.path, p)
            with self.assertRaises(ValueError): r.policy(self.root)

    def test_signed_refresh_baseline_remains_destination_bound_and_monotonic(self):
        manifest = b'normal refresh manifest'
        digest = 'sha256:' + r.pub.sha(manifest)
        for profile in ['system']:
            proof = r.evidence(self.policy, profile, self.base, self.version, self.proof['image'], self.proof['sbomSha256'], self.proof['kernel'])
            write(self.data / 'build-provenance.json', proof)
            statement = {'predicateType': r.PREDICATE, 'predicate': proof,
                         'subject': [{'name': r.DEST, 'digest': {'sha256': digest[7:]}}]}
            def baseline(value):
                envelope = {'payload': base64.b64encode(r.pub.canonical(value)).decode()}
                with patch.object(r.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, manifest, b'')), patch.object(r.subprocess, 'check_output', return_value=r.pub.canonical(envelope)):
                    r.baseline(self.root, self.data, profile, self.root)
            baseline(statement)
            mutations = [lambda v: v.update(predicateType='https://example.com/other'),
                         lambda v: v['subject'][0].update(name=r.DEST + ':snitchwatch-system'),
                         lambda v: v['subject'][0]['digest'].update(sha256='f' * 64),
                         lambda v: v['predicate'].update(profile='legacy'),
                         lambda v: v['predicate'].update(repository='attacker/fork'),
                         lambda v: v['predicate'].update(workflow='.github/workflows/other.yml'),
                         lambda v: v['predicate'].update(ref='refs/heads/feature'),
                         lambda v: v['predicate'].update(baseVersion='45.20261106'),
                         lambda v: v['predicate'].update(kernel='7.2.16-ogc1.1.fc45')]
            for mutate in mutations:
                value = copy.deepcopy(statement); mutate(value)
                with self.subTest(profile=profile, value=value), self.assertRaises(ValueError): baseline(value)

    def test_none_bootstrap_requires_exact_signed_legacy_latest_without_downgrades(self):
        profile = 'none'
        digest = 'sha256:3a18ee851eb3a049e783f39c37eca006c1bf51bd776f2091f8fc73975a87bff7'
        self.assertEqual(self.policy['bootstrap'][profile], {'allowMissing': False, 'digest': digest})
        proof = dict(self.proof, profile=profile, imageTag='latest', channels=['latest'])
        write(self.data / 'build-provenance.json', proof)
        previous = dict(proof, profile='legacy', channels=['stable', 'latest'])
        manifest = subprocess.CompletedProcess([], 0, b'manifest', b'')

        def check(actual_digest, predicate):
            statement = {'predicateType': r.PREDICATE, 'predicate': predicate,
                         'subject': [{'name': r.DEST, 'digest': {'sha256': actual_digest[7:]}}]}
            envelope = {'payload': base64.b64encode(r.pub.canonical(statement)).decode()}
            with patch.object(r.pub, 'sha', return_value=actual_digest[7:]), patch.object(r.subprocess, 'run', return_value=manifest) as run, patch.object(r.subprocess, 'check_output', return_value=r.pub.canonical(envelope)):
                r.baseline(self.root, self.data, profile, self.root)
                self.assertEqual(run.call_args_list[0].args[0][-1], 'docker://' + r.DEST + ':latest')
                self.assertTrue(run.call_args_list[1].kwargs['check'])

        check(digest, previous)
        check('sha256:' + 'a' * 64, proof)
        for actual_digest, candidate in [
            ('sha256:' + 'a' * 64, previous),
            (digest, dict(previous, profile='system')),
            (digest, dict(previous, channels=['stable'])),
            (digest, dict(previous, imageTag='stable')),
            (digest, dict(previous, baseVersion='45.20991231')),
            (digest, dict(previous, kernel='99.1.1-ogc1.1.fc45')),
        ]:
            with self.subTest(actual_digest=actual_digest, candidate=candidate), self.assertRaises(ValueError):
                check(actual_digest, candidate)

        for wrong in (None, {'allowMissing': True, 'digest': digest}, {'allowMissing': False, 'digest': 'sha256:' + 'a' * 64}):
            policy = copy.deepcopy(self.policy)
            policy['bootstrap']['none'] = wrong
            write(self.path, policy)
            with self.assertRaisesRegex(ValueError, 'unreviewed bootstrap exception'):
                r.policy(self.root)
        policy = copy.deepcopy(self.policy)
        del policy['bootstrap']['none']
        write(self.path, policy)
        self.assertEqual(r.policy(self.root), policy)
        with self.assertRaisesRegex(ValueError, 'previous refresh provenance identity mismatch'):
            check(digest, previous)
        check('sha256:' + 'a' * 64, proof)

    def test_none_refresh_jobs_are_independent_and_dispatch_only(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        jobs = workflow['jobs']
        opt_in = workflow['on']['workflow_dispatch']['inputs']['publish_latest']
        self.assertEqual(opt_in['type'], 'boolean')
        self.assertIs(opt_in['default'], False)
        for name, needs in [('build-none', ['resolve']), ('validate-none', ['resolve', 'build-none']),
                            ('publish-none', ['resolve', 'validate-none'])]:
            self.assertEqual(jobs[name]['needs'], needs)
        gate = ("github.event_name == 'workflow_dispatch' && inputs.publish_latest == true && "
                "github.actor == 'bearyjd' && github.triggering_actor == 'bearyjd'")
        self.assertEqual(jobs['build-none']['if'], gate)
        self.assertEqual(jobs['publish-none']['if'],
                         "github.repository == 'bearyjd/bazzite-tower' && github.ref == 'refs/heads/main' && " + gate)
        self.assertNotIn('publish_latest', jobs['publish-system']['if'])
        self.assertIn("github.event_name == 'schedule'", jobs['publish-system']['if'])
        args = next(step['with']['build-args'] for step in jobs['build-none']['steps'] if 'build-args' in step.get('with', {}))
        self.assertIn('BASE_IMAGE=${{ needs.resolve.outputs.base }}', args)
        for arg in ['FIREWALL_DAEMON=none', 'SNITCHWATCH_BRIDGE=none', 'IMAGE_TAG=latest']:
            self.assertIn(arg, args.splitlines())
        self.assertNotIn('validate-none', jobs['publish-system']['needs'])

    def test_missing_tag_refused_for_every_run_number_and_attempt(self):
        from subprocess import CompletedProcess
        missing = CompletedProcess([], 1, b'', b'manifest unknown')
        for number, attempt in [('1', '1'), ('2', '1'), ('2', '2'), ('3', '1'), ('', '1'), ('2', '')]:
            with self.subTest(number=number, attempt=attempt), patch.dict(os.environ, {'GITHUB_RUN_NUMBER': number, 'GITHUB_RUN_ATTEMPT': attempt}), patch.object(r.subprocess, 'run', return_value=missing), self.assertRaises(ValueError):
                r.baseline(self.root, self.data, 'system', self.root)

    def test_active_policy_bytes_and_hash_are_both_bound(self):
        installed = json.loads((self.data / 'installed.json').read_bytes())
        installed['activePolicy'] += '\n'; write(self.data / 'installed.json', installed)
        with self.assertRaises(ValueError): self.valid()
        installed['activePolicySha256'] = r.pub.sha(installed['activePolicy'].encode()); write(self.data / 'installed.json', installed)
        with self.assertRaises(ValueError): self.valid()  # Exact signed installed.json provenance hash changed.

    def test_signed_subject_or_predicate_mismatch_refused(self):
        verified = Path(self.tmp.name) / 'verified'; verified.mkdir()
        digest = self.proof['image']['manifestDigest']
        def envelope(kind, predicate, subject=r.DEST):
            return {'payload': base64.b64encode(r.pub.canonical({'predicateType': kind, 'predicate': predicate,
                    'subject': [{'name': subject, 'digest': {'sha256': digest[7:]}}]})).decode()}
        sbom = json.loads((self.data / 'sbom.json').read_bytes())
        write(verified / 'sbom.json', envelope('https://spdx.dev/Document', sbom))
        write(verified / 'provenance.json', envelope(r.PREDICATE, self.proof))
        r.attestations(self.data, verified, digest)
        write(verified / 'provenance.json', envelope(r.PREDICATE, self.proof, subject=r.DEST + ':stable'))
        with self.assertRaises(ValueError): r.attestations(self.data, verified, digest)
        write(verified / 'provenance.json', envelope(r.PREDICATE, {**self.proof, 'profile': 'legacy'}))
        with self.assertRaises(ValueError): r.attestations(self.data, verified, digest)

    def test_independent_actual_rpm_query_and_native_source_checks(self):
        records = r.rpm.parse_inventory(self.data / 'rpms.tsv')
        installed = json.loads((self.data / 'installed.json').read_bytes())
        with patch.object(r.subprocess, 'run'), patch.object(r, 'command', return_value=self.proof['image']['manifestDigest']), patch.object(r, 'installed_profile', return_value=installed), patch.object(r, 'actual_inventory', return_value=records):
            r.validate(self.root, self.data, 'system', self.base, self.version, execute=True)
        with patch.object(r.subprocess, 'run'), patch.object(r, 'command', return_value=self.proof['image']['manifestDigest']), patch.object(r, 'installed_profile', return_value=installed), patch.object(r, 'actual_inventory', return_value=[]), self.assertRaises(ValueError):
            r.validate(self.root, self.data, 'system', self.base, self.version, execute=True)
        installed['daemon']['source'] = {**installed['daemon']['source'], 'commit': '0' * 40}; write(self.data / 'installed.json', installed)
        with self.assertRaises(ValueError): r.validate(self.root, self.data, 'system', self.base, self.version)

    def test_none_evidence_requires_actual_installed_marker_and_checks(self):
        files = self.installed_files()
        with patch.object(r, 'check_image_firewall') as check, self.assertRaisesRegex(ValueError, 'installed bridge profile mismatch'):
            self.extract_fixture(files, 'none')
        check.assert_not_called()
        files['/usr/share/bazzite-tower/snitchwatch-bridge-profile'] = b'none\n'
        files['/usr/share/bazzite-tower/firewall-daemon'] = b'opensnitch\n'
        with self.assertRaisesRegex(ValueError, 'installed firewall daemon mismatch'):
            self.extract_fixture(files, 'none')
        files['/usr/share/bazzite-tower/firewall-daemon'] = b'none\n'
        files['/usr/share/ublue-os/image-info.json'] = b'{"image-tag":"snitchwatch-system","image-branch":"latest"}'
        with self.assertRaisesRegex(ValueError, 'installed image tag mismatch'):
            self.extract_fixture(files, 'none')
        files['/usr/share/ublue-os/image-info.json'] = b'{"image-tag":"latest","image-branch":"latest"}'
        with patch.object(r, 'check_image_firewall') as check:
            installed = self.extract_fixture(files, 'none')
        check.assert_called_once_with('fixture-image', 'none')
        self.assertEqual(set(installed), {'profile', 'trust', 'activePolicy', 'activePolicySha256'})
        with self.assertRaises(subprocess.CalledProcessError):
            self.extract_fixture(files, 'none', firewalld_enabled=False)

        proof = r.evidence(self.policy, 'none', self.base, self.version, self.proof['image'],
                           self.proof['sbomSha256'], self.proof['kernel'])
        records = r.rpm.parse_inventory(self.data / 'rpms.tsv')
        write(self.data / 'installed.json', installed)
        proof['installedSha256'] = r.pub.file_sha(self.data / 'installed.json')
        write(self.data / 'build-provenance.json', proof)
        with patch.object(r.subprocess, 'run'), patch.object(r, 'command', return_value=proof['image']['manifestDigest']), patch.object(r, 'installed_profile', return_value=installed) as extract, patch.object(r, 'actual_inventory', return_value=records):
            r.validate(self.root, self.data, 'none', self.base, self.version, execute=True)
        extract.assert_called_once_with('localhost/bazzite-refresh-validation:none', 'none', self.root)
        with self.assertRaisesRegex(ValueError, 'installed profile/trust mismatch'):
            r.validate(self.root, self.data, 'system', self.base, self.version)
        write(self.data / 'installed.json', {**installed, **self.native_manifests()})
        with self.assertRaisesRegex(ValueError, 'invalid installed evidence inventory'):
            r.validate(self.root, self.data, 'none', self.base, self.version)

    def test_none_image_probe_is_read_only_and_network_isolated(self):
        with patch.object(r.subprocess, 'run') as run:
            r.check_image_firewall('fixture-image', 'none')
        command = run.call_args.args[0]
        for option in ['--pull=never', '--network=none', '--read-only', '--cap-drop=all',
                       '--cap-add=DAC_OVERRIDE', '--security-opt=no-new-privileges']:
            self.assertIn(option, command)
        self.assertTrue(run.call_args.kwargs['check'])
        self.assertIn("'*opensnitch*'", command[-3])

    def test_pr_workflow_probes_exact_local_image_after_each_build(self):
        jobs = yaml.safe_load((ROOT / '.github/workflows/build.yml').read_text())['jobs']
        for name, profile, tag in [('verify', 'system', '${{ matrix.tag_base }}'),
                                    ('verify-latest-stable', 'none', 'verify-latest-stable')]:
            job = jobs[name]
            self.assertEqual(job['permissions'], {'contents': 'read'})
            steps = job['steps']
            index = next(i for i, step in enumerate(steps) if step.get('name') == 'Verify firewall profile in built image')
            build = next(i for i, step in enumerate(steps) if 'build-args' in step.get('with', {}))
            self.assertGreater(index, build)
            self.assertEqual(steps[build]['with']['tags'], tag)
            self.assertEqual(steps[index]['env'], {'TAG_BASE': tag})
            self.assertEqual(steps[index]['run'],
                             'python3 ci/base-refresh.py check-image-firewall --image "localhost/${IMAGE_NAME}:${TAG_BASE}" --profile ' + profile)
        with patch.object(sys, 'argv', ['base-refresh.py', 'check-image-firewall', '--image', 'localhost/image:tag', '--profile', 'none']), patch.object(r, 'context') as context, patch.object(r, 'check_image_firewall') as probe:
            r.main()
        context.assert_not_called()
        probe.assert_called_once_with('localhost/image:tag', 'none')

    def test_firewalld_must_be_enabled_offline_for_both_profiles(self):
        fixture = """
systemctl() {
    [[ "$*" == "--root=/ is-enabled firewalld.service" ]] || return 99
    printf '%s\n' "$FIREWALLD_STATE"
    return "$FIREWALLD_STATUS"
}
find() { printf '%s' "$SNITCH_PATH"; }
getent() { return 2; }
"""
        for profile in ('system', 'none'):
            with patch.object(r.subprocess, 'run') as run:
                r.check_image_firewall('fixture-image', profile)
            argv = run.call_args.args[0]
            self.assertEqual(argv[-2:], ['--', profile])
            script = fixture + argv[-3]
            flags = argv[argv.index('fixture-image') + 1:-3]
            for state, status, path, success in [
                ('enabled', 0, '', True),
                ('enabled', 1, '', False),
                ('disabled', 1, '', False),
                ('masked', 1, '', False),
                ('enabled', 0, '/usr/bin/opensnitchd', profile == 'system'),
            ]:
                env = {**os.environ, 'FIREWALLD_STATE': state, 'FIREWALLD_STATUS': str(status), 'SNITCH_PATH': path}
                with self.subTest(profile=profile, state=state, status=status, path=path):
                    result = subprocess.run(['bash', *flags, script, '--', profile], env=env, capture_output=True)
                    self.assertEqual(result.returncode == 0, success, result.stderr.decode())

    def test_partial_alias_failure_has_recovery_summary(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        for profile, tag, guidance in [('system', 'snitchwatch-system', 'Rerun'),
                                        ('none', 'latest', 'Verify its signed digest and freshness')]:
            with self.subTest(profile=profile):
                step = next(s for s in workflow['jobs']['publish-' + profile]['steps']
                            if s.get('name', '').startswith('Reject signed baseline'))
                pointer = step['run'][step['run'].index('case "$PROFILE"'):]
                summary = Path(self.tmp.name) / ('summary-' + profile)
                env = {**os.environ, 'PROFILE': profile, 'DEST': r.DEST, 'BASE': self.base,
                       'RUNNER_TEMP': self.tmp.name, 'GITHUB_STEP_SUMMARY': str(summary),
                       'VALIDATED_DIGEST': 'sha256:' + r.pub.sha(b'{}'), 'FAILED_TAG': tag}
                mock = """skopeo() {
                  if [[ "$1" == inspect ]]; then printf '%s' '{}'; return; fi
                  if [[ "${@: -1}" == *:"$FAILED_TAG" ]]; then return 42; fi
                  return 43
                }
                """
                result = subprocess.run(['bash', '-c', 'set -euo pipefail\n' + mock + pointer],
                                        env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 42, result.stderr)
                text = summary.read_text()
                self.assertIn('REFRESH_POINTER_FAILURE', text)
                self.assertIn('attempted=' + tag + ' confirmed=none', text)
                self.assertIn('expected_digest=' + env['VALIDATED_DIGEST'], text)
                self.assertIn(guidance, text)
                self.assertNotIn('REFRESH_PASS', text)
                if profile == 'none':
                    self.assertIn('new authorized dispatch with publish_latest enabled', text)

    def test_refresh_pass_source_comes_from_the_resolved_policy_not_a_literal(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        for name in ('publish-system',):
            with self.subTest(job=name):
                job = workflow['jobs'][name]
                self.assertEqual(job['env']['SOURCE'], '${{ needs.resolve.outputs.source }}')
                passes = [line for step in job['steps'] for line in step.get('run', '').splitlines() if 'REFRESH_PASS' in line]
                self.assertEqual(len(passes), 1)
                self.assertIn('accepted_source=$SOURCE"', passes[0])
                self.assertIsNone(re.search(r'[0-9a-f]{40}', passes[0]))

    def test_refresh_prebuild_contracts_include_the_snitchwatch_stage_tests(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        step = next(s for s in workflow['jobs']['build']['steps'] if s.get('name') == 'Validate accepted source safety contracts')
        self.assertIn('python3 tests/test-snitchwatch-image-stages.py', step['run'].splitlines())

    def test_refresh_upload_artifacts_have_distinct_profile_names(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        uploads = [(job_name, step['with']['name'])
                   for job_name, job in workflow['jobs'].items()
                   for step in job['steps']
                   if step.get('uses', '').startswith('actions/upload-artifact@')]
        self.assertCountEqual(uploads, [
            ('build', 'refresh-image-${{ matrix.profile }}'),
            ('build-none', 'refresh-image-none'),
            ('publish-system', 'refresh-receipt-system'),
            ('publish-none', 'refresh-receipt-none'),
        ])
        matrix = workflow['jobs']['build']['strategy']['matrix']
        self.assertEqual(matrix['profile'], ['system'])

    def test_all_refresh_consumers_require_completed_strict_artifact_download(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        expected = {'validate-system', 'publish-system', 'validate-none', 'publish-none'}
        consumers = {name for name, job in workflow['jobs'].items()
                     if any(step.get('uses', '').startswith('actions/download-artifact@') for step in job['steps'])}
        self.assertEqual(consumers, expected)
        for name in sorted(expected):
            with self.subTest(job=name):
                steps = workflow['jobs'][name]['steps']
                downloads = [step for step in steps if step.get('uses', '').startswith('actions/download-artifact@')]
                self.assertEqual(len(downloads), 1)
                download = downloads[0]
                self.assertEqual(download['uses'], 'actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333')
                self.assertEqual(download['id'], 'download')
                self.assertEqual(download['with'], {'name': 'refresh-image-' + name.rsplit('-', 1)[1],
                                 'path': '${{ runner.temp }}/data', 'digest-mismatch': 'error', 'skip-decompress': False})
                self.assertNotIn('continue-on-error', download)
                guard = steps[steps.index(download) + 1]
                self.assertEqual(guard['name'], 'Require completed artifact download')
                self.assertEqual(guard['env'], {'DOWNLOADED_DATA': '${{ steps.download.outputs.download-path }}'})
                self.assertNotIn('${{', guard['run'])
                self.assertNotIn('continue-on-error', guard)
                self.assertNotIn('if', guard)
                gates = [i for i, step in enumerate(steps) if any(
                    token in step.get('run', '') for token in ['base-refresh.py validate ', 'base-refresh.py revalidate ',
                                                             'base-refresh.py trust ', 'cosign sign ', 'skopeo copy '])]
                self.assertTrue(gates)
                self.assertTrue(all(i > steps.index(guard) for i in gates))

    def test_refresh_download_guards_reject_missing_wrong_and_injected_output(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())
        for name in ['validate-system', 'publish-system', 'validate-none', 'publish-none']:
            guard = next(step for step in workflow['jobs'][name]['steps'] if step.get('name') == 'Require completed artifact download')
            marker = Path(self.tmp.name) / 'must-not-execute'
            for value in [self.tmp.name + '/data', None, '', '/wrong', '$(touch ' + str(marker) + ')',
                          '"; touch ' + str(marker) + '; #']:
                with self.subTest(job=name, value=value):
                    env = {**os.environ, 'RUNNER_TEMP': self.tmp.name}
                    env.pop('DOWNLOADED_DATA', None)
                    if value is not None: env['DOWNLOADED_DATA'] = value
                    result = subprocess.run(['bash', '-c', guard['run']], env=env, capture_output=True)
                    self.assertEqual(result.returncode, 0 if value == self.tmp.name + '/data' else 1)
                    self.assertFalse(marker.exists())

    def test_workflow_permission_split_and_exact_alias_gate(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text()); jobs = workflow['jobs']
        self.assertEqual(workflow['concurrency'], {'group': 'bazzite-tower-stable-writers', 'cancel-in-progress': False})
        self.assertEqual(set(workflow['on']), {'schedule', 'workflow_dispatch'})
        self.assertIn("github.ref == 'refs/heads/main'", jobs['resolve']['if'])
        for name in ['build', 'validate-system', 'build-none', 'validate-none']:
            self.assertTrue(all(value == 'read' for value in jobs[name]['permissions'].values()))
            self.assertNotIn('secrets.', json.dumps(jobs[name]))
        self.assertEqual({n for n in jobs if n.endswith('-legacy')}, set())
        for profile, tag in [('system', 'snitchwatch-system'), ('none', 'latest')]:
            steps = jobs['publish-' + profile]['steps']; text = '\n'.join(s.get('run', '') for s in steps)
            self.assertFalse(any('actions/checkout@' in s.get('uses', '') for s in steps))
            self.assertIn('contents/$path?ref=$GITHUB_SHA', text)
            self.assertNotIn('podman ', text)
            self.assertIn(' revalidate ', text); self.assertNotIn(' validate ', text)
            self.assertLess(text.index(' baseline '), text.index(' fresh '))
            self.assertLess(text.index(' fresh '), text.index('for tag in'))
            self.assertEqual(re.findall(r'channels=\(([^)]+)\)', text), [tag])
            self.assertNotIn('stable latest', text)
            attest = next(s for s in steps if s.get('name') == 'Publish GitHub build provenance for exact image digest')
            self.assertEqual(attest['with']['subject-name'], r.DEST)


class RefreshRefusals(unittest.TestCase):
    """Each refusal alone, asserted by message so that a later guard cannot stand in for a removed one."""
    setUp = RefreshTests.setUp
    native_manifests = RefreshTests.native_manifests
    merged_policy = RefreshTests.merged_policy
    installed_files = RefreshTests.installed_files
    extract_fixture = RefreshTests.extract_fixture
    valid = RefreshTests.valid

    def installed(self):
        return json.loads((self.data / 'installed.json').read_bytes())

    def reseal(self, installed=None):
        """Make provenance agree with a tampered artifact, leaving only the guard under test to refuse it."""
        if installed is not None:
            write(self.data / 'installed.json', installed)
        proof = copy.deepcopy(self.proof)
        proof['installedSha256'] = r.pub.file_sha(self.data / 'installed.json')
        proof['sbomSha256'] = r.pub.file_sha(self.data / 'sbom.json')
        write(self.data / 'build-provenance.json', proof)

    def test_host_trust_policy_rejects_everything_but_the_signed_destination(self):
        out = Path(self.tmp.name) / 'trust'
        r.trust(self.root, out)
        rule = {'type': 'sigstoreSigned', 'keyPath': str(out / 'cosign.pub'), 'signedIdentity': {'type': 'matchRepository'}}
        self.assertEqual(json.loads((out / 'policy.json').read_bytes()),
                         {'default': [{'type': 'reject'}], 'transports': {'docker': {r.DEST: [rule]}}})
        self.assertEqual((out / 'cosign.pub').read_bytes(), (self.root / 'cosign.pub').read_bytes())
        self.assertEqual((out / 'registries.d/bazzite-tower.yaml').read_bytes(), (self.root / r.TRUST['bazzite-tower.yaml']).read_bytes())
        path = self.root / r.TRUST['policy.json']; original = json.loads(path.read_bytes())
        for number, mutate in enumerate([lambda p: p.update(default=[{'type': 'insecureAcceptAnything'}]),
                                         lambda p: p['transports']['docker'].update({r.DEST: [{'type': 'insecureAcceptAnything'}]})]):
            value = copy.deepcopy(original); mutate(value); write(path, value)
            with self.subTest(number=number), self.assertRaisesRegex(ValueError, 'host trust policy mismatch'):
                r.trust(self.root, Path(self.tmp.name) / ('refused-%d' % number))

    def test_artifact_guards_refuse_tampering_that_provenance_agrees_with(self):
        original = self.installed()
        def active(value):
            current = json.loads(value['activePolicy']); current['default'] = [{'type': 'insecureAcceptAnything'}]
            value['activePolicy'] = json.dumps(current); value['activePolicySha256'] = r.pub.sha(value['activePolicy'].encode())
        for message, mutate in [
                ('installed profile/trust mismatch', lambda v: v['trust'].update({'cosign.pub': '0' * 64})),
                ('active installed policy hash mismatch', lambda v: v.update(activePolicySha256='0' * 64)),
                ('active policy global default substitution', active),
                ('installed native source substitution', lambda v: v['bridge'].update(profile='legacy')),
                ('installed native source substitution', lambda v: v['daemon'].update(source={**v['daemon']['source'], 'commit': '0' * 40})),
                ('installed native binary path substitution', lambda v: v['bridge']['binary'].update(path='/usr/local/bin/other')),
                ('invalid hash', lambda v: v['daemon']['binary'].update(sha256='none')),
                ('installed daemon patch substitution', lambda v: v['daemon']['patch'].update(sha256='0' * 64))]:
            value = copy.deepcopy(original); mutate(value); self.reseal(value)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.valid()
        self.reseal(original); self.valid()
        sbom = json.loads((self.data / 'sbom.json').read_bytes()); sbom['packages'][0]['versionInfo'] = '0:99.0.0-fake.x86_64'
        write(self.data / 'sbom.json', sbom); self.reseal()
        with self.assertRaisesRegex(ValueError, 'RPM/SPDX substitution'):
            self.valid()

    def test_artifact_member_that_is_a_symlink_or_oversized_is_refused_as_unsafe(self):
        path = self.data / 'rpms.tsv'; outside = Path(self.tmp.name) / 'outside.tsv'
        path.rename(outside); path.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'unsafe/oversized artifact'):
            self.valid()
        path.unlink(); outside.rename(path)
        with (self.data / 'installed.json').open('r+b') as stream:
            stream.truncate(16 * 1024 ** 2 + 1)
        with self.assertRaisesRegex(ValueError, 'unsafe/oversized artifact'):
            self.valid()

    def test_candidate_execution_must_reproduce_identity_profile_and_inventory(self):
        records = r.rpm.parse_inventory(self.data / 'rpms.tsv'); installed = self.installed()
        digest = self.proof['image']['manifestDigest']
        for message, loaded, extracted, queried in [
                ('loaded image identity mismatch', 'sha256:' + '0' * 64, installed, records),
                ('actual installed profile/trust/native source mismatch', digest, {**installed, 'profile': 'none'}, records),
                ('actual installed RPM inventory mismatch', digest, installed, [])]:
            with self.subTest(message=message), patch.object(r.subprocess, 'run'), patch.object(r, 'command', return_value=loaded), \
                    patch.object(r, 'installed_profile', return_value=extracted), patch.object(r, 'actual_inventory', return_value=queried), \
                    self.assertRaisesRegex(ValueError, message):
                r.validate(self.root, self.data, 'system', self.base, self.version, execute=True)

    def test_installed_native_binary_must_match_its_manifest(self):
        originals = self.installed_files()
        for binary in ('/usr/bin/snitchwatch-bridge-cli', '/usr/bin/opensnitchd'):
            files = dict(originals); files[binary] = originals[binary] + b' changed'
            with self.subTest(binary=binary), self.assertRaisesRegex(ValueError, 'installed native binary/manifest mismatch'):
                self.extract_fixture(files)

    def test_each_policy_field_is_refused_by_its_own_check(self):
        for message, mutate in [
                ('invalid refresh policy schema', lambda p: p.update(schemaVersion=2)),
                ('policy destination/upstream substitution', lambda p: p.update(upstream='ghcr.io/attacker/base')),
                ('policy destination/upstream substitution', lambda p: p.update(upstreamTag='testing')),
                ('invalid native source policy', lambda p: p['nativeSource'].pop('submoduleCommit')),
                ('invalid native source policy', lambda p: p['daemonSource'].update(extra='a' * 40)),
                ('invalid hash', lambda p: p['nativeSource'].update(commit='HEAD')),
                ('invalid hash', lambda p: p['daemonSource'].update(tree='HEAD')),
                ('invalid hash', lambda p: p.update(daemonPatchSha256='none')),
                ('invalid Bazzite version', lambda p: p.update(minimumBaseVersion='latest')),
                ('invalid/unreviewed kernel version', lambda p: p.update(minimumKernel='7.2')),
                ('invalid source timestamp', lambda p: p.update(sourceCreated='2026-10-24T01:20:24+00:00'))]:
            value = copy.deepcopy(self.policy); mutate(value); write(self.path, value)
            with self.subTest(message=message, value=value), self.assertRaisesRegex(ValueError, message):
                r.policy(self.root)

    def test_accepted_source_trust_files_must_equal_the_control_copies(self):
        outputs = [self.policy['sourceCommit'], self.policy['sourceTree'], '', self.policy['sourceCreated']]
        for name in r.TRUST.values():
            path = self.accepted / name; original = path.read_bytes(); path.write_bytes(original + b'\n')
            with self.subTest(path=name), patch.object(r, 'command', side_effect=list(outputs)), \
                    self.assertRaisesRegex(ValueError, 'accepted source trust policy/key differs from control'):
                r.source(self.root, self.accepted)
            path.write_bytes(original)

    def test_evidence_and_revalidation_refuse_each_substitution(self):
        rest = (self.proof['image'], self.proof['sbomSha256'], self.proof['kernel'])
        with self.assertRaisesRegex(ValueError, 'wrong profile'):
            r.evidence(self.policy, 'legacy', self.base, self.version, *rest)
        with self.assertRaisesRegex(ValueError, 'mutable/wrong upstream base'):
            r.evidence(self.policy, 'system', self.policy['upstream'] + ':stable', self.version, *rest)
        for digest in ['z' * 64, 'b' * 63, 'b' * 64 + '\n', 'B' * 64]:
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                r.immutable_base(self.policy['upstream'] + '@sha256:' + digest, self.policy)
        proof, hashes = self.valid()
        with patch.dict(os.environ, {'VALIDATED_HASHES': json.dumps(hashes), 'VALIDATED_DIGEST': 'sha256:' + '0' * 64}), \
                self.assertRaisesRegex(ValueError, 'validated digest changed'):
            r.revalidate(self.root, self.data, 'system', self.base, self.version)

    def test_resolve_refuses_an_upstream_version_below_the_floor(self):
        info = {'Digest': 'sha256:' + 'c' * 64, 'Labels': {'org.opencontainers.image.version': '10.20200101'}}
        out = Path(self.tmp.name) / 'out'
        with patch.dict(os.environ, {'GITHUB_OUTPUT': str(out)}), patch.object(r, 'command', return_value=json.dumps(info)), \
                patch.object(sys, 'argv', ['base-refresh.py', 'resolve', '--control', str(self.root)]), \
                self.assertRaisesRegex(ValueError, 'upstream Bazzite downgrade'):
            r.main()
        self.assertFalse(out.exists())

    def test_collect_compresses_the_layers_it_publishes(self):
        data = Path(self.tmp.name) / 'collected'

        def copy(argv, **kwargs):
            (data / 'image.oci.tar').write_bytes(b'archive')
        records = [('kernel-core', '0', '7.3.9', 'ogc1.1.fc45', 'x86_64')]
        with patch.object(r, 'installed_profile', return_value={'profile': 'system'}), \
                patch.object(r, 'actual_inventory', return_value=records), patch.object(r.rpm, 'make_document', return_value={}), \
                patch.object(r.pub, 'image_identity', return_value=self.proof['image']), \
                patch.object(r.subprocess, 'run', side_effect=copy) as run:
            r.collect(self.root, data, 'system', self.base, self.version)
        argv = run.call_args.args[0]
        # Preserving digests would keep the uncompressed layers of local storage.
        self.assertNotIn('--preserve-digests', argv)
        self.assertEqual(argv[argv.index('--dest-compress-format') + 1], 'zstd')

    def test_collect_refuses_an_existing_artifact_directory(self):
        with patch.object(r, 'installed_profile') as build, self.assertRaisesRegex(ValueError, 'new artifact directory required'):
            r.collect(self.root, self.data, 'system', self.base, self.version)
        build.assert_not_called()

    def test_refresh_actions_check_the_workflow_context_first(self):
        out = Path(self.tmp.name) / 'trust'
        with patch.dict(os.environ, {'GITHUB_REF': 'refs/heads/feature'}), \
                patch.object(sys, 'argv', ['base-refresh.py', 'trust', '--control', str(self.root), '--data', str(out)]), \
                self.assertRaisesRegex(ValueError, 'main-only refresh'):
            r.main()
        self.assertFalse(out.exists())

    def test_active_policy_needs_a_rejecting_default_and_the_exact_rule_even_when_control_agrees(self):
        path = self.root / r.TRUST['policy.json']; original = json.loads(path.read_bytes())
        for message, mutate in [
                ('active policy global default substitution', lambda p: p.update(default=[{'type': 'insecureAcceptAnything'}])),
                ('active policy repository identity substitution', lambda p: p['transports']['docker'].update({r.DEST: [{'type': 'insecureAcceptAnything'}]}))]:
            value = copy.deepcopy(original); mutate(value); write(path, value)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                r.active_policy(self.root, r.pub.canonical(value))

    def firewall_script(self, profile):
        with patch.object(r.subprocess, 'run') as run:
            r.check_image_firewall('fixture-image', profile)
        argv = run.call_args.args[0]
        # the shell options the real call passes, so dropping -e is caught
        return argv[argv.index('fixture-image') + 1:-3], argv[-3]

    def test_image_without_a_firewall_daemon_holds_no_leftovers_or_accounts(self):
        stubs = """
systemctl() { echo enabled; }
getent() { [[ " $ACCOUNTS " == *" $1:$2 "* ]] && { echo "$2:x:1:"; return 0; }; return 2; }
find() {
    local arg args=()
    for arg in "$@"; do
        case "$arg" in /usr|/etc|/usr/*|/etc/*) args+=("$ROOT$arg") ;; *) args+=("$arg") ;; esac
    done
    command find "${args[@]}"
}
"""
        for number, (leftover, accounts, clean) in enumerate([
                (None, '', True),
                ('usr/share/bazzite-tower/snitchwatch-bridge-profile', '', True),
                ('usr/bin/opensnitchd', '', False),
                ('etc/opensnitchd/default-config.json', '', False),
                ('usr/bin/snitchwatch-bridge-cli', '', False),
                ('etc/snitchwatch.conf', '', False),
                (None, 'passwd:snitchwatch', False),
                (None, 'group:snitchwatch-ui', False)]):
            root = Path(self.tmp.name) / ('root-%d' % number)
            (root / 'usr').mkdir(parents=True); (root / 'etc').mkdir()
            if leftover:
                (root / leftover).parent.mkdir(parents=True, exist_ok=True); (root / leftover).write_text('x')
            for profile in ('none', 'system'):
                flags, script = self.firewall_script(profile)
                result = subprocess.run(['bash', *flags, stubs + script, '--', profile],
                                        env={**os.environ, 'ROOT': str(root), 'ACCOUNTS': accounts}, capture_output=True, text=True)
                with self.subTest(profile=profile, leftover=leftover, accounts=accounts):
                    self.assertEqual(result.returncode == 0, clean or profile == 'system', result.stderr)

    def test_inventory_query_is_isolated_and_needs_exactly_one_kernel(self):
        def query(argv, **kwargs):
            kwargs['stdout'].write((self.data / 'rpms.tsv').read_text())
        with patch.object(r.subprocess, 'run', side_effect=query) as run:
            r.actual_inventory('fixture-image', Path(self.tmp.name) / 'queried.tsv')
        for option in ('--network=none', '--read-only'):
            self.assertIn(option, run.call_args.args[0])
        self.assertTrue(run.call_args.kwargs['check'])
        records = r.rpm.parse_inventory(self.data / 'rpms.tsv')
        for count, value in ((0, []), (2, records * 2)):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'one installed x86_64 kernel required'):
                r.inventory_kernel(value)

    def test_attestations_need_both_statements_bound_by_type_predicate_and_digest(self):
        verified = Path(self.tmp.name) / 'verified'; verified.mkdir()
        digest = self.proof['image']['manifestDigest']
        files = {'sbom': ('https://spdx.dev/Document', json.loads((self.data / 'sbom.json').read_bytes())),
                 'provenance': (r.PREDICATE, self.proof)}
        def publish(name, kind, predicate, value=digest[7:]):
            statement = {'predicateType': kind, 'predicate': predicate, 'subject': [{'name': r.DEST, 'digest': {'sha256': value}}]}
            write(verified / (name + '.json'), {'payload': base64.b64encode(r.pub.canonical(statement)).decode()})
        for name, (kind, predicate) in files.items():
            publish(name, kind, predicate)
        r.attestations(self.data, verified, digest)
        for name, (kind, predicate) in files.items():
            for label, wrong in [('predicate', (kind, {'other': True})), ('type', ('https://example.com/other', predicate)),
                                 ('digest', (kind, predicate, 'f' * 64))]:
                publish(name, *wrong)
                with self.subTest(name=name, wrong=label), self.assertRaisesRegex(ValueError, 'signed predicate/subject substitution: ' + name):
                    r.attestations(self.data, verified, digest)
                publish(name, kind, predicate)

    def test_baseline_of_another_kind_is_refused_and_queried_by_type_and_key(self):
        with self.assertRaisesRegex(ValueError, 'previous refresh provenance identity mismatch'):
            r.monotonic(self.policy, self.proof, {**self.proof, 'kind': 'release'})
        digest = 'sha256:' + r.pub.sha(b'manifest')
        statement = {'predicateType': r.PREDICATE, 'predicate': self.proof, 'subject': [{'name': r.DEST, 'digest': {'sha256': digest[7:]}}]}
        envelope = {'payload': base64.b64encode(r.pub.canonical(statement)).decode()}
        with patch.object(r.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'manifest', b'')), \
                patch.object(r.subprocess, 'check_output', return_value=r.pub.canonical(envelope)) as verify:
            r.baseline(self.root, self.data, 'system', self.root)
        self.assertEqual(verify.call_args.args[0], ['timeout', '180', 'cosign', 'verify-attestation', '--new-bundle-format',
                         '--key', str(self.root / 'cosign.pub'), '--type', r.PREDICATE, r.DEST + '@' + digest])

    def test_gh_sees_none_of_the_other_secrets_in_the_environment(self):
        calls = []
        def run(argv, **kwargs):
            calls.append(kwargs['env'])
            return subprocess.CompletedProcess(argv, 1, '', 'no attestations')
        env = {'GH_TOKEN': 'ghs_' + 'T' * 36, 'PATH': '/usr/bin', 'COSIGN_PRIVATE_KEY': 'fixture', 'SIGNING_SECRET': 'fixture',
               'GH_ENTERPRISE_TOKEN': 'fixture', 'GITHUB_TOKEN': 'fixture', 'AWS_SECRET_ACCESS_KEY': 'fixture'}
        r.upstream_check('ghcr.io/ublue-os/bazzite-nvidia-open@sha256:' + 'c' * 64, run=run, env=env)
        # An allow list, not a deny list: nothing else may reach gh, whatever it is called.
        self.assertEqual(calls[0], {'PATH': '/usr/bin', 'GH_TOKEN': env['GH_TOKEN'], 'GH_HOST': 'github.com',
                                    'GH_PROMPT_DISABLED': '1', 'GH_NO_UPDATE_NOTIFIER': '1', 'NO_COLOR': '1'})


class PolicySourceIdentity(unittest.TestCase):
    """Policy sourceCreated must be the accepted commit's committer time in UTC.

    RefreshTests feed the policy value back in as mocked git output, so they
    cannot notice a wrong timestamp (a local wall-clock time stamped with Z
    once shipped that way) or daemon fields the accepted commit does not carry.
    These read the real commit. Where it is not in the checkout (shallow clone)
    they skip, except under GitHub Actions, where the workflows fetch it first
    and its absence is a failure.
    """
    root = ROOT

    def accepted(self):
        policy = json.loads((self.root / '.github/base-refresh-policy.json').read_text())
        git = lambda *a: subprocess.run(['git', '-C', str(self.root), *a], text=True, capture_output=True)
        if git('cat-file', '-e', policy['sourceCommit'] + '^{commit}').returncode:
            message = 'accepted source commit is not present in this checkout'
            if os.environ.get('GITHUB_ACTIONS') == 'true':
                self.fail(message)
            self.skipTest(message)
        return policy, git

    def test_daemon_pins_at_the_accepted_commit_match_the_policy(self):
        policy, git = self.accepted()
        shown = git('show', policy['sourceCommit'] + ':build_files/firewall/snitchwatch-system-daemon-pins.json')
        self.assertEqual(shown.returncode, 0, shown.stderr)
        pins = json.loads(shown.stdout)
        self.assertEqual({'daemonSource': {'commit': pins['sourceCommit'], 'tree': pins['sourceTree']},
                          'daemonPatchSha256': pins['patchSha256']},
                         {key: policy[key] for key in ('daemonSource', 'daemonPatchSha256')})

    def test_source_created_is_the_commit_time_in_utc(self):
        policy, git = self.accepted()
        epoch = int(git('log', '-1', '--format=%ct', policy['sourceCommit']).stdout)
        from datetime import datetime, timezone
        expected = datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        self.assertEqual(policy['sourceCreated'], expected)
        self.assertEqual(git('rev-parse', policy['sourceCommit'] + '^{tree}').stdout.strip(), policy['sourceTree'])


def git_in(root, *args):
    identity = ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false']
    return subprocess.run(['git', '-C', str(root), *identity, *args], text=True, capture_output=True, check=True).stdout.strip()


def shims(directory, **bodies):
    """A PATH whose first entry replaces the named commands with the given sh bodies."""
    bin_dir = directory / 'bin'; bin_dir.mkdir()
    for name, body in bodies.items():
        (bin_dir / name).write_text('#!/bin/sh\n%s\n' % body)
        (bin_dir / name).chmod(0o755)
    return '%s%s%s' % (bin_dir, os.pathsep, os.environ['PATH'])


class PolicySourceIdentityGuards(unittest.TestCase):
    """The accepted-commit checks themselves, run against a synthetic repository."""
    CHECK = 'test_daemon_pins_at_the_accepted_commit_match_the_policy'
    PINS = {'sourceCommit': '2' * 40, 'sourceTree': '4' * 40, 'patchSha256': 'a' * 64}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root = Path(tmp.name)
        self.pins = self.root / 'build_files/firewall/snitchwatch-system-daemon-pins.json'
        write(self.pins, self.PINS)
        git_in(self.root, 'init', '-q'); git_in(self.root, 'add', '-A'); git_in(self.root, 'commit', '-q', '-m', 'accepted')
        self.policy = {'sourceCommit': git_in(self.root, 'rev-parse', 'HEAD'),
                       'daemonSource': {'commit': '2' * 40, 'tree': '4' * 40}, 'daemonPatchSha256': 'a' * 64}

    def check(self, policy, ci):
        write(self.root / '.github/base-refresh-policy.json', policy)
        case = PolicySourceIdentity(self.CHECK); case.root = self.root
        result = unittest.TestResult()
        with patch.dict(os.environ, {'GITHUB_ACTIONS': 'true' if ci else ''}):
            case.run(result)
        self.assertEqual(result.errors, [])
        return result

    def test_matching_policy_passes_even_after_the_working_tree_pins_moved_on(self):
        write(self.pins, {**self.PINS, 'patchSha256': 'f' * 64})
        result = self.check(self.policy, ci=True)
        self.assertEqual((result.testsRun, result.failures, result.skipped), (1, [], []))

    def test_each_wrong_daemon_policy_value_fails(self):
        wrong = {'patch hash': {'daemonPatchSha256': 'e' * 64},
                 'daemon commit': {'daemonSource': {'commit': 'e' * 40, 'tree': '4' * 40}},
                 'daemon tree': {'daemonSource': {'commit': '2' * 40, 'tree': 'e' * 40}}}
        for name, change in wrong.items():
            with self.subTest(name):
                self.assertEqual(len(self.check({**self.policy, **change}, ci=True).failures), 1)

    def test_missing_accepted_commit_fails_in_ci_and_skips_locally(self):
        absent = {**self.policy, 'sourceCommit': 'e' * 40}
        in_ci = self.check(absent, ci=True)
        self.assertEqual((len(in_ci.failures), in_ci.skipped), (1, []))
        self.assertIn('not present', in_ci.failures[0][1])
        local = self.check(absent, ci=False)
        self.assertEqual((local.failures, len(local.skipped)), ([], 1))


class AcceptedSourceFetchedInCI(unittest.TestCase):
    """CI checkouts are shallow, so each job running this file fetches the accepted commit first."""
    STEP = 'Fetch the accepted source commit'

    def callers(self):
        found = {}
        for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
            for job, body in yaml.safe_load(path.read_text())['jobs'].items():
                steps = body.get('steps', [])
                for index, step in enumerate(steps):
                    if 'tests/test-base-refresh.py' in step.get('run', ''):
                        found[(path.name, job)] = (steps[:index], step)
        return found

    def test_every_job_running_this_file_fetches_the_accepted_commit_first(self):
        callers = self.callers()
        self.assertEqual(set(callers), {('base-refresh.yml', 'resolve'), ('build.yml', 'source-gates')})
        for name, (earlier, runner) in callers.items():
            with self.subTest(job=name):
                [fetch] = [s for s in earlier if s.get('name') == self.STEP]
                [checkout] = [s for s in earlier if s.get('uses', '').startswith('actions/checkout@')]
                self.assertLess(earlier.index(checkout), earlier.index(fetch))
                self.assertEqual(fetch.get('working-directory'), checkout['with'].get('path'))
                self.assertEqual(runner.get('working-directory'), checkout['with'].get('path'))
                self.assertFalse(checkout['with']['persist-credentials'])
                self.assertEqual(set(fetch) - {'working-directory'}, {'name', 'run'})

    def script(self):
        scripts = {s['run'] for earlier, _ in self.callers().values() for s in earlier if s.get('name') == self.STEP}
        self.assertEqual(len(scripts), 1)
        return scripts.pop()

    def test_fetch_step_retries_three_times_and_fails_when_all_attempts_fail(self):
        # GitHub's run shells: without `shell:`, and with `shell: bash` (base-refresh.yml defaults).
        shells = (['bash', '-e'], ['bash', '--noprofile', '--norc', '-eo', 'pipefail'])
        waits = ['sleep 5'] * 2
        for failures, status, expected in [(0, 0, []), (1, 0, waits[:1]), (2, 0, waits), (3, 1, waits), (99, 1, waits)]:
            for shell in shells:
                with self.subTest(failures=failures, shell=shell[-1]):
                    tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); work = Path(tmp.name)
                    write(work / '.github/base-refresh-policy.json', {'sourceCommit': 'a' * 40})
                    (work / 'step.sh').write_text(self.script())
                    path = shims(work, git='echo "git $*" >> "$LOG"; [ "$(grep -c "^git " "$LOG")" -gt %d ]' % failures,
                                 sleep='echo "sleep $*" >> "$LOG"')
                    result = subprocess.run([*shell, 'step.sh'], cwd=work, capture_output=True, text=True,
                                            env={**os.environ, 'PATH': path, 'LOG': str(work / 'log')})
                    calls = (work / 'log').read_text().splitlines()
                    self.assertEqual(result.returncode != 0, bool(status), result.stderr)
                    fetch = 'git fetch --no-tags --depth=1 origin ' + 'a' * 40
                    self.assertEqual([c for c in calls if c.startswith('git ')], [fetch] * min(failures + 1, 3))
                    self.assertEqual([c for c in calls if c.startswith('sleep ')], expected)

    def test_fetch_step_makes_the_accepted_commit_available_in_a_shallow_clone(self):
        script = self.script()
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        origin = Path(tmp.name) / 'origin'; clone = Path(tmp.name) / 'clone'; origin.mkdir()
        git_in(origin, 'init', '-q'); git_in(origin, 'config', 'uploadpack.allowReachableSHA1InWant', 'true')
        git_in(origin, 'commit', '-q', '--allow-empty', '-m', 'accepted'); accepted = git_in(origin, 'rev-parse', 'HEAD')
        git_in(origin, 'commit', '-q', '--allow-empty', '-m', 'tip'); tip = git_in(origin, 'rev-parse', 'HEAD')
        git_in(origin, 'clone', '-q', '--depth', '1', origin.as_uri(), str(clone))
        present = lambda: subprocess.run(['git', '-C', str(clone), 'cat-file', '-e', accepted + '^{commit}'],
                                         capture_output=True).returncode == 0
        env = {**os.environ, 'PATH': shims(Path(tmp.name), sleep=':')}  # no real waiting between attempts
        def run(commit):
            write(clone / '.github/base-refresh-policy.json', {'sourceCommit': commit})
            return subprocess.run(['bash', '-e', '-c', script], cwd=clone, capture_output=True, text=True, env=env)
        for bad in ['main', '', 'e' * 40]:
            with self.subTest(refused=bad):
                self.assertNotEqual(run(bad).returncode, 0)
                self.assertFalse(present())
        result = run(accepted)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(present())
        self.assertEqual(git_in(clone, 'rev-parse', 'HEAD'), tip)


class BaseVersionGrammar(unittest.TestCase):
    """2026-11-17: upstream began labelling stable 45.20261117.1 (optional .N revision)."""
    def test_accepts_plain_and_revision(self):
        self.assertEqual(r.base_version('45.20261117'), (45, 20261117, 0))
        self.assertEqual(r.base_version('45.20261117.1'), (45, 20261117, 1))
        self.assertEqual(r.base_version('45.20261117.9999'), (45, 20261117, 9999))

    def test_rejects_malformed(self):
        for bad in ['', ' ', '45.20261117 ', ' 45.20261117', '45.20261117\n', '45.20261117.1\n', '45.20261117.0', '45.20261117.00',
                    '45.20261117.01', '45.20261117.1.2', '45.20261117.', '45.20261117.10000', '45.2026111', '4.20261117',
                    '45.20261117.-1', '45.20261117.a', '45.20261117.\u0661', '\u0664\u0665.20261117', 'v45.20261117', None, 45]:
            with self.subTest(bad=bad), self.assertRaises(ValueError): r.base_version(bad)

    def test_ordering_is_total_and_monotone(self):
        order = ['45.20261117', '45.20261117.1', '45.20261117.2', '45.20261117.10', '45.20261118']
        self.assertEqual(sorted(order, key=r.base_version), order)

    def test_floor_and_baseline_comparisons(self):
        self.assertGreaterEqual(r.base_version('45.20261117.1'), r.base_version('45.20261105'))
        self.assertGreaterEqual(r.base_version('45.20261117.1'), r.base_version('45.20261117'))
        self.assertLess(r.base_version('45.20261117'), r.base_version('45.20261117.1'))

    def test_resolve_uses_the_digest_pinned_inspect_version(self):
        # Previously raised ValueError('invalid Bazzite version') in the scheduled `resolve` job.
        # The :stable inspect and the @sha256: inspect disagree; the pinned one is authoritative.
        # A private policy copy with a low floor keeps this independent of the live floor.
        digest = 'sha256:' + 'c' * 64
        tag_info = {'Digest': digest, 'Labels': {'org.opencontainers.image.version': '45.20261101'}}
        pinned_info = {'Digest': digest, 'Labels': {'org.opencontainers.image.version': '45.20261117.1'}}
        def skopeo(*argv):
            return json.dumps(pinned_info if '@sha256:' in argv[-1] else tag_info)
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp) / 'control'; (control / '.github').mkdir(parents=True)
            policy = json.loads((ROOT / '.github/base-refresh-policy.json').read_bytes())
            policy['minimumBaseVersion'] = '45.20261001'
            write(control / '.github/base-refresh-policy.json', policy)
            out = Path(tmp) / 'out'
            env = {'CONTROL': str(control), 'GITHUB_OUTPUT': str(out), 'GITHUB_REPOSITORY': 'bearyjd/bazzite-tower', 'GITHUB_REF': 'refs/heads/main',
                   'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_SHA': 'a' * 40, 'GITHUB_RUN_ID': '17', 'GITHUB_RUN_NUMBER': '2', 'GITHUB_RUN_ATTEMPT': '1',
                   'GITHUB_WORKFLOW_REF': 'bearyjd/bazzite-tower/.github/workflows/base-refresh.yml@refs/heads/main'}
            with patch.dict(os.environ, env), patch.object(r, 'command', side_effect=skopeo), patch.object(r, 'upstream_check', return_value=(True, 'stub')), \
                    patch.object(sys, 'argv', ['base-refresh.py', 'resolve', '--control', str(control)]):
                r.main()
            lines = out.read_text().splitlines()
        self.assertIn('version=45.20261117.1', lines)
        self.assertNotIn('version=45.20261101', lines)
        self.assertIn('base=' + policy['upstream'] + '@' + digest, lines)


DIGEST = 'sha256:' + 'c' * 64
UPSTREAM_BASE = 'ghcr.io/ublue-os/bazzite-nvidia-open@' + DIGEST
SLSA = 'https://slsa.dev/provenance/v1'
TOKEN = 'ghs_' + 'T' * 36


def attestation_json(digest=DIGEST, predicate=SLSA, count=1):
    """Shape of `gh attestation verify --format json` (a list of verified results)."""
    entry = {'attestation': {'bundle': {}}, 'verificationResult': {
        'statement': {'predicateType': predicate, 'subject': [{'name': 'ghcr.io/ublue-os/bazzite-nvidia-open', 'digest': {'sha256': digest[7:] if isinstance(digest, str) else digest}}]}}}
    return json.dumps([entry] * count)


class Completed:
    def __init__(self, returncode=0, stdout='', stderr=''):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class UpstreamAttestationTests(unittest.TestCase):
    """The resolved upstream digest must carry a GitHub build-provenance attestation from the pinned workflow; observe records, enforce refuses."""

    ENV = {'GH_TOKEN': TOKEN}

    def policy(self, mode):
        p = json.loads((ROOT / '.github/base-refresh-policy.json').read_bytes())
        p['upstreamVerification'] = {'mode': mode}
        return p

    def runner(self, result=None, error=None):
        calls = []
        def run(argv, **kwargs):
            calls.append((argv, kwargs))
            if error: raise error
            return result
        run.calls = calls
        return run

    def verify(self, mode, result=None, error=None, env=None, base=UPSTREAM_BASE):
        run = self.runner(result, error)
        return r.verify_upstream(self.policy(mode), base, run=run, env=self.ENV if env is None else env), run

    FAILURES = {
        'wrong signer workflow': lambda: Completed(1, '', 'Error: verifying with issuer "sigstore.dev": expected SAN to match ".../other.yml", got ".../build.yml"'),
        'wrong repository': lambda: Completed(1, '', 'Error: expected SourceRepositoryURI https://github.com/ublue-os/bazzite, got https://github.com/evil/bazzite'),
        'no attestation': lambda: Completed(1, '', 'Error: no attestations found'),
        'key signature only': lambda: Completed(1, '', 'no matching attestations: expected key signature, not certificate'),
        'malformed json': lambda: Completed(0, 'not json at all'),
        'json object not list': lambda: Completed(0, '{"verificationResult": {}}'),
        'empty list': lambda: Completed(0, '[]'),
        'empty stdout': lambda: Completed(0, ''),
        'list of non-objects': lambda: Completed(0, '["x", 1]'),
        'missing statement': lambda: Completed(0, '[{"verificationResult": {}}]'),
        'subject digest mismatch': lambda: Completed(0, attestation_json('sha256:' + 'd' * 64)),
        'subject digest not a string': lambda: Completed(0, attestation_json(5)),
        'wrong predicate type': lambda: Completed(0, attestation_json(predicate='https://example.com/other')),
    }

    def test_success_is_recorded_in_both_modes(self):
        for mode in ('observe', 'enforce'):
            result, _ = self.verify(mode, Completed(0, attestation_json()))
            self.assertEqual((result['mode'], result['verified']), (mode, True))

    def test_gh_is_called_with_the_pinned_identity_and_exact_digest(self):
        _, run = self.verify('observe', Completed(0, attestation_json()))
        argv, kwargs = run.calls[0]
        self.assertEqual(argv[:3], ['gh', 'attestation', 'verify'])
        self.assertEqual(argv[3], 'oci://' + UPSTREAM_BASE)
        def flag(name): return argv[argv.index(name) + 1]
        self.assertEqual(flag('--repo'), 'ublue-os/bazzite')
        self.assertNotIn('--owner', argv)  # gh makes --owner and --repo mutually exclusive; --repo implies the owner
        self.assertEqual(flag('--signer-workflow'), 'ublue-os/bazzite/.github/workflows/build.yml')
        self.assertEqual(flag('--cert-oidc-issuer'), 'https://token.actions.githubusercontent.com')
        self.assertEqual(flag('--source-ref'), 'refs/heads/main')
        self.assertEqual(flag('--predicate-type'), SLSA)
        self.assertEqual(flag('--format'), 'json')
        self.assertIn('--deny-self-hosted-runners', argv)
        self.assertNotIn('--custom-trusted-root', argv); self.assertNotIn('--bundle', argv)
        self.assertTrue(kwargs.get('timeout')); self.assertIs(kwargs.get('shell', False), False)
        self.assertEqual(kwargs['env']['GH_HOST'], 'github.com')
        self.assertEqual(kwargs['env']['GH_PROMPT_DISABLED'], '1')

    def test_the_pinned_constants_live_in_code(self):
        self.assertEqual((r.UPSTREAM_OWNER, r.UPSTREAM_REPO), ('ublue-os', 'ublue-os/bazzite'))
        self.assertEqual(r.UPSTREAM_SIGNER_WORKFLOW, 'ublue-os/bazzite/.github/workflows/build.yml')
        self.assertEqual(r.UPSTREAM_OIDC_ISSUER, 'https://token.actions.githubusercontent.com')
        self.assertEqual(r.UPSTREAM_SOURCE_REF, 'refs/heads/main')
        self.assertTrue(r.UPSTREAM_SIGNER_WORKFLOW.startswith(r.UPSTREAM_REPO + '/'))
        self.assertTrue(r.UPSTREAM_REPO.startswith(r.UPSTREAM_OWNER + '/'))
        keys = set(json.loads((ROOT / '.github/base-refresh-policy.json').read_bytes())['upstreamVerification'])
        self.assertEqual(keys, {'mode'})  # nothing identity-related is policy-mutable

    def test_token_travels_only_in_the_environment(self):
        _, run = self.verify('observe', Completed(0, attestation_json()))
        argv, kwargs = run.calls[0]
        self.assertEqual(kwargs['env']['GH_TOKEN'], TOKEN)
        self.assertNotIn(TOKEN, ' '.join(argv))
        result, _ = self.verify('observe', Completed(0, attestation_json()), env={'GITHUB_TOKEN': TOKEN})
        self.assertTrue(result['verified'])

    def test_every_failure_is_recorded_not_raised_in_observe(self):
        for name, make in self.FAILURES.items():
            with self.subTest(name):
                result, _ = self.verify('observe', make())
                self.assertEqual((result['mode'], result['verified']), ('observe', False))
                self.assertTrue(result['detail'])

    def test_every_failure_is_refused_in_enforce(self):
        for name, make in self.FAILURES.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'upstream attestation'):
                self.verify('enforce', make())

    def test_gh_missing_api_timeout_and_os_error(self):
        cases = [('gh missing', FileNotFoundError('gh'), 'gh is not installed'),
                 ('api timeout', subprocess.TimeoutExpired('gh', 120), 'timed out'),
                 ('os error', PermissionError('denied'), 'could not run')]
        for name, error, text in cases:
            with self.subTest(name):
                result, _ = self.verify('observe', error=error)
                self.assertFalse(result['verified']); self.assertIn(text, result['detail'])
                with self.assertRaisesRegex(ValueError, 'upstream attestation'):
                    self.verify('enforce', error=error)

    def test_real_gh_emitting_invalid_utf8_is_unverified_in_observe_and_refused_in_enforce(self):
        # Real subprocess.run against a stub executable: strict text decoding would raise UnicodeDecodeError.
        for stream, code in (('stderr', 1), ('stdout', 0), ('stdout', 1)):
            with self.subTest(stream=stream, code=code), tempfile.TemporaryDirectory() as tmp:
                gh = Path(tmp) / 'gh'
                fd = '2' if stream == 'stderr' else '1'
                gh.write_text('#!/bin/sh\nprintf \'Error: \\377\\376 bad bytes\' >&%s\nexit %d\n' % (fd, code))
                gh.chmod(0o755)
                env = {'PATH': tmp + os.pathsep + os.environ.get('PATH', ''), 'GH_TOKEN': 'ghp_' + 'a' * 30}
                result = r.verify_upstream(self.policy('observe'), UPSTREAM_BASE, env=env)
                self.assertEqual((result['mode'], result['verified']), ('observe', False))
                self.assertTrue(result['detail']); self.assertNotIn('ghp_', result['detail'])
                with self.assertRaisesRegex(ValueError, 'upstream attestation'):
                    r.verify_upstream(self.policy('enforce'), UPSTREAM_BASE, env=env)

    def test_unexpected_exception_from_runner_is_unverified_in_observe_and_refused_in_enforce(self):
        for error in (UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'bad'), RecursionError('deep'), ValueError('odd')):
            with self.subTest(error=type(error).__name__):
                result, _ = self.verify('observe', error=error)
                self.assertFalse(result['verified']); self.assertIn('gh check failed', result['detail'])
                with self.assertRaisesRegex(ValueError, 'upstream attestation'):
                    self.verify('enforce', error=error)

    def test_unreachable_api_or_trust_root_is_unverified_not_fatal_in_observe(self):
        for text in ('Get "https://api.github.com/repos/ublue-os/bazzite/attestations/sha256:cc": dial tcp: i/o timeout',
                     'Error: failed to fetch trusted root: tuf: connection refused'):
            with self.subTest(text):
                result, _ = self.verify('observe', Completed(1, '', text))
                self.assertFalse(result['verified'])

    def test_missing_token_never_runs_gh(self):
        for env in ({}, {'GH_TOKEN': ''}, {'GH_TOKEN': '  ', 'GITHUB_TOKEN': ''}):
            with self.subTest(env=env):
                result, run = self.verify('observe', Completed(0, attestation_json()), env=env)
                self.assertFalse(result['verified']); self.assertIn('token', result['detail']); self.assertEqual(run.calls, [])
                with self.assertRaisesRegex(ValueError, 'upstream attestation'):
                    self.verify('enforce', Completed(0, attestation_json()), env=env)

    def test_a_mutable_foreign_or_malformed_base_is_never_handed_to_gh(self):
        bases = ['ghcr.io/ublue-os/bazzite-nvidia-open:stable', 'ghcr.io/attacker/x@' + DIGEST, UPSTREAM_BASE + ' --repo evil/x',
                 'ghcr.io/ublue-os/bazzite-nvidia-open@sha256:' + 'C' * 64, 'ghcr.io/ublue-os/bazzite-nvidia-open@sha256:' + 'c' * 63,
                 UPSTREAM_BASE + '\n', '', 'ghcr.io/ublue-os/bazzite-nvidia-open@sha256:' + 'c' * 64 + '$(id)']
        for base in bases:
            with self.subTest(base=base):
                result, run = self.verify('observe', Completed(0, attestation_json()), base=base)
                self.assertFalse(result['verified']); self.assertEqual(run.calls, [])
                with self.assertRaisesRegex(ValueError, 'upstream attestation'):
                    self.verify('enforce', Completed(0, attestation_json()), base=base)

    def test_detail_is_single_line_bounded_printable_and_token_free(self):
        noisy = Completed(1, '', 'bad\n::error::injected\r\n' + TOKEN + 'x' * 5000 + '\x1b[31m github_pat_' + 'A' * 40)
        detail = self.verify('observe', noisy)[0]['detail']
        self.assertLessEqual(len(detail), 300)
        self.assertTrue(detail.isprintable() and '\n' not in detail)
        self.assertNotIn(TOKEN, detail); self.assertNotIn('github_pat_A', detail)
        early = self.verify('observe', Completed(1, '', 'x ' + TOKEN))[0]['detail']
        self.assertNotIn(TOKEN, early)

    def test_annotation_text_cannot_inject_workflow_commands(self):
        result = {'mode': 'observe', 'verified': False, 'detail': r.clean_text('::error::boom\n::set-output name=x::1 %0A')}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            r.report_upstream(result, UPSTREAM_BASE)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].count('::'), 2)  # only the command's own delimiters
        self.assertNotIn('%0A', lines[0])

    def test_policy_schema_accepts_only_observe_or_enforce(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root / '.github/base-refresh-policy.json'
            live = json.loads((ROOT / '.github/base-refresh-policy.json').read_bytes())
            self.assertIn(live['upstreamVerification'], ({'mode': 'observe'}, {'mode': 'enforce'}))  # either is valid; the runbook flip PR changes only this value
            for mode in ('observe', 'enforce'):
                write(path, self.policy(mode)); self.assertEqual(r.policy(root)['upstreamVerification'], {'mode': mode})
            bad = [None, 'observe', {}, {'mode': 'off'}, {'mode': ''}, {'mode': True}, {'mode': 'Observe'}, {'mode': 'observe', 'extra': 1}, {'enabled': True}, {'mode': 'observe', 'owner': 'evil'}]
            for value in bad:
                with self.subTest(value=value):
                    write(path, {**self.policy('observe'), 'upstreamVerification': value})
                    with self.assertRaises(ValueError): r.policy(root)
            p = self.policy('observe'); del p['upstreamVerification']; write(path, p)
            with self.assertRaises(ValueError): r.policy(root)

    def run_action(self, mode, result=None, error=None, token=True, base=UPSTREAM_BASE):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp) / 'control'; write(control / '.github/base-refresh-policy.json', self.policy(mode))
            out, summary = Path(tmp) / 'out', Path(tmp) / 'summary'
            env = {'CONTROL': str(control), 'GITHUB_OUTPUT': str(out), 'GITHUB_STEP_SUMMARY': str(summary), 'GITHUB_REPOSITORY': 'bearyjd/bazzite-tower', 'GITHUB_REF': 'refs/heads/main',
                   'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_SHA': 'a' * 40, 'GITHUB_RUN_ID': '17', 'GITHUB_RUN_NUMBER': '2', 'GITHUB_RUN_ATTEMPT': '1',
                   'GITHUB_WORKFLOW_REF': 'bearyjd/bazzite-tower/.github/workflows/base-refresh.yml@refs/heads/main'}
            if token: env['GH_TOKEN'] = TOKEN
            else: env['GH_TOKEN'] = ''; env['GITHUB_TOKEN'] = ''  # the real runner env must not leak in
            run = self.runner(result, error); stdout = None
            try:
                with patch.dict(os.environ, env), patch.object(r.subprocess, 'run', run), \
                        patch.object(sys, 'argv', ['base-refresh.py', 'verify-upstream', '--control', str(control), '--base', base]), contextlib.redirect_stdout(io.StringIO()) as stdout:
                    r.main()
            finally:
                self.stdout = stdout.getvalue() if stdout else ''
                lines = out.read_text().splitlines() if out.exists() else []
                text = summary.read_text() if summary.exists() else ''
        return lines, text, run

    def test_action_observe_records_every_failure_and_continues(self):
        cases = [(Completed(1, '', 'Error: no attestations found'), None, True), (Completed(0, 'junk'), None, True), (None, FileNotFoundError('gh'), True),
                 (None, subprocess.TimeoutExpired('gh', 120), True), (Completed(0, attestation_json()), None, False)]
        for result, error, token in cases:
            with self.subTest(result=getattr(result, 'stderr', None), error=error, token=token):
                lines, summary, _ = self.run_action('observe', result, error, token)
                self.assertIn('upstream_signature=unverified', lines)
                self.assertIn('observe', summary); self.assertIn(DIGEST, summary); self.assertIn('UNVERIFIED', summary)
                self.assertIn('::warning title=Upstream attestation UNVERIFIED (observe mode)::', self.stdout)
                self.assertNotIn(TOKEN, self.stdout + summary)

    def test_action_observe_survives_an_unwritable_summary(self):
        with patch.object(r, 'report_upstream', side_effect=OSError('disk')):
            lines, _, _ = self.run_action('observe', Completed(0, attestation_json()))
        self.assertIn('upstream_signature=verified', lines)

    def test_action_records_success(self):
        for mode in ('observe', 'enforce'):
            lines, summary, run = self.run_action(mode, Completed(0, attestation_json()))
            self.assertIn('upstream_signature=verified', lines); self.assertEqual(len(run.calls), 1)
            self.assertIn('verified', summary); self.assertNotIn('::warning', self.stdout)

    def test_action_enforce_fails_closed(self):
        for result, error, token in [(Completed(1, '', 'no attestations'), None, True), (Completed(0, 'junk'), None, True), (None, FileNotFoundError('gh'), True),
                                     (None, subprocess.TimeoutExpired('gh', 120), True), (Completed(0, attestation_json()), None, False)]:
            with self.subTest(error=error, token=token), self.assertRaisesRegex(ValueError, 'upstream attestation'):
                self.run_action('enforce', result, error, token)

    def test_action_does_not_touch_resolve_outputs(self):
        lines, _, _ = self.run_action('observe', Completed(0, attestation_json()))
        self.assertEqual([l.split('=')[0] for l in lines], ['upstream_signature'])

    def workflow(self):
        return yaml.safe_load((ROOT / '.github/workflows/base-refresh.yml').read_text())

    def test_workflow_verify_step_is_scoped_bounded_and_unprivileged(self):
        resolve = self.workflow()['jobs']['resolve']
        self.assertEqual(resolve['permissions'], {'contents': 'read'})  # unchanged: the public attestation API needs only a token
        self.assertIn('upstream_signature', resolve['outputs'])
        steps = resolve['steps']
        index = {s.get('id'): i for i, s in enumerate(steps) if s.get('id')}
        verify = steps[index['upstream']]
        self.assertGreater(index['upstream'], index['resolve'])
        self.assertEqual(verify['env'], {'GH_TOKEN': '${{ github.token }}', 'UPSTREAM_BASE': '${{ steps.resolve.outputs.base }}'})
        self.assertIn('timeout-minutes', verify); self.assertLessEqual(verify['timeout-minutes'], 5)
        self.assertNotIn('continue-on-error', verify)  # observe mode is handled in code; a step-level mask would defeat enforce
        self.assertNotIn('${{', verify['run'])  # digest/ref values reach the shell only as env vars
        self.assertIn('verify-upstream', verify['run']); self.assertIn('"$UPSTREAM_BASE"', verify['run'])
        for i, s in enumerate(steps):
            if i != index['upstream']: self.assertNotIn('GH_TOKEN', json.dumps(s.get('env', {})) + json.dumps(s.get('with', {})))
        self.assertNotIn('GH_TOKEN', json.dumps(resolve.get('env', {})))
        self.assertNotIn('secrets.', json.dumps(resolve))
        self.assertNotIn('cosign', json.dumps(resolve))  # the key-based check and its installer are gone
        self.assertEqual(resolve['outputs']['upstream_signature'], '${{ steps.upstream.outputs.upstream_signature }}')
        self.assertNotIn('GH_TOKEN', json.dumps(self.workflow().get('env', {})))

    def test_the_key_based_check_and_its_pinned_key_are_gone(self):
        self.assertFalse((ROOT / 'ci/upstream-keys').exists())
        for name in ('UPSTREAM_KEY', 'UPSTREAM_KEY_DER_SHA256', 'pinned_upstream_key'):
            self.assertFalse(hasattr(r, name), name)
        self.assertTrue((ROOT / 'cosign.pub').exists())  # the downstream signing key is untouched


if __name__ == '__main__': unittest.main()
