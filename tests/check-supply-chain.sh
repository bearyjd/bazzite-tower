#!/usr/bin/env bash
# Source-level checks for the repository-scoped image-signature configuration.
# These run before every container build, when the host cannot inspect the
# policy files that will only exist inside the resulting image.
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
policy="${repo_root}/system_files/usr/share/bazzite-tower/containers/policy.json"
registry="${repo_root}/system_files/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml"

# Keep this byte-for-byte aligned with the final-image smoke predicate. It tests
# the complete target rule (including its sole-rule shape and key path), not just
# the presence of a matching identity field.
jq -e '.transports.docker["ghcr.io/bearyjd/bazzite-tower"] | type == "array" and length == 1 and .[0].type == "sigstoreSigned" and .[0].keyPath == "/etc/pki/containers/bazzite-tower-cosign.pub" and .[0].signedIdentity == {"type":"matchRepository"}' "${policy}" >/dev/null

python3 - "${policy}" "${registry}" "${repo_root}/Containerfile" "${repo_root}/cosign.pub" "${repo_root}/.github/workflows/build.yml" "${repo_root}/build_files/build.d/15-signature-policy.sh" "${repo_root}/scripts/install-signature-policy.sh" "${repo_root}/system_files/usr/lib/bootc/install/50-signature-policy.toml" <<'PY'
import base64
import json
import sys
import tempfile
import tomllib
from pathlib import Path

policy_path, registry_path, containerfile_path, public_key_path, workflow_path, image_installer_path, bootstrap_installer_path, install_config_path = map(Path, sys.argv[1:])
policy = json.loads(policy_path.read_text(encoding="utf-8"))
rules = policy["transports"]["docker"]["ghcr.io/bearyjd/bazzite-tower"]
assert policy["default"] == [{"type": "reject"}]
assert policy["transports"]["docker"][""] == [{"type": "insecureAcceptAnything"}]
assert len(rules) == 1
rule = rules[0]
assert rule["type"] == "sigstoreSigned"
assert rule["keyPath"] == "/etc/pki/containers/bazzite-tower-cosign.pub"
assert rule["signedIdentity"] == {"type": "matchRepository"}
assert "use-sigstore-attachments: true" in registry_path.read_text(encoding="utf-8")
assert "COPY cosign.pub /usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub" in containerfile_path.read_text(encoding="utf-8")
# A literal backslash-n makes jq reject the installed policy even though the
# source policy is valid; both image and host-bootstrap serializers must append
# a real newline.
for installer_path in (image_installer_path, bootstrap_installer_path):
    installer = installer_path.read_text(encoding="utf-8")
    assert 'json.dumps(current, indent=2) + "\\n"' in installer
    assert 'json.dumps(current, indent=2) + "\\\\n"' not in installer
    assert 'current["default"] = requested["default"]' in installer
    assert 'docker.setdefault("", requested["transports"]["docker"][""])' in installer

    program = installer.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]

    def merge(existing):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.json"
            destination = Path(tmp) / "policy.json"
            source.write_text(json.dumps(policy), encoding="utf-8")
            if existing is not None:
                destination.write_text(json.dumps(existing), encoding="utf-8")
            argv = sys.argv
            try:
                sys.argv = ["policy-merge", str(source), str(destination)]
                exec(compile(program, str(installer_path), "exec"), {"__name__": "__main__"})
            finally:
                sys.argv = argv
            return json.loads(destination.read_text(encoding="utf-8"))

    migrated = merge({
        "default": [{"type": "insecureAcceptAnything"}],
        "transports": {
            "docker": {"quay.io/example": [{"type": "reject"}]},
            "atomic": {"example": [{"type": "insecureAcceptAnything"}]},
        },
    })
    assert migrated["default"] == [{"type": "reject"}]
    assert migrated["transports"]["docker"][""] == [{"type": "insecureAcceptAnything"}]
    assert migrated["transports"]["docker"]["quay.io/example"] == [{"type": "reject"}]
    assert migrated["transports"]["atomic"]["example"] == [{"type": "insecureAcceptAnything"}]
    strict_fallback = merge({
        "default": [{"type": "insecureAcceptAnything"}],
        "transports": {"docker": {"": [{"type": "reject"}]}},
    })
    assert strict_fallback["transports"]["docker"][""] == [{"type": "reject"}]
    # A fresh host and a host that already trusts this repository too widely
    # must both end up with the signed rule, not keep or omit it.
    for existing in (None, {}, {"transports": {"docker": {"ghcr.io/bearyjd/bazzite-tower": [{"type": "insecureAcceptAnything"}]}}}):
        assert merge(existing)["transports"]["docker"]["ghcr.io/bearyjd/bazzite-tower"] == rules
assert install_config_path.read_text(encoding="utf-8").strip().endswith(
    "enforce-container-sigpolicy = true"
)
# The suffix check above also passes for a commented-out or misplaced key.
assert tomllib.loads(install_config_path.read_text(encoding="utf-8"))["install"]["enforce-container-sigpolicy"] is True
# Attachments must be enabled for this repository, under docker. Compared as
# whole uncommented lines so no YAML library is needed.
assert [line.rstrip() for line in registry_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")] == [
    "docker:", "  ghcr.io/bearyjd/bazzite-tower:", "    use-sigstore-attachments: true"]
# Where each file is installed: a moved destination leaves the host or the image
# on whatever policy, key or attachment setting it already had.
assert "COPY cosign.pub /usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub" in containerfile_path.read_text(encoding="utf-8").splitlines()
for installer_path, required in (
    (image_installer_path, (
        "install -D -m 0644 /usr/share/bazzite-tower/containers/bazzite-tower-cosign.pub /etc/pki/containers/bazzite-tower-cosign.pub",
        'install -D -m 0644 "${registry_source}" /etc/containers/registries.d/bazzite-tower.yaml',
        "policy_destination=/etc/containers/policy.json",
    )),
    (bootstrap_installer_path, (
        'key_source="${repo_root}/cosign.pub"',
        'install -D -m 0644 "${key_source}" /etc/pki/containers/bazzite-tower-cosign.pub',
        'install -D -m 0644 "${registry_source}" /etc/containers/registries.d/bazzite-tower.yaml',
        """python3 - "${policy_source}" /etc/containers/policy.json <<'PY'""",
    )),
):
    lines = installer_path.read_text(encoding="utf-8").splitlines()
    for line in required:
        assert line in lines, (installer_path.name, line)
    assigned = [line.strip() for line in lines if line.strip().startswith("registry_source=")]
    assert assigned == [{
        image_installer_path: "registry_source=/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml",
        bootstrap_installer_path: 'registry_source="${repo_root}/system_files/usr/share/bazzite-tower/containers/registries.d/bazzite-tower.yaml"',
    }[installer_path]], (installer_path.name, assigned)
key = public_key_path.read_text(encoding="utf-8")
assert key.startswith("-----BEGIN PUBLIC KEY-----") and key.rstrip().endswith("-----END PUBLIC KEY-----")
# A damaged key keeps its header and footer but verifies nothing, so every signed
# pull would be refused. cosign keys are ECDSA P-256: check the encoded point is
# on the curve. This does not pin which key is used.
der = base64.b64decode("".join(line for line in key.splitlines() if not line.startswith("-----")), validate=True)
spki_p256 = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004")
assert der.startswith(spki_p256) and len(der) == len(spki_p256) + 64
x, y = int.from_bytes(der[-64:-32], "big"), int.from_bytes(der[-32:], "big")
p = 2**256 - 2**224 + 2**192 + 2**96 - 1
b = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
assert (y * y - (x * x * x - 3 * x + b)) % p == 0
workflow = workflow_path.read_text(encoding="utf-8")
refresh = (workflow_path.parent / "base-refresh.yml").read_text(encoding="utf-8")
# build.yml is pull-request verification only since the :latest-kernel release
# lane was retired: it must not regain any publish, sign or promote capability.
# (The former release-step assertions on build.yml moved to base-refresh.yml,
# which owns publication.)
for token in ('packages: write', 'id-token: write', 'attestations: write', 'cosign sign', 'skopeo copy',
              'Push candidate to GHCR', 'Promote verified candidate tags', 'Attach signed SBOM attestation'):
    assert token not in workflow, token
assert "release:" not in workflow and "notify:" not in workflow
# The attested predicate is a strict installed-RPM inventory. Do not restore the
# unbounded whole-filesystem Syft scan, archive export, or external scanner download.
for text in (workflow, refresh):
    assert 'uses: anchore/sbom-action@' not in text
    assert 'uses: anchore/sbom-action/download-syft@' not in text
    assert 'podman save --format oci-archive' not in text
    assert 'syft/releases/download' not in text
assert 'gh attestation verify' in refresh
assert 'ci/rpm-inventory-spdx.py' in refresh and 'tests/test-rpm-inventory-spdx.sh' in refresh
assert '- name: Sign exact digest and attest RPM SPDX and base source profile' in refresh
assert 'tests/test-rpm-inventory-spdx.sh' in workflow
PY

echo "Signature policy source is valid and targets ghcr.io/bearyjd/bazzite-tower."
