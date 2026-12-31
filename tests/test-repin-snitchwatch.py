#!/usr/bin/env python3
"""ci/repin-snitchwatch.py: pin arithmetic is computed, never hand-typed.

Everything runs against throwaway git repos in a tempdir: a fake snitchwatch
source repo and a fake tower tree. The real repos are never touched.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

# Hooks and `git rebase -x` export GIT_DIR and friends, which override -C and would
# send the fixture commits below to the real repository.
for _name in [k for k in os.environ if k.startswith('GIT_')]:
    del os.environ[_name]

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'ci/repin-snitchwatch.py'
MANIFEST = 'packaging/flatpak/org.snitchwatch.Snitchwatch.system.yml'
OTHER = 'packaging/system/snitchwatch.conf'
FAKE_DAEMON = 'd' * 40
PINS = 'build_files/firewall/snitchwatch-system-pins.json'
VERIFY = 'build_files/firewall/snitchwatch-system-verify.py'
POLICY = '.github/base-refresh-policy.json'
DAEMON_PINS = 'build_files/firewall/snitchwatch-system-daemon-pins.json'
DAEMON_VERIFY = 'build_files/firewall/snitchwatch-system-daemon-verify.py'
DAEMON_PATCH = 'build_files/firewall/snitchwatch-system-daemon-shutdown.patch'
FIX = 'tests/test-snitchwatch-image-build-fixtures/'
OLD = '0' * 40
MAIN_REF = 'refs/remotes/origin/main'
PATCH_TEXT = 'daemon patch v1\n'
DAEMON_HASH = hashlib.sha256(PATCH_TEXT.encode()).hexdigest()


def manifest(args):
    body = ''.join('  - %s\n' % a for a in args)
    return 'app-id: org.snitchwatch.Snitchwatch\nfinish-args:\n' + body + 'modules:\n  - name: x\n'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(repo, *args, env=None, check=True):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=check, env=env)


def init(repo):
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.name', 't'); git(repo, 'config', 'user.email', 't@example.invalid')
    git(repo, 'config', 'commit.gpgsign', 'false')


def commit(repo, msg, date='2026-10-25T23:20:26-0400', add=True):
    env = {'GIT_AUTHOR_DATE': date, 'GIT_COMMITTER_DATE': date, 'PATH': '/usr/bin:/bin', 'HOME': str(repo)}
    if add:
        git(repo, 'add', '-A', env=env)
    git(repo, 'commit', '-q', '-m', msg, env=env)
    return git(repo, 'rev-parse', 'HEAD').stdout.strip()


def put(repo, rel, text):
    p = repo / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)


def pins_text(commit_, tree, sub, files, args):
    d = {'bridgeVersion': '0.1.1', 'flatpakFinishArgs': args, 'sourceCommit': commit_,
         'sourceFiles': files, 'sourceTree': tree, 'submoduleCommit': sub}
    return json.dumps(d, indent=2, sort_keys=True) + '\n'


def policy_text(commit_, tree, created, native):
    d = {'schemaVersion': 1, 'sourceCommit': commit_, 'sourceTree': tree, 'sourceCreated': created,
         'nativeSource': native, 'daemonSource': {'commit': '2' * 40, 'tree': '4' * 40},
         'daemonPatchSha256': DAEMON_HASH}
    return json.dumps(d, indent=2) + '\n'


def daemon_pins_text(commit_='2' * 40, tree='4' * 40, **patch):
    d = {'patchSha256': DAEMON_HASH, **patch, 'sourceCommit': commit_, 'sourceTree': tree}
    return json.dumps(d, indent=2, sort_keys=True) + '\n'


def put_daemon(repo, text, patch_text=PATCH_TEXT):
    """Patch, daemon pins and the verifier constant that hashes them (a fully landed daemon change)."""
    put(repo, DAEMON_PATCH, patch_text)
    put(repo, DAEMON_PINS, text)
    put(repo, DAEMON_VERIFY, "import sys\nEXPECTED_PINS_SHA256 = '%s'\n" % sha(text.encode()))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / 'snitchwatch'; self.tower = Path(tmp.name) / 'tower'
        init(self.src)
        self.args = ['--socket=wayland', '--share=ipc', '--device=dri', '--filesystem=xdg-data/icons:ro']
        put(self.src, MANIFEST, manifest(self.args)); put(self.src, OTHER, 'conf v1\n')
        git(self.src, 'add', '-A')
        git(self.src, 'update-index', '--add', '--cacheinfo', '160000,%s,vendor/opensnitch' % FAKE_DAEMON)
        self.sc = commit(self.src, 'v1', add=False)
        self.tree = git(self.src, 'rev-parse', self.sc + '^{tree}').stdout.strip()
        init(self.tower)
        stale = manifest(self.args[:-1])  # fixture/pins lag behind the new manifest
        put(self.tower, FIX + 'org.snitchwatch.Snitchwatch.system.yml', stale)
        put(self.tower, FIX + 'snitchwatch.conf', 'old conf\n')
        put(self.tower, FIX + 'unrelated.txt', 'leave me\n')
        files = {MANIFEST: sha(stale.encode()), OTHER: sha(b'old conf\n')}
        put(self.tower, PINS, pins_text(OLD, '1' * 40, '2' * 40, files, self.args[:-1]))
        put(self.tower, VERIFY, "import sys\nEXPECTED_PINS_SHA256 = '%s'\nBINARY = 'x'\n" % ('9' * 64))
        put(self.tower, POLICY, policy_text(OLD, '3' * 40, '2026-01-01T00:00:00Z',
                                            {'commit': OLD, 'tree': '1' * 40, 'submoduleCommit': '2' * 40}))
        put_daemon(self.tower, daemon_pins_text())
        self.base = commit(self.tower, 'base')

    def run_tool(self, *argv, ok=True):
        r = subprocess.run([sys.executable, str(TOOL), '--tower', str(self.tower), *argv], capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def merged(self, msg, **kw):
        """Commit in the tower and advance refs/remotes/origin/main to it, as a merge to main would."""
        sha_ = commit(self.tower, msg, **kw)
        git(self.tower, 'update-ref', MAIN_REF, sha_)
        return sha_

    def pins(self):
        return json.loads((self.tower / PINS).read_text())

    def snapshot(self):
        return {str(p.relative_to(self.tower)): p.read_bytes() for p in self.tower.rglob('*') if p.is_file() and '.git' not in p.parts}

    def src_commit(self, files, message='next'):
        for rel, text in files.items():
            put(self.src, rel, text)
        git(self.src, 'add', '-A')
        git(self.src, 'update-index', '--add', '--cacheinfo', '160000,%s,vendor/opensnitch' % FAKE_DAEMON)
        return commit(self.src, message, add=False)

    def pin_extra(self, *paths):
        pins = self.pins(); pins['sourceFiles'].update({p: '0' * 64 for p in paths})
        put(self.tower, PINS, pins_text(pins['sourceCommit'], pins['sourceTree'], pins['submoduleCommit'], pins['sourceFiles'], pins['flatpakFinishArgs']))

    def repin(self, *extra):
        return self.run_tool('pins', '--source', str(self.src), '--commit', self.sc, *extra)


class PinsTests(Base):
    def test_dry_run_changes_nothing_and_reports(self):
        before = self.snapshot()
        r = self.repin()
        self.assertEqual(before, self.snapshot())
        self.assertIn(self.sc, r.stdout)

    def test_write_updates_everything(self):
        self.repin('--write')
        p = self.pins()
        self.assertEqual((p['sourceCommit'], p['sourceTree'], p['submoduleCommit']), (self.sc, self.tree, FAKE_DAEMON))
        self.assertEqual(p['sourceFiles'][OTHER], sha(b'conf v1\n'))
        self.assertEqual(p['sourceFiles'][MANIFEST], sha(manifest(self.args).encode()))
        verify = (self.tower / VERIFY).read_text()
        self.assertIn("EXPECTED_PINS_SHA256 = '%s'" % sha((self.tower / PINS).read_bytes()), verify)
        self.assertIn("BINARY = 'x'", verify)
        self.assertEqual((self.tower / FIX / 'snitchwatch.conf').read_text(), 'conf v1\n')
        self.assertEqual((self.tower / FIX / 'org.snitchwatch.Snitchwatch.system.yml').read_text(), manifest(self.args))
        self.assertEqual((self.tower / FIX / 'unrelated.txt').read_text(), 'leave me\n')
        pol = json.loads((self.tower / POLICY).read_text())
        self.assertEqual(pol['nativeSource'], {'commit': self.sc, 'tree': self.tree, 'submoduleCommit': FAKE_DAEMON})
        self.assertEqual(pol['sourceCommit'], OLD)  # tower-side fields belong to the `policy` step

    def test_finish_args_drift_is_corrected_in_order(self):
        self.assertNotEqual(self.pins()['flatpakFinishArgs'], self.args)
        self.repin('--write')
        self.assertEqual(self.pins()['flatpakFinishArgs'], self.args)

    def test_minimal_textual_diff(self):
        self.repin('--write')
        # only the touched lines differ: byte-identical to the canonical layout
        text = (self.tower / PINS).read_text()
        self.assertEqual(text, pins_text(self.sc, self.tree, FAKE_DAEMON, self.pins()['sourceFiles'], self.args))

    def test_idempotent(self):
        self.repin('--write')
        first = self.snapshot()
        self.repin('--write')
        self.assertEqual(first, self.snapshot())
        self.assertEqual(git(self.tower, 'status', '--porcelain').stdout.count('\n'), 5)

    def test_unknown_commit_fails(self):
        r = self.run_tool('pins', '--source', str(self.src), '--commit', 'f' * 40, '--write', ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(git(self.tower, 'status', '--porcelain').stdout, '')


class HardeningTests(Base):
    def assertRefused(self, r, text, before):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)
        self.assertEqual(before, self.snapshot())

    def test_unsupported_finish_args_shapes_are_refused(self):
        shapes = {'quoted': '  - "--share=ipc"\n', 'comment': '  - --share=ipc # why\n', 'spaces': '  - --env=A=b c\n'}
        for name, line in shapes.items():
            with self.subTest(name):
                sha_ = self.src_commit({MANIFEST: manifest(self.args).replace('modules:', line + 'modules:')}, name)
                before = self.snapshot()
                r = self.run_tool('pins', '--source', str(self.src), '--commit', sha_, '--write', ok=False)
                self.assertRefused(r, 'finish-args', before)

    def test_submodule_change_warns_and_leaves_daemon_source(self):
        r = self.repin('--write')
        self.assertIn('WARNING', r.stdout)
        self.assertIn('snitchwatch-system-daemon-pins.json', r.stdout)
        pol = json.loads((self.tower / POLICY).read_text())
        self.assertEqual(pol['daemonSource'], {'commit': '2' * 40, 'tree': '4' * 40})

    def test_no_warning_when_submodule_unchanged(self):
        self.repin('--write')
        self.assertNotIn('WARNING', self.repin('--write').stdout)

    def test_duplicate_basenames_are_refused(self):
        dup = 'packaging/other/snitchwatch.conf'
        sha_ = self.src_commit({dup: 'dup\n'})
        self.pin_extra(dup)
        before = self.snapshot()
        r = self.run_tool('pins', '--source', str(self.src), '--commit', sha_, '--write', ok=False)
        self.assertRefused(r, 'duplicate', before)

    def test_pinned_file_without_fixture_is_reported_skipped(self):
        extra = 'packaging/x/nofixture.txt'
        sha_ = self.src_commit({extra: 'n\n'})
        self.pin_extra(extra)
        r = self.run_tool('pins', '--source', str(self.src), '--commit', sha_)
        self.assertIn('no fixture', r.stdout)
        self.assertIn('nofixture.txt', r.stdout)

    def test_unmatched_replacement_is_refused(self):
        text = (self.tower / PINS).read_text().replace('"sourceTree"', '"sourceTreeX"')
        put(self.tower, PINS, text)
        before = self.snapshot()
        r = self.run_tool('pins', '--source', str(self.src), '--commit', self.sc, '--write', ok=False)
        self.assertRefused(r, 'expected exactly one', before)

    def test_malformed_working_tree_pins_are_refused_without_a_traceback(self):
        shapes = (('truncated', b'{bad'), ('not an object', b'[]\n'), ('not utf-8', b'{"a": "\xff"}'),
                  ('utf-16 object', '{}'.encode('utf-16')))
        for name, data in shapes:
            with self.subTest(name):
                (self.tower / PINS).write_bytes(data)
                before = self.snapshot()
                r = self.run_tool('pins', '--source', str(self.src), '--commit', self.sc, '--write', ok=False)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn('is not a JSON object', r.stderr)
                self.assertNotIn('Traceback', r.stderr)
                self.assertEqual(before, self.snapshot())

    def test_option_like_commit_is_refused(self):
        before = self.snapshot()
        r = self.run_tool('pins', '--source', str(self.src), '--commit=--output=/tmp/x', '--write', ok=False)
        self.assertRefused(r, 'must not start with', before)
        r = self.run_tool('policy', '--commit=--output=/tmp/x', '--write', ok=False)
        self.assertRefused(r, 'must not start with', before)


class PolicyTests(Base):
    def land_pins(self):
        self.repin('--write')
        return self.merged('repin', date='2026-10-25T23:20:26-0400')

    def test_source_created_is_utc_not_local_wall_time(self):
        sha_ = self.land_pins()
        self.run_tool('policy', '--commit', sha_, '--write')
        pol = json.loads((self.tower / POLICY).read_text())
        # committed 23:20:26 at -0400 == 03:20:26Z the next day
        self.assertEqual(pol['sourceCreated'], '2026-10-26T03:20:26Z')
        self.assertEqual(pol['sourceCommit'], sha_)
        self.assertEqual(pol['sourceTree'], git(self.tower, 'rev-parse', sha_ + '^{tree}').stdout.strip())

    def test_refuses_when_pins_differ_from_native_source(self):
        # tower commit whose pins JSON was not repinned to the policy nativeSource
        pol = json.loads((self.tower / POLICY).read_text()); pol['nativeSource']['commit'] = 'e' * 40
        put(self.tower, POLICY, json.dumps(pol, indent=2) + '\n')
        sha_ = self.merged('policy moved, pins did not')
        before = self.snapshot()
        r = self.run_tool('policy', '--commit', sha_, '--write', ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn('nativeSource', r.stderr)
        self.assertEqual(before, self.snapshot())

    def refuse_after(self, edit):
        self.land_pins()
        edit()
        sha_ = self.merged('edit')
        before = self.snapshot()
        r = self.run_tool('policy', '--commit', sha_, '--write', ok=False)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(before, self.snapshot())
        return r

    def test_refuses_half_landed_repin(self):
        def edit():
            v = (self.tower / VERIFY).read_text().replace(sha((self.tower / PINS).read_bytes()), '8' * 64)
            put(self.tower, VERIFY, v)
        self.assertIn('EXPECTED_PINS_SHA256', self.refuse_after(edit).stderr)

    def test_refuses_when_only_tree_differs(self):
        def edit():
            pol = json.loads((self.tower / POLICY).read_text()); pol['nativeSource']['tree'] = 'e' * 40
            put(self.tower, POLICY, json.dumps(pol, indent=2) + '\n')
        self.assertIn('nativeSource', self.refuse_after(edit).stderr)

    def test_refuses_when_only_submodule_differs(self):
        def edit():
            pol = json.loads((self.tower / POLICY).read_text()); pol['nativeSource']['submoduleCommit'] = 'e' * 40
            put(self.tower, POLICY, json.dumps(pol, indent=2) + '\n')
        self.assertIn('nativeSource', self.refuse_after(edit).stderr)

    def test_unchanged_commit_skips_mentions_grep(self):
        sha_ = self.land_pins()
        self.run_tool('policy', '--commit', sha_, '--write')
        commit(self.tower, 'policy')
        r = self.run_tool('policy', '--commit', sha_)
        self.assertIn('unchanged', r.stdout)

    def test_refuses_non_ancestor(self):
        sha_ = self.land_pins()
        git(self.tower, 'checkout', '-q', '-b', 'other', self.base)
        r = self.run_tool('policy', '--commit', sha_, '--write', ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn('ancestor', r.stderr)

    def test_dry_run_changes_nothing_and_lists_old_mentions(self):
        sha_ = self.land_pins()
        put(self.tower, 'docs/note.md', 'pinned at %s\n' % OLD)
        sha_ = self.merged('doc')
        before = self.snapshot()
        r = self.run_tool('policy', '--commit', sha_)
        self.assertEqual(before, self.snapshot())
        self.assertIn('docs/note.md', r.stdout)

    def test_idempotent(self):
        sha_ = self.land_pins()
        self.run_tool('policy', '--commit', sha_, '--write')
        first = self.snapshot()
        self.run_tool('policy', '--commit', sha_, '--write')
        self.assertEqual(first, self.snapshot())


class MainHistoryTests(Base):
    """--commit must be a commit main itself pointed at, not one that only reached it through a merge."""

    def pr_merge(self):
        """Merge a two-commit PR branch into main; return (first PR commit, PR head, merge commit)."""
        git(self.tower, 'checkout', '-q', '-b', 'feature')
        self.repin('--write')
        first = commit(self.tower, 'pr: repin')
        put(self.tower, 'docs/pr.md', 'x\n')
        head = commit(self.tower, 'pr: docs')
        git(self.tower, 'checkout', '-q', 'main')
        env = {'GIT_AUTHOR_DATE': '2026-10-26T00:00:00Z', 'GIT_COMMITTER_DATE': '2026-10-26T00:00:00Z',
               'PATH': '/usr/bin:/bin', 'HOME': str(self.tower)}
        git(self.tower, 'merge', '-q', '--no-ff', '-m', 'merge PR', 'feature', env=env)
        merge = git(self.tower, 'rev-parse', 'HEAD').stdout.strip()
        git(self.tower, 'update-ref', MAIN_REF, merge)
        return first, head, merge

    def assertRefused(self, sha_, *texts):
        before = self.snapshot()
        r = self.run_tool('policy', '--commit', sha_, '--write', ok=False)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for text in texts:
            self.assertIn(text, r.stderr)
        self.assertEqual(before, self.snapshot())

    def test_accepts_a_merge_commit_on_main(self):
        merge = self.pr_merge()[2]
        self.run_tool('policy', '--commit', merge, '--write')
        self.assertEqual(json.loads((self.tower / POLICY).read_text())['sourceCommit'], merge)

    def test_accepts_an_older_first_parent_commit_of_main(self):
        merge = self.pr_merge()[2]
        put(self.tower, 'docs/later.md', 'y\n')
        self.merged('later')
        self.run_tool('policy', '--commit', merge, '--write')
        self.assertEqual(json.loads((self.tower / POLICY).read_text())['sourceCommit'], merge)

    def test_refuses_commits_that_reached_main_through_a_second_parent(self):
        first, head, _ = self.pr_merge()
        for name, sha_ in (('intermediate PR commit', first), ('PR head', head)):
            with self.subTest(name):
                self.assertRefused(sha_, 'first-parent history of refs/remotes/origin/main', 'git fetch origin main')

    def test_refuses_a_branch_only_commit(self):
        self.repin('--write')
        self.merged('repin')
        git(self.tower, 'checkout', '-q', '-b', 'unmerged')
        put(self.tower, 'docs/wip.md', 'z\n')
        sha_ = commit(self.tower, 'not merged')
        self.assertRefused(sha_, 'first-parent history of refs/remotes/origin/main', 'git fetch origin main')

    def test_refuses_when_origin_main_is_missing(self):
        merge = self.pr_merge()[2]
        git(self.tower, 'update-ref', '-d', MAIN_REF)  # the local branch `main` must not stand in
        self.assertRefused(merge, 'refs/remotes/origin/main is missing', 'git fetch origin main')

    def test_refuses_lookalike_refs_when_origin_main_is_missing(self):
        merge = self.pr_merge()[2]
        git(self.tower, 'update-ref', '-d', MAIN_REF)
        for kind in ('refs/heads/', 'refs/tags/'):
            with self.subTest(kind):
                git(self.tower, 'update-ref', kind + MAIN_REF, merge)  # short-name lookup would resolve this
                self.assertRefused(merge, 'refs/remotes/origin/main is missing', 'git fetch origin main')
                git(self.tower, 'update-ref', '-d', kind + MAIN_REF)


class DaemonPolicyTests(Base):
    NEW_PATCH = 'daemon patch v2\n'
    NEW = sha(NEW_PATCH.encode())

    def setUp(self):
        super().setUp()
        self.repin('--write')
        self.merged('repin')

    def land_daemon(self, text, patch_text=NEW_PATCH):
        put_daemon(self.tower, text, patch_text)
        return self.merged('daemon')

    def policy(self):
        return json.loads((self.tower / POLICY).read_text())

    def assertRefused(self, sha_, *texts):
        before = self.snapshot()
        r = self.run_tool('policy', '--commit', sha_, '--write', ok=False)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for text in texts:
            self.assertIn(text, r.stderr)
        self.assertEqual(before, self.snapshot())
        return r

    def test_sets_daemon_patch_hash_from_the_pins_at_commit(self):
        sha_ = self.land_daemon(daemon_pins_text(patchSha256=self.NEW))
        later = 'daemon patch v3\n'
        put_daemon(self.tower, daemon_pins_text(patchSha256=sha(later.encode())), later)  # working tree must not be read
        before = self.policy()
        r = self.run_tool('policy', '--commit', sha_, '--write')
        after = self.policy()
        self.assertEqual(after['daemonPatchSha256'], self.NEW)
        self.assertIn('daemonPatchSha256 %s -> %s' % (DAEMON_HASH, self.NEW), r.stdout)
        moved = {k for k in after if after[k] != before[k]}
        self.assertEqual(moved, {'sourceCommit', 'sourceTree', 'sourceCreated', 'daemonPatchSha256'})

    def test_reports_an_unchanged_daemon_patch_hash(self):
        sha_ = git(self.tower, 'rev-parse', 'HEAD').stdout.strip()
        r = self.run_tool('policy', '--commit', sha_, '--write')
        self.assertIn('daemonPatchSha256 %s -> %s' % (DAEMON_HASH, DAEMON_HASH), r.stdout)
        self.assertEqual(self.policy()['daemonPatchSha256'], DAEMON_HASH)

    def test_dry_run_reports_the_daemon_hash_move_and_changes_nothing(self):
        sha_ = self.land_daemon(daemon_pins_text(patchSha256=self.NEW))
        before = self.snapshot()
        r = self.run_tool('policy', '--commit', sha_)
        self.assertIn('daemonPatchSha256 %s -> %s' % (DAEMON_HASH, self.NEW), r.stdout)
        self.assertEqual(before, self.snapshot())

    def test_refuses_when_daemon_source_commit_differs(self):
        sha_ = self.land_daemon(daemon_pins_text(commit_='e' * 40, patchSha256=self.NEW))
        self.assertRefused(sha_, 'differ from policy daemonSource')

    def test_refuses_when_daemon_source_tree_differs(self):
        sha_ = self.land_daemon(daemon_pins_text(tree='e' * 40, patchSha256=self.NEW))
        self.assertRefused(sha_, 'differ from policy daemonSource')

    def test_refuses_half_landed_daemon_change(self):
        put(self.tower, DAEMON_PATCH, self.NEW_PATCH)
        put(self.tower, DAEMON_PINS, daemon_pins_text(patchSha256=self.NEW))  # verifier constant left behind
        sha_ = self.merged('pins moved, daemon verifier did not')
        self.assertRefused(sha_, 'EXPECTED_PINS_SHA256', 'snitchwatch-system-daemon-verify.py')

    def test_refuses_malformed_daemon_patch_hash(self):
        shapes = {'uppercase': 'B' * 64, 'short': 'b' * 63, 'long': 'b' * 65, 'not hex': 'g' * 64,
                  'trailing newline': 'b' * 64 + '\n', 'number': 7, 'null': None}
        for name, value in shapes.items():
            with self.subTest(name):
                self.assertRefused(self.land_daemon(daemon_pins_text(patchSha256=value)), 'not 64 lowercase hex')

    def test_refuses_a_patch_file_that_does_not_hash_to_the_pinned_value(self):
        sha_ = self.land_daemon(daemon_pins_text(patchSha256=self.NEW), 'daemon patch edited after pinning\n')
        self.assertRefused(sha_, 'snitchwatch-system-daemon-shutdown.patch', 'does not hash to patchSha256')

    def test_refuses_a_commit_without_the_patch_file(self):
        put_daemon(self.tower, daemon_pins_text(patchSha256=self.NEW), self.NEW_PATCH)
        (self.tower / DAEMON_PATCH).unlink()
        self.assertRefused(self.merged('patch removed'), 'snitchwatch-system-daemon-shutdown.patch')

    def test_hashes_the_patch_file_at_the_commit_not_the_working_tree(self):
        sha_ = self.land_daemon(daemon_pins_text(patchSha256=self.NEW))
        put(self.tower, DAEMON_PATCH, 'uncommitted edit\n')
        self.run_tool('policy', '--commit', sha_, '--write')
        self.assertEqual(self.policy()['daemonPatchSha256'], self.NEW)

    def test_refuses_malformed_pins_json_without_a_traceback(self):
        for rel in (DAEMON_PINS, PINS):
            good = (self.tower / rel).read_bytes()
            shapes = {'truncated': b'{bad', 'not an object': b'[]\n', 'not utf-8': b'{"a": "\xff"}', 'empty': b'',
                      'utf-8 BOM': b'\xef\xbb\xbf' + good}
            for name, data in shapes.items():
                with self.subTest(pins=rel, shape=name):
                    (self.tower / rel).write_bytes(data)
                    sha_ = self.merged('malformed pins', add=True)
                    (self.tower / rel).write_bytes(good)
                    r = self.assertRefused(sha_, Path(rel).name, 'is not a JSON object')
                    self.assertNotIn('Traceback', r.stderr)

    def test_refuses_bridge_pins_missing_a_source_key(self):
        pins = self.pins(); del pins['sourceTree']
        put(self.tower, PINS, json.dumps(pins) + '\n')
        r = self.assertRefused(self.merged('bridge key dropped'), 'differ from policy nativeSource')
        self.assertNotIn('Traceback', r.stderr)

    def test_refuses_missing_daemon_patch_hash(self):
        text = json.dumps({'sourceCommit': '2' * 40, 'sourceTree': '4' * 40}, indent=2) + '\n'
        self.assertRefused(self.land_daemon(text), 'not 64 lowercase hex')


class RefusalTests(Base):
    """Refusals that exit 2 with a reason, never a traceback or a partial write."""

    def assertRefused(self, r, text, before):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)
        self.assertEqual(before, self.snapshot())

    def refuse_pins(self, text, sha_=None):
        before = self.snapshot()
        r = self.run_tool('pins', '--source', str(self.src), '--commit', sha_ or self.sc, '--write', ok=False)
        self.assertRefused(r, text, before)

    def test_submodule_path_that_is_a_file_is_refused(self):
        blob = git(self.src, 'rev-parse', self.sc + ':' + OTHER).stdout.strip()
        git(self.src, 'update-index', '--add', '--cacheinfo', '100644,%s,vendor/opensnitch' % blob)
        self.refuse_pins('is not a gitlink', commit(self.src, 'file, not gitlink', add=False))

    def test_manifest_must_be_a_pinned_source_file(self):
        pins = self.pins(); del pins['sourceFiles'][MANIFEST]
        put(self.tower, PINS, pins_text(pins['sourceCommit'], pins['sourceTree'], pins['submoduleCommit'], pins['sourceFiles'], pins['flatpakFinishArgs']))
        self.refuse_pins('is not in sourceFiles')

    def test_manifest_without_a_finish_args_block_is_refused(self):
        self.refuse_pins('no finish-args block', self.src_commit({MANIFEST: 'app-id: x\nmodules:\n  - name: x\n'}))

    def test_policy_without_a_native_source_block_is_refused(self):
        text = (self.tower / POLICY).read_text().replace('"nativeSource"', '"nativeSourceX"')
        put(self.tower, POLICY, text)
        self.refuse_pins('no nativeSource block')

    def test_duplicated_key_is_refused_rather_than_rewritten_twice(self):
        line = '  "sourceTree": "%s",\n' % ('1' * 40)
        text = (self.tower / PINS).read_text()
        self.assertIn(line, text)
        put(self.tower, PINS, text.replace(line, line * 2))
        self.refuse_pins('expected exactly one sourceTree, found 2')

    def test_unknown_commit_is_refused_by_name(self):
        self.refuse_pins('git rev-parse', 'f' * 40)

    def test_verifier_without_the_pins_hash_constant_is_refused(self):
        for rel in (VERIFY, DAEMON_VERIFY):
            with self.subTest(rel):
                self.repin('--write')
                good = (self.tower / rel).read_text()
                put(self.tower, rel, good.replace('EXPECTED_PINS_SHA256', 'OTHER_SHA256'))
                sha_ = self.merged('constant removed')
                put(self.tower, rel, good)
                before = self.snapshot()
                r = self.run_tool('policy', '--commit', sha_, '--write', ok=False)
                self.assertRefused(r, 'EXPECTED_PINS_SHA256 in ' + Path(rel).name, before)
                self.merged('constant restored')


class ScannerSourceTests(Base):
    PRIV = 'crates/scanner-privileged/'
    BROKER = 'crates/scanner-broker/'

    def setUp(self):
        super().setUp()
        self.files = {self.PRIV + 'Cargo.toml': 'p\n', self.PRIV + 'src/main.rs': 'main\n', self.PRIV + 'src/checks/mod.rs': 'mod\n',
                      self.BROKER + 'Cargo.toml': 'b\n', self.BROKER + 'src/lib.rs': 'lib\n',
                      'crates/scanner-core/src/lib.rs': 'not built\n'}
        self.sc = self.src_commit(self.files)

    def scanner_pins(self):
        return {k: v for k, v in self.pins()['sourceFiles'].items() if k.startswith('crates/scanner-')}

    def test_pins_derives_every_built_scanner_file_and_only_those(self):
        self.pin_extra(self.PRIV + 'src/main.rs')  # stale pre-existing entry
        self.repin('--write')
        want = {k: sha(v.encode()) for k, v in self.files.items() if not k.startswith('crates/scanner-core/')}
        self.assertEqual(self.scanner_pins(), want)

    def test_dry_run_is_clean_after_write(self):
        self.repin('--write')
        r = self.repin()
        self.assertNotIn('would change', r.stdout)
        self.assertEqual(git(self.tower, 'status', '--porcelain').stdout.count('\n'), 5)

    def test_canonical_layout_and_verifier_hash_follow_new_entries(self):
        self.repin('--write')
        pins = self.pins()
        self.assertEqual((self.tower / PINS).read_text(), pins_text(self.sc, self.tree_of(), FAKE_DAEMON, pins['sourceFiles'], self.args))
        self.assertIn("EXPECTED_PINS_SHA256 = '%s'" % sha((self.tower / PINS).read_bytes()), (self.tower / VERIFY).read_text())

    def tree_of(self):
        return git(self.src, 'rev-parse', self.sc + '^{tree}').stdout.strip()

    def test_file_removed_upstream_is_dropped_from_pins(self):
        self.repin('--write')
        git(self.src, 'rm', '-q', self.BROKER + 'src/lib.rs')
        newer = commit(self.src, 'drop', add=False)
        self.run_tool('pins', '--source', str(self.src), '--commit', newer, '--write')
        self.assertNotIn(self.BROKER + 'src/lib.rs', self.scanner_pins())
        self.assertIn(self.PRIV + 'src/main.rs', self.scanner_pins())


if __name__ == '__main__':
    unittest.main()
