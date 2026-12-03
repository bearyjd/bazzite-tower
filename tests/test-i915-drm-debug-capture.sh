#!/usr/bin/env bash
# Offline test for scripts/i915-drm-debug-capture.sh output handling and input
# validation. No sudo, no root-only knobs: journalctl is a PATH stub, the
# script's `grab` and argument validation never need root, and everything lives
# in a throwaway directory.
set -uo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script="${repo_root}/scripts/i915-drm-debug-capture.sh"

tmp=$(mktemp -d)
trap 'rm -rf "${tmp}"' EXIT
fail=0
ok() { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

mkdir -p "${tmp}/bin"
cat >"${tmp}/bin/journalctl" <<'STUB'
#!/usr/bin/env bash
echo "2020-01-01T10:00:00+0000 host kernel: i915 0000:00:02.0: [drm] stub line"
STUB
chmod +x "${tmp}/bin/journalctl"
export PATH="${tmp}/bin:${PATH}"
when='2020-01-01 10:00:00'
name='i915-drmdebug-20200101-100000.log'

# check <description> <command...>: ok if the command succeeds.
check() { if "${@:2}"; then ok "$1"; else bad "$1"; fi; }
fails() { ! "$@"; }
same() { [ "$(cat "$1")" = "$2" ]; }
mode_is() { [ "$(stat -c %a "$1")" = "$2" ]; }
missing() { [ ! -e "$1" ]; }
stderr_has() { grep -q "$1" "${tmp}/stderr"; }

run() { "${script}" "$@" >"${tmp}/stdout" 2>"${tmp}/stderr"; }

# --- 1. A pre-planted symlink at the output name must not be followed.
victim="${tmp}/victim"
echo precious >"${victim}"
work="${tmp}/work"
mkdir -m 700 "${work}"
ln -s "${victim}" "${work}/${name}"
check "symlinked output name is refused" fails env -C "${work}" I915_CAPTURE_DIR="${work}" "${script}" grab "${when}"
check "symlink target untouched" same "${victim}" precious

# --- 2. An existing regular file is not clobbered either.
work2="${tmp}/work2"
mkdir -m 700 "${work2}"
echo keep >"${work2}/${name}"
check "existing output file is refused" fails env -C "${work2}" I915_CAPTURE_DIR="${work2}" "${script}" grab "${when}"
check "existing output file is not clobbered" same "${work2}/${name}" keep

# --- 3. A caller-supplied output dir that is a symlink or group/world-writable is refused.
ln -s "${work}" "${tmp}/dirlink"
check "symlinked output dir is refused" fails env I915_CAPTURE_DIR="${tmp}/dirlink" "${script}" grab "${when}"
work3="${tmp}/work3"
mkdir "${work3}"
chmod 777 "${work3}"
check "world-writable output dir is refused" fails env I915_CAPTURE_DIR="${work3}" "${script}" grab "${when}"

# --- 4. Default: a fresh private (0700) directory holding a 0600 file.
mkdir "${tmp}/tmpdir" "${tmp}/cwd"
check "default run succeeds" env -C "${tmp}/cwd" TMPDIR="${tmp}/tmpdir" "${script}" grab "${when}"
out=$(find "${tmp}/tmpdir" -type f -name "${name}" | head -n1)
check "default run writes into a fresh directory" test -n "${out}"
check "output file mode is 0600" mode_is "${out:-/nonexistent}" 600
check "output dir mode is 0700" mode_is "$(dirname "${out:-/nonexistent}")" 700
check "capture content written" grep -q 'stub line' "${out:-/nonexistent}"
check "nothing written into the current directory" missing "${tmp}/cwd/${name}"

# --- 5. Caller input is validated before any arithmetic can evaluate it.
marker="${tmp}/pwned"
evil="a[\$(touch ${marker})]"
check "non-numeric mask rejected" fails run on "${evil}"
check "non-numeric mask rejected up front" stderr_has 'invalid mask'
check "mask expression not evaluated" missing "${marker}"
check "non-numeric window rejected" fails env TMPDIR="${tmp}/tmpdir" "${script}" grab "${when}" "${evil}"
run grab "${when}" "${evil}" || true
check "non-numeric window rejected up front" stderr_has 'invalid window'
check "window expression not evaluated" missing "${marker}"
run on 0x114 || true
check "valid hex mask passes validation" fails stderr_has 'invalid mask'

if [ "${fail}" -eq 0 ]; then echo "PASS"; else echo "FAILED"; exit 1; fi
