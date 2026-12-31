#!/usr/bin/env bash
# Offline behavioural check of the udisks mounted-btrfs polkit rule shipped in
# system_files/. Emulates polkit's rule engine with node (no polkit, no network):
# rule files are evaluated in lexical filename order and the first non-undefined
# result wins. action.lookup() and polkit.spawn() are mocked; spawn throws on a
# non-zero exit exactly like polkit's, and succeeds only for a fixture "mounted"
# fsid. "stock" below means the rule returned undefined, so polkit falls back to
# the action's own default (AUTH_ADMIN). This validates the rule's JS syntax and
# logic only, NOT real polkitd behaviour (sandbox, detail keys and /sys
# visibility need the laptop; see docs/RUNBOOK.md "Disk-mount prompt for the
# system disk").
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
rule="${repo_root}/system_files/usr/share/polkit-1/rules.d/48-bazzite-tower-udisks-mounted-btrfs.rules"

# Self-test of the node-missing path: rerun this script with a PATH that has no
# node and assert CI=1 -> exit 1 + FAILED message, CI unset -> exit 0 + SKIPPED.
if [[ -z "${POLKIT_RULE_NO_NODE_SELFTEST:-}" ]]; then
    nonode=$(mktemp -d)
    trap 'rm -rf "${nonode}"' EXIT
    ln -s "$(command -v dirname)" "${nonode}/dirname"
    bash_bin=$(command -v bash)
    rc=0
    out=$(env PATH="${nonode}" POLKIT_RULE_NO_NODE_SELFTEST=1 CI=1 "${bash_bin}" "${BASH_SOURCE[0]}" 2>&1) || rc=$?
    if [[ "${rc}" -ne 1 || "${out}" != *"node not found: udisks mounted-btrfs polkit rule check FAILED (CI requires node)"* ]]; then
        echo "FAIL no-node self-test (CI=1): rc=${rc} out=${out}" >&2
        exit 1
    fi
    rc=0
    out=$(env -u CI PATH="${nonode}" POLKIT_RULE_NO_NODE_SELFTEST=1 "${bash_bin}" "${BASH_SOURCE[0]}" 2>&1) || rc=$?
    if [[ "${rc}" -ne 0 || "${out}" != *"SKIPPED"* ]]; then
        echo "FAIL no-node self-test (CI unset): rc=${rc} out=${out}" >&2
        exit 1
    fi
    echo "no-node self-test (CI=1 fails, CI unset skips): pass"
    rm -rf "${nonode}"
    trap - EXIT
fi

if ! command -v node >/dev/null 2>&1; then
    if [[ -n "${CI:-}" ]]; then
        echo "node not found: udisks mounted-btrfs polkit rule check FAILED (CI requires node)" >&2
        exit 1
    fi
    echo "node not found: udisks mounted-btrfs polkit rule check SKIPPED (unverified)" >&2
    exit 0
fi

tmp=$(mktemp -d)
trap 'rm -rf "${tmp}"' EXIT
if [[ ! -f "${rule}" ]]; then
    echo "FAIL rule file missing: ${rule}" >&2
    exit 1
fi
install -d "${tmp}/rules.d"
rule_name=$(basename "${rule}")
install -m 0644 -- "${rule}" "${tmp}/rules.d/${rule_name}"

# Syntax check (rules are plain JS; node only recognises .js, so feed stdin).
node --check - < "${tmp}/rules.d/${rule_name}"

node - "${tmp}/rules.d" <<'EOF'
const fs = require('fs');
const path = require('path');
const dir = process.argv[2];
const MOUNTED = '11111111-2222-3333-4444-555555555555';
const OTHER   = '99999999-8888-7777-6666-555555555555';
const HEXED   = 'abcdefab-cdef-abcd-efab-cdefabcdefab';   // also mounted; has letters, so case matters
const rules = [];
let spawnCalls = [];
let spawnMode = 'normal';   // normal | throw-other | sandbox
const polkit = {
    Result: { YES: 'yes', NO: 'no', AUTH_ADMIN: 'auth_admin', AUTH_ADMIN_KEEP: 'auth_admin_keep', NOT_HANDLED: undefined },
    addRule: (fn) => rules.push(fn),
    spawn: (args) => {
        spawnCalls.push(args);
        if (spawnMode === 'throw-other') throw new Error('spawn failed');
        if (spawnMode === 'sandbox') throw new Error('Operation not permitted');
        // polkit.spawn throws on a non-zero exit; `test -d` exits 1 when absent.
        if (args.length === 3 && args[0] === '/usr/bin/test' && args[1] === '-d' &&
            args[2] === '/sys/fs/btrfs/' + MOUNTED) return '';
        if (args.length === 3 && args[0] === '/usr/bin/test' && args[1] === '-d' &&
            args[2] === '/sys/fs/btrfs/' + HEXED) return '';
        throw new Error('Command exited with non-zero status 1');
    },
    log: () => {},
};
for (const f of fs.readdirSync(dir).sort()) {   // C-locale lexical order
    new Function('polkit', fs.readFileSync(path.join(dir, f), 'utf8'))(polkit);
}
const decide = (id, details, mode) => {
    spawnCalls = [];
    spawnMode = mode || 'normal';
    const action = { id, lookup: (k) => details[k] };
    const subject = { local: true, active: true, user: 'u', isInGroup: () => true };
    for (const r of rules) {
        const v = r(action, subject);
        if (v !== undefined) return v;
    }
    return undefined;
};
const MS = 'org.freedesktop.udisks2.filesystem-mount-system';
const MO = 'org.freedesktop.udisks2.filesystem-mount-other-seat';
const FS = 'org.freedesktop.udisks2.filesystem-fstab';
const MU = 'org.freedesktop.udisks2.filesystem-mount';
const bt = (uuid) => ({ 'id.type': 'btrfs', 'id.uuid': uuid });
// [name, action, details, spawn mode, want result, want spawn calls]
const cases = [
    ['mount-system, btrfs, mounted fsid -> NO',       MS, bt(MOUNTED), 'normal', 'no', 1],
    ['mount-other-seat, btrfs, mounted fsid -> NO',   MO, bt(MOUNTED), 'normal', 'no', 1],
    ['fstab, btrfs, mounted fsid -> NO',              FS, bt(MOUNTED), 'normal', 'no', 1],
    ['mount-system, btrfs, UPPERCASE mounted fsid -> NO', MS, bt(MOUNTED.toUpperCase()), 'normal', 'no', 1],
    ['mount-system, btrfs, unmounted fsid -> stock',  MS, bt(OTHER),   'normal', undefined, 1],
    ['fstab, btrfs, unmounted fsid -> stock',         FS, bt(OTHER),   'normal', undefined, 1],
    ['filesystem-mount (USB), mounted fsid -> stock', MU, bt(MOUNTED), 'normal', undefined, 0],
    ['filesystem-mount (USB), unmounted -> stock',    MU, bt(OTHER),   'normal', undefined, 0],
    ['mount-system, ext4 -> stock',                   MS, { 'id.type': 'ext4', 'id.uuid': MOUNTED }, 'normal', undefined, 0],
    ['mount-system, vfat -> stock',                   MS, { 'id.type': 'vfat', 'id.uuid': 'ABCD-1234' }, 'normal', undefined, 0],
    ['mount-system, no id.type -> stock',             MS, { 'id.uuid': MOUNTED }, 'normal', undefined, 0],
    ['mount-system, no id.uuid -> stock',             MS, { 'id.type': 'btrfs' }, 'normal', undefined, 0],
    ['mount-system, empty uuid -> stock, no spawn',   MS, bt(''), 'normal', undefined, 0],
    ['mount-system, path traversal uuid -> no spawn', MS, bt('../../etc'), 'normal', undefined, 0],
    ['mount-system, shell metachar uuid -> no spawn', MS, bt(';reboot;'), 'normal', undefined, 0],
    ['mount-system, trailing newline uuid -> no spawn', MS, bt(MOUNTED + '\n'), 'normal', undefined, 0],
    ['mount-system, short uuid -> no spawn',          MS, bt('1111-2222'), 'normal', undefined, 0],
    ['mount-system, UPPERCASE hex mounted fsid -> NO', MS, bt(HEXED.toUpperCase()), 'normal', 'no', 1],
    ['mount-system, path prefix before uuid -> no spawn', MS, bt('../../' + MOUNTED), 'normal', undefined, 0],
    ['mount-system, extra leading hex -> no spawn',   MS, bt('f' + MOUNTED), 'normal', undefined, 0],
    ['mount-system, extra trailing hex -> no spawn',  MS, bt(MOUNTED + 'f'), 'normal', undefined, 0],
    ['mount-system, non-hex 36 chars -> no spawn',    MS, bt('zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz'), 'normal', undefined, 0],
    ['mount-system, spawn throws -> stock (fail safe)', MS, bt(MOUNTED), 'throw-other', undefined, 1],
    ['mount-system, sandbox denies spawn -> stock',   MS, bt(MOUNTED), 'sandbox', undefined, 1],
    ['unrelated udisks action, btrfs mounted -> stock', 'org.freedesktop.udisks2.filesystem-unmount-others', bt(MOUNTED), 'normal', undefined, 0],
    ['unrelated non-udisks action -> stock',          'org.libvirt.unix.manage', bt(MOUNTED), 'normal', undefined, 0],
];
let failed = 0;
for (const [name, id, details, mode, want, wantSpawns] of cases) {
    const got = decide(id, details, mode);
    const ok = got === want && spawnCalls.length === wantSpawns;
    if (!ok) failed = 1;
    console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${name}: ${got} (spawns=${spawnCalls.length})`);
}
// The only command ever spawned is test -d on a validated path.
decide(MS, bt(MOUNTED));
const sc = JSON.stringify(spawnCalls);
const wantSc = JSON.stringify([['/usr/bin/test', '-d', '/sys/fs/btrfs/' + MOUNTED]]);
if (sc !== wantSc) { failed = 1; console.log('  FAIL spawn argv: ' + sc); }
else console.log('  ok   spawn argv is exactly test -d /sys/fs/btrfs/<uuid>');
process.exit(failed);
EOF
echo "udisks mounted-btrfs polkit rule logic (emulated engine): pass"
