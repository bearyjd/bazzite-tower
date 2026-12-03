#!/usr/bin/env python3
"""Accepted-source base refresh. Trusted control code; image/artifact bytes are data.

Only collect/validate may execute a candidate, in jobs without publication credentials.
The publisher uses revalidate, trust, fresh and attestations and never executes it.
"""
import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


pub = module('r13-publication')
rpm = module('rpm-inventory-spdx')
require = pub.require
DEST = 'ghcr.io/bearyjd/bazzite-tower'
WORKFLOW = '.github/workflows/base-refresh.yml'
PREDICATE = 'https://github.com/bearyjd/bazzite-tower/attestations/base-refresh/v1'
FILES = {'image.oci.tar', 'rpms.tsv', 'sbom.json', 'build-provenance.json', 'installed.json'}
# Pinned upstream identity for `gh attestation verify` (keyless SLSA build provenance). Code, not policy: the mutable policy only picks the mode.
# --repo and --source-ref match exactly; gh turns --signer-workflow into an unanchored prefix match, so it narrows the signer, it does not pin one file.
UPSTREAM_OWNER = 'ublue-os'
UPSTREAM_REPO = 'ublue-os/bazzite'
UPSTREAM_SIGNER_WORKFLOW = 'ublue-os/bazzite/.github/workflows/build.yml'
UPSTREAM_OIDC_ISSUER = 'https://token.actions.githubusercontent.com'
UPSTREAM_SOURCE_REF = 'refs/heads/main'
UPSTREAM_PREDICATE = 'https://slsa.dev/provenance/v1'
UPSTREAM_TIMEOUT = 120
UPSTREAM_IMAGE = 'ghcr.io/ublue-os/bazzite-nvidia-open'
DIGEST_BASE = re.compile(re.escape(UPSTREAM_IMAGE) + r'@(sha256:[0-9a-f]{64})')
UPSTREAM_MODES = ('observe', 'enforce')
TRUST = {'cosign.pub': 'cosign.pub', 'policy.json': 'system_files/usr/share/bazzite-tower/containers/policy.json',
         'bazzite-tower.yaml': 'system_files/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml'}


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def policy(root):
    value = pub.decode(pub.read(root / '.github/base-refresh-policy.json'))
    expected = {'schemaVersion', 'repository', 'ref', 'destination', 'upstream', 'upstreamTag', 'minimumBaseVersion',
                'minimumKernel', 'sourceCommit', 'sourceTree', 'sourceCreated', 'profiles', 'bootstrap', 'nativeSource', 'daemonSource', 'daemonPatchSha256', 'upstreamVerification'}
    require(set(value) == expected and value['schemaVersion'] == 1, 'invalid refresh policy schema')
    require(value['repository'] == 'bearyjd/bazzite-tower' and value['ref'] == 'refs/heads/main', 'policy repository/ref substitution')
    require(value['destination'] == DEST and value['upstream'] == 'ghcr.io/ublue-os/bazzite-nvidia-open' and value['upstreamTag'] == 'stable', 'policy destination/upstream substitution')
    for key in ('sourceCommit', 'sourceTree'):
        pub.hex_value(value[key], 40)
    require(value['profiles'] == {'legacy': {'imageTag': 'latest', 'channels': ['stable', 'latest']},
                                  'system': {'imageTag': 'snitchwatch-system', 'channels': ['snitchwatch-system']}}, 'policy profile/channel substitution')
    require(value['bootstrap'] == {'legacy': {'allowMissing': True, 'digest': None, 'runNumber': '2', 'failedRunId': '40062419690', 'failedHead': 'd8407c60f74ceafbcbc2e333198c9fd23ce4e260'}, 'system': {'allowMissing': False, 'digest': 'sha256:3f9a0d238e69917a33a23710a53963e70b64526cc8e44f9d24787944dcca1f27'}}, 'unreviewed bootstrap exception')
    require(set(value['nativeSource']) == {'commit', 'tree', 'submoduleCommit'} and set(value['daemonSource']) == {'commit', 'tree'}, 'invalid native source policy')
    for identity in [*value['nativeSource'].values(), *value['daemonSource'].values()]: pub.hex_value(identity, 40)
    pub.hex_value(value['daemonPatchSha256'])
    uv = value['upstreamVerification']
    require(isinstance(uv, dict) and set(uv) == {'mode'} and uv['mode'] in UPSTREAM_MODES, 'invalid upstream verification mode')
    base_version(value['minimumBaseVersion']); kernel_version(value['minimumKernel'])
    require(rpm.parse_created(value['sourceCreated']) == value['sourceCreated'], 'invalid source timestamp')
    return value


def context():
    require(os.environ['GITHUB_REPOSITORY'] == 'bearyjd/bazzite-tower' and os.environ['GITHUB_REF'] == 'refs/heads/main', 'main-only refresh')
    require(os.environ['GITHUB_EVENT_NAME'] in {'schedule', 'workflow_dispatch'}, 'unexpected refresh event')
    pub.hex_value(os.environ['GITHUB_SHA'], 40)
    require(os.environ.get('GITHUB_WORKFLOW_REF') == 'bearyjd/bazzite-tower/' + WORKFLOW + '@refs/heads/main', 'unexpected refresh workflow identity')
    for key in ('GITHUB_RUN_ID', 'GITHUB_RUN_NUMBER', 'GITHUB_RUN_ATTEMPT'):
        require(re.fullmatch(r'[1-9][0-9]*', os.environ.get(key, '')) is not None, 'invalid run identity: ' + key)


def base_version(value):
    # Accepted grammar: NN.NNNNNNNN or NN.NNNNNNNN.N (ASCII digits only). The optional
    # .N is a same-day upstream rebuild revision: positive, no leading zero, <= 4 digits.
    # Added 2026-11-17 when ghcr.io/ublue-os/bazzite-nvidia-open:stable became
    # 45.20261117.1 (earlier: 45.20261115, 45.20261112). Like kernel_version this stays
    # strict: any other new scheme fails closed. Absent revision orders as 0, so
    # 45.20261117 < 45.20261117.1 < 45.20261117.2 < 45.20261118.
    match = isinstance(value, str) and re.fullmatch(r'([0-9]{2})\.([0-9]{8})(?:\.([1-9][0-9]{0,3}))?', value)
    require(match, 'invalid Bazzite version')
    major, date, revision = match.groups()
    return int(major), int(date), int(revision or 0)


def kernel_version(value):
    # Deliberately fail closed on a new kernel release naming scheme: it needs
    # review before automatically becoming a hardware baseline.
    match = re.fullmatch(r'([0-9]+)\.([0-9]+)\.([0-9]+)-ogc([0-9]+)\.([0-9]+)\.fc([0-9]+)', value)
    require(match is not None, 'invalid/unreviewed kernel version')
    return tuple(map(int, match.groups()))


def immutable_base(value, p):
    require(value.startswith(p['upstream'] + '@sha256:'), 'mutable/wrong upstream base')
    pub.digest(value.split('@', 1)[1])
    return value


def clean_text(value, limit=300, secrets=()):
    """One printable ASCII line, bounded, token-free: safe for step outputs, summaries and annotations."""
    text = str(value)
    for secret in secrets:
        if secret: text = text.replace(secret, '***')
    text = re.sub(r'(gh[pousr]_|github_pat_)[A-Za-z0-9_]+', '***', text)
    return re.sub(r'[^\x20-\x7e]+', ' ', text).strip()[:limit]


def annotation_text(value):
    """Escape for a workflow-command message: no nested '::' and no %-escapes."""
    return clean_text(value).replace('%', '%25').replace('::', ': :')


def attestation_bound(output, digest):
    """gh already enforced identity through its flags; require a verified SLSA statement whose subject is exactly this digest."""
    try:
        found = json.loads(output)
    except (ValueError, RecursionError):
        return False
    if not isinstance(found, list): return False
    for entry in found:
        result = entry.get('verificationResult') if isinstance(entry, dict) else None
        statement = result.get('statement') if isinstance(result, dict) else None
        if not isinstance(statement, dict) or statement.get('predicateType') != UPSTREAM_PREDICATE: continue
        subjects = statement.get('subject')
        if isinstance(subjects, list) and any(isinstance(s, dict) and isinstance(s.get('digest'), dict) and s['digest'].get('sha256') == digest[7:] for s in subjects):
            return True
    return False


def gh_attestation_argv(base):
    return ['gh', 'attestation', 'verify', 'oci://' + base, '--repo', UPSTREAM_REPO, '--signer-workflow', UPSTREAM_SIGNER_WORKFLOW,
            '--cert-oidc-issuer', UPSTREAM_OIDC_ISSUER, '--source-ref', UPSTREAM_SOURCE_REF, '--predicate-type', UPSTREAM_PREDICATE,
            '--deny-self-hosted-runners', '--format', 'json']


def upstream_check(base, run=None, env=None, timeout=UPSTREAM_TIMEOUT):
    """Verify the immutable upstream ref with gh against the pinned identity. Returns (ok, detail); never raises (any runner failure becomes an unverified result)."""
    run = run or subprocess.run
    env = os.environ if env is None else env
    token = (env.get('GH_TOKEN') or env.get('GITHUB_TOKEN') or '').strip()
    expected = DIGEST_BASE.fullmatch(base) if isinstance(base, str) else None
    if not expected: return False, 'upstream base is not an exact ' + UPSTREAM_IMAGE + '@sha256:<64 hex> reference'
    if not token: return False, 'no GitHub token available for the attestation API'
    clean = {k: v for k, v in env.items() if k in ('PATH', 'HOME', 'XDG_CONFIG_HOME', 'DOCKER_CONFIG', 'XDG_RUNTIME_DIR', 'TMPDIR', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'LANG')}
    clean.update({'GH_TOKEN': token, 'GH_HOST': 'github.com', 'GH_PROMPT_DISABLED': '1', 'GH_NO_UPDATE_NOTIFIER': '1', 'NO_COLOR': '1'})
    try:
        done = run(gh_attestation_argv(base), capture_output=True, text=True, errors='replace', timeout=timeout, check=False, env=clean)
    except FileNotFoundError:
        return False, 'gh is not installed'
    except subprocess.TimeoutExpired:
        return False, 'gh attestation verify timed out'
    except OSError as error:
        return False, 'gh could not run: ' + clean_text(error, secrets=(token,))
    except Exception as error:  # observe must never stop the refresh: undecodable output, odd runner failures
        return False, 'gh check failed: ' + type(error).__name__ + ': ' + clean_text(error, secrets=(token,))
    if done.returncode != 0:
        return False, 'gh exit %s: %s' % (done.returncode, clean_text(done.stderr, 250, (token,)) or 'no output')
    if attestation_bound(done.stdout, expected.group(1)):
        return True, 'build provenance verified for ' + expected.group(1)
    return False, 'no verified SLSA provenance statement names ' + expected.group(1)


def verify_upstream(p, base, run=None, env=None):
    """observe records the outcome and continues; enforce refuses the refresh."""
    mode = p['upstreamVerification']['mode']
    ok, detail = upstream_check(base, run, env)
    require(ok or mode == 'observe', 'upstream attestation verification failed (enforce): ' + detail)
    return {'mode': mode, 'verified': ok, 'detail': detail}


def report_upstream(result, base):
    state = 'verified' if result['verified'] else 'UNVERIFIED'
    if not result['verified']:
        print('::warning title=Upstream attestation %s (%s mode)::%s' % (state, result['mode'], annotation_text(result['detail'])))
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a') as stream:
            stream.write('### Upstream base attestation\n- mode: `%s`\n- result: **%s**\n- base: `%s`\n- detail: %s\n' % (result['mode'], state, clean_text(base), clean_text(result['detail'])))


def source(root, source_root):
    p = policy(root)
    git = lambda *args: command('git', '-C', str(source_root), *args)
    require(git('rev-parse', 'HEAD') == p['sourceCommit'] and git('rev-parse', 'HEAD^{tree}') == p['sourceTree'], 'accepted product source/tree mismatch')
    require(not git('status', '--porcelain', '--untracked-files=all'), 'dirty accepted product source')
    require(rpm.parse_created(git('log', '-1', '--format=%cI')) == p['sourceCreated'], 'source timestamp mismatch')
    # Pins, scripts, trust files and allow/proc defaults are all bound by this
    # exact clean tree. No cherry-pick or feature source can enter a refresh.
    for path in TRUST.values():
        require(pub.file_sha(root / path) == pub.file_sha(source_root / path), 'accepted source trust policy/key differs from control')
    pins = pub.decode(pub.read(source_root / 'build_files/firewall/snitchwatch-system-pins.json'))
    daemon = pub.decode(pub.read(source_root / 'build_files/firewall/snitchwatch-system-daemon-pins.json'))
    require({k: pins[v] for k, v in [('commit', 'sourceCommit'), ('tree', 'sourceTree'), ('submoduleCommit', 'submoduleCommit')]} == p['nativeSource'], 'accepted native source pins differ from policy')
    require({k: daemon['source' + k.title()] for k in ['commit', 'tree']} == p['daemonSource'] and daemon['patchSha256'] == p['daemonPatchSha256'], 'accepted daemon source/patch differs from policy')
    return p


def evidence(p, profile, base, version, image, sbom_hash, kernel):
    require(profile in p['profiles'], 'wrong profile')
    immutable_base(base, p)
    require(base_version(version) >= base_version(p['minimumBaseVersion']), 'Bazzite downgrade below accepted floor')
    require(kernel_version(kernel) >= kernel_version(p['minimumKernel']), 'kernel downgrade below accepted floor')
    return {'schemaVersion': 1, 'kind': 'accepted-source-base-refresh', 'repository': p['repository'],
            'workflow': WORKFLOW, 'ref': p['ref'], 'controlCommit': os.environ['GITHUB_SHA'],
            'runId': int(os.environ['GITHUB_RUN_ID']), 'runAttempt': int(os.environ['GITHUB_RUN_ATTEMPT']),
            'policySha256': pub.file_sha(Path(os.environ['CONTROL']) / '.github/base-refresh-policy.json'),
            'sourceCommit': p['sourceCommit'], 'sourceTree': p['sourceTree'], 'profile': profile,
            'imageTag': p['profiles'][profile]['imageTag'], 'channels': p['profiles'][profile]['channels'],
            'baseImage': base, 'baseVersion': version, 'kernel': kernel, 'image': image, 'sbomSha256': sbom_hash}


def actual_inventory(image, out):
    with out.open('w') as stream:
        subprocess.run(['podman', 'run', '--rm', '--network=none', '--read-only', '--entrypoint', '/usr/bin/rpm', image,
                        '-qa', '--qf', '%{NAME}\t%{EPOCHNUM}\t%{VERSION}\t%{RELEASE}\t%{ARCH}\n'], stdout=stream, check=True)
    return rpm.parse_inventory(out)


def active_policy(root, data):
    """Validate the installed merge, whose unrelated rules belong to the base.

    The accepted installer preserves upstream scopes and reserializes JSON;
    its active policy cannot be byte-identical to the staged policy intent.
    """
    requested = pub.decode(pub.read(root / TRUST['policy.json']))
    current = pub.decode(data)
    require(current.get('default') == requested['default'] == [{'type': 'reject'}], 'active policy global default substitution')
    docker = current.get('transports', {}).get('docker', {})
    expected = [{'type': 'sigstoreSigned', 'keyPath': '/etc/pki/containers/bazzite-tower-cosign.pub', 'signedIdentity': {'type': 'matchRepository'}}]
    require(docker.get(DEST) == requested['transports']['docker'][DEST] == expected, 'active policy repository identity substitution')
    require(not any(scope.startswith(DEST) and scope != DEST and scope[len(DEST):len(DEST) + 1] in {':', '@', '/'} for scope in docker), 'active policy more-specific repository override')


def installed_profile(image, expected, root):
    cid = command('podman', 'create', image, '/usr/bin/true')
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'profile'
            subprocess.run(['podman', 'cp', cid + ':/usr/share/bazzite-tower/snitchwatch-bridge-profile', str(path)], check=True)
            require(path.read_text() == expected + '\n', 'installed bridge profile mismatch')
            result = {'profile': expected, 'trust': {}}
            for name, original in TRUST.items():
                location = {'cosign.pub': '/usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub', 'policy.json': '/usr/share/bazzite-tower/containers/policy.json', 'bazzite-tower.yaml': '/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml'}[name]
                subprocess.run(['podman', 'cp', cid + ':' + location, str(path)], check=True)
                require(pub.file_sha(path) == pub.file_sha(root / original), 'staged trust policy/key substitution: ' + location)
                result['trust'][name] = pub.file_sha(path)
            for name, location in [('cosign.pub', '/etc/pki/containers/bazzite-tower-cosign.pub'), ('bazzite-tower.yaml', '/etc/containers/registries.d/bazzite-tower.yaml')]:
                subprocess.run(['podman', 'cp', cid + ':' + location, str(path)], check=True)
                require(pub.file_sha(path) == result['trust'][name], 'active trust file substitution: ' + location)
            subprocess.run(['podman', 'cp', cid + ':/etc/containers/policy.json', str(path)], check=True)
            raw_policy = pub.read(path)
            active_policy(root, raw_policy)
            result['activePolicy'] = raw_policy.decode('utf-8')
            result['activePolicySha256'] = pub.sha(raw_policy)
            if expected == 'system':
                for kind, binary in [('bridge', '/usr/bin/snitchwatch-bridge-cli'), ('daemon', '/usr/bin/opensnitchd')]:
                    subprocess.run(['podman', 'cp', cid + ':/usr/share/snitchwatch/system-' + kind + '-manifest.json', str(path)], check=True)
                    manifest = pub.decode(pub.read(path))
                    subprocess.run(['podman', 'cp', cid + ':' + binary, str(path)], check=True)
                    require(manifest['binary']['path'] == binary and manifest['binary']['sha256'] == pub.file_sha(path), 'installed native binary/manifest mismatch')
                    result[kind] = manifest
            return result
    finally:
        subprocess.run(['podman', 'rm', cid], check=True, stdout=subprocess.DEVNULL)


def inventory_kernel(records):
    kernels = [v + '-' + release for name, epoch, v, release, arch in records if name == 'kernel-core' and epoch == '0' and arch == 'x86_64']
    require(len(kernels) == 1, 'one installed x86_64 kernel required')
    return kernels[0]


def collect(root, data, profile, base, version):
    p = policy(root)
    require(not data.exists(), 'new artifact directory required')
    data.mkdir()
    image = 'localhost/bazzite-tower:refresh-' + profile
    write_installed = installed_profile(image, profile, root)
    (data / 'installed.json').write_bytes(pub.canonical(write_installed))
    records = actual_inventory(image, data / 'rpms.tsv')
    (data / 'sbom.json').write_bytes(pub.canonical(rpm.make_document(records, p['sourceCreated'])))
    subprocess.run(['podman', 'unshare', 'skopeo', 'copy', '--all', '--preserve-digests', 'containers-storage:' + image,
                    'oci-archive:' + str(data / 'image.oci.tar') + ':refresh'], check=True)
    proof = evidence(p, profile, base, version, pub.image_identity(data / 'image.oci.tar'), pub.file_sha(data / 'sbom.json'), inventory_kernel(records))
    proof['installedSha256'] = pub.file_sha(data / 'installed.json')
    (data / 'build-provenance.json').write_bytes(pub.canonical(proof))


def validate(root, data, profile, base, version, execute=False):
    p = policy(root)
    require(set(path.name for path in data.iterdir()) == FILES, 'unexpected artifact inventory')
    for path in data.iterdir():
        limit = 40 * 1024 ** 3 if path.name == 'image.oci.tar' else 16 * 1024 ** 2
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= limit, 'unsafe/oversized artifact')
    records = rpm.parse_inventory(data / 'rpms.tsv')
    require(pub.decode(pub.read(data / 'sbom.json')) == rpm.make_document(records, p['sourceCreated']), 'RPM/SPDX substitution')
    proof = evidence(p, profile, base, version, pub.image_identity(data / 'image.oci.tar'), pub.file_sha(data / 'sbom.json'), inventory_kernel(records))
    installed = pub.decode(pub.read(data / 'installed.json'))
    require(installed['profile'] == profile and installed['trust'] == {name: pub.file_sha(root / path) for name, path in TRUST.items()}, 'installed profile/trust mismatch')
    require(set(installed) == ({'profile', 'trust', 'activePolicy', 'activePolicySha256', 'bridge', 'daemon'} if profile == 'system' else {'profile', 'trust', 'activePolicy', 'activePolicySha256'}), 'invalid installed evidence inventory')
    raw_policy = installed['activePolicy'].encode('utf-8')
    require(pub.sha(raw_policy) == installed['activePolicySha256'], 'active installed policy hash mismatch')
    active_policy(root, raw_policy)
    if profile == 'system':
        for kind, binary in [('bridge', '/usr/bin/snitchwatch-bridge-cli'), ('daemon', '/usr/bin/opensnitchd')]:
            manifest = installed[kind]
            require(manifest['profile'] == 'system' and manifest['source'] == p['nativeSource' if kind == 'bridge' else 'daemonSource'], 'installed native source substitution')
            require(manifest['binary']['path'] == binary, 'installed native binary path substitution')
            pub.hex_value(manifest['binary']['sha256'])
        require(installed['daemon']['patch']['sha256'] == p['daemonPatchSha256'], 'installed daemon patch substitution')
    proof['installedSha256'] = pub.file_sha(data / 'installed.json')
    require(pub.decode(pub.read(data / 'build-provenance.json')) == proof, 'base/source/profile/provenance substitution')
    if execute:
        # This branch belongs ONLY to the fresh job with no publish/sign/attest
        # permissions. Never call it from the privileged publisher.
        image = 'localhost/bazzite-refresh-validation:' + profile
        subprocess.run(['podman', 'unshare', 'skopeo', 'copy', '--all', '--preserve-digests',
                        'oci-archive:' + str(data / 'image.oci.tar') + ':refresh', 'containers-storage:' + image], check=True)
        require(command('podman', 'image', 'inspect', '--format', '{{.Digest}}', image) == proof['image']['manifestDigest'], 'loaded image identity mismatch')
        require(installed_profile(image, profile, root) == installed, 'actual installed profile/trust/native source mismatch')
        with tempfile.TemporaryDirectory() as tmp:
            require(actual_inventory(image, Path(tmp) / 'rpms.tsv') == records, 'actual installed RPM inventory mismatch')
    hashes = {name: pub.file_sha(data / name) for name in sorted(FILES)}
    return proof, hashes


def revalidate(root, data, profile, base, version):
    proof, hashes = validate(root, data, profile, base, version)
    require(hashes == pub.decode(os.environ['VALIDATED_HASHES'].encode()), 'validated artifact bytes changed')
    require(proof['image']['manifestDigest'] == os.environ['VALIDATED_DIGEST'], 'validated digest changed')
    return proof


def trust(root, out):
    out.mkdir(); (out / 'registries.d').mkdir()
    shutil.copyfile(root / 'cosign.pub', out / 'cosign.pub')
    value = pub.decode(pub.read(root / TRUST['policy.json']))
    rule = [{'type': 'sigstoreSigned', 'keyPath': '/etc/pki/containers/bazzite-tower-cosign.pub', 'signedIdentity': {'type': 'matchRepository'}}]
    require(value['default'] == [{'type': 'reject'}] and value['transports']['docker'][DEST] == rule, 'host trust policy mismatch')
    rule[0]['keyPath'] = str(out / 'cosign.pub')
    (out / 'policy.json').write_bytes(pub.canonical({'default': [{'type': 'reject'}], 'transports': {'docker': {DEST: rule}}}))
    shutil.copyfile(root / TRUST['bazzite-tower.yaml'], out / 'registries.d/bazzite-tower.yaml')


def fresh(root, current):
    policy(root)
    require(pub.read(root / '.github/base-refresh-policy.json') == pub.read(current), 'stale main policy: pointers must not move')


def envelopes(path):
    result = []
    for line in pub.read(path).decode().splitlines():
        if line.strip():
            raw = pub.decode(line.encode())
            for item in raw if isinstance(raw, list) else [raw]:
                result.append(pub.decode(base64.b64decode(item['payload'], validate=True)))
    return result


def attestations(data, verified, digest):
    for name, kind, file in [('sbom', 'https://spdx.dev/Document', 'sbom.json'), ('provenance', PREDICATE, 'build-provenance.json')]:
        expected = pub.decode(pub.read(data / file))
        require(any(v.get('predicateType') == kind and v.get('predicate') == expected and
                    any(s == {'name': DEST, 'digest': {'sha256': digest[7:]}} for s in v.get('subject', []))
                    for v in envelopes(verified / (name + '.json'))), 'signed predicate/subject substitution: ' + name)


def monotonic(p, proof, previous):
    require(previous.get('kind') == 'accepted-source-base-refresh' and previous.get('repository') == p['repository'] and
            previous.get('workflow') == WORKFLOW and previous.get('ref') == p['ref'] and previous.get('profile') == proof['profile'], 'previous refresh provenance identity mismatch')
    require(base_version(proof['baseVersion']) >= base_version(previous['baseVersion']), 'Bazzite downgrade below signed channel baseline')
    require(kernel_version(proof['kernel']) >= kernel_version(previous['kernel']), 'kernel downgrade below signed channel baseline')


def bootstrap_failure(p):
    """Check the reviewed run2 recovery's immutable failed-run evidence."""
    recovery = p['bootstrap']['legacy']
    route = 'repos/' + p['repository'] + '/actions/runs/' + recovery['failedRunId']
    previous = pub.decode(command('gh', 'api', route).encode())
    expected = {'id': int(recovery['failedRunId']), 'head_sha': recovery['failedHead'],
                'path': WORKFLOW, 'event': 'workflow_dispatch', 'head_branch': 'main',
                'run_number': 1, 'run_attempt': 1, 'status': 'completed', 'conclusion': 'failure'}
    require(all(previous.get(key) == value for key, value in expected.items()) and
            previous.get('repository', {}).get('full_name') == p['repository'], 'bootstrap recovery failed-run identity/status mismatch')
    packet = pub.decode(command('gh', 'api', route + '/attempts/1/jobs?per_page=100').encode())
    jobs = packet.get('jobs', [])
    require(isinstance(packet.get('total_count'), int) and 0 < packet['total_count'] <= 100 and
            len(jobs) == packet['total_count'] and all(job.get('status') == 'completed' for job in jobs), 'bootstrap recovery incomplete job evidence')
    publishers = [job for job in jobs if job.get('name') in {'publish-legacy', 'publish-system'}]
    require(len(publishers) == 2 and {job['name'] for job in publishers} == {'publish-legacy', 'publish-system'} and
            all(job.get('conclusion') == 'skipped' for job in publishers), 'bootstrap recovery publication was not conclusively skipped')


def baseline(root, data, profile, trust_root):
    p = policy(root)
    proof = pub.decode(pub.read(data / 'build-provenance.json'))
    channel = p['profiles'][profile]['channels'][0]
    result = subprocess.run(['skopeo', 'inspect', '--raw', 'docker://' + DEST + ':' + channel], capture_output=True)
    if result.returncode:
        # The first-ever run failed before publication. This reviewed recovery
        # permits exactly server run2/attempt1, with API-confirmed failed run1
        # evidence and both publishers skipped. Later missing tags still HOLD.
        require(p['bootstrap'][profile]['allowMissing'] and
                os.environ.get('GITHUB_RUN_NUMBER') == p['bootstrap']['legacy']['runNumber'] and
                os.environ.get('GITHUB_RUN_ATTEMPT') == '1' and
                b'manifest unknown' in result.stderr.lower(), 'cannot establish signed channel baseline; reviewed missing-tag recovery requires workflow run2 and first attempt')
        bootstrap_failure(p)
        return
    current_digest = 'sha256:' + pub.sha(result.stdout)
    image = DEST + '@' + current_digest
    subprocess.run(['timeout', '180', 'cosign', 'verify', '--key', str(trust_root / 'cosign.pub'), image], check=True, stdout=subprocess.DEVNULL)
    if current_digest == p['bootstrap'][profile]['digest']:
        return  # Exact reviewed, key-signed system release digest only.
    verified = subprocess.check_output(['timeout', '180', 'cosign', 'verify-attestation', '--new-bundle-format', '--key', str(trust_root / 'cosign.pub'), '--type', PREDICATE, image])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'baseline.json'; path.write_bytes(verified)
        values = [v['predicate'] for v in envelopes(path) if v.get('predicateType') == PREDICATE and
                  any(s == {'name': DEST, 'digest': {'sha256': current_digest[7:]}} for s in v.get('subject', []))]
    require(values, 'no destination-bound signed refresh baseline')
    for previous in values:
        monotonic(p, proof, previous)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['resolve', 'verify-upstream', 'source', 'collect', 'validate', 'revalidate', 'trust', 'fresh', 'attestations', 'baseline'])
    parser.add_argument('--control', type=Path, required=True)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--data', type=Path)
    parser.add_argument('--profile', choices=['legacy', 'system'])
    parser.add_argument('--base'); parser.add_argument('--version')
    parser.add_argument('--current', type=Path)
    args = parser.parse_args()
    os.environ['CONTROL'] = str(args.control)
    context(); p = policy(args.control)
    if args.action == 'resolve':
        # Resolve stable once. Every later pull uses only this exact digest.
        ref = p['upstream'] + ':' + p['upstreamTag']
        info = pub.decode(command('skopeo', 'inspect', '--override-os', 'linux', '--override-arch', 'amd64', 'docker://' + ref).encode())
        base = immutable_base(p['upstream'] + '@' + pub.digest(info['Digest']), p)
        info = pub.decode(command('skopeo', 'inspect', '--override-os', 'linux', '--override-arch', 'amd64', 'docker://' + base).encode())
        version = info['Labels']['org.opencontainers.image.version']
        require(base_version(version) >= base_version(p['minimumBaseVersion']), 'upstream Bazzite downgrade')
        pub.output({'base': base, 'version': version, 'source': p['sourceCommit'], 'policy': pub.file_sha(args.control / '.github/base-refresh-policy.json')})
    elif args.action == 'verify-upstream':
        # Separate step so only it receives GH_TOKEN. observe never fails the refresh; enforce raises before any output.
        result = verify_upstream(p, args.base or '')
        try: report_upstream(result, args.base or '')
        except OSError as error: print('::warning::upstream attestation report not written: ' + annotation_text(error))
        pub.output({'upstream_signature': 'verified' if result['verified'] else 'unverified'})
    elif args.action == 'source': source(args.control, args.source)
    elif args.action == 'collect': collect(args.control, args.data, args.profile, args.base, args.version)
    elif args.action == 'validate':
        proof, hashes = validate(args.control, args.data, args.profile, args.base, args.version, execute=True)
        pub.output({'digest': proof['image']['manifestDigest'], 'hashes': json.dumps(hashes, separators=(',', ':'))})
    elif args.action == 'revalidate': revalidate(args.control, args.data, args.profile, args.base, args.version)
    elif args.action == 'trust': trust(args.control, args.data)
    elif args.action == 'fresh': fresh(args.control, args.current)
    elif args.action == 'baseline': baseline(args.control, args.data, args.profile, args.current)
    elif args.action == 'attestations': attestations(args.data, args.current, os.environ['VALIDATED_DIGEST'])


if __name__ == '__main__':
    main()
