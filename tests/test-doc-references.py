#!/usr/bin/env python3
"""Current docs must not point at repo files that do not exist. Offline, stdlib only.

Scanned: every tracked *.md except docs/research/ and CHANGELOG.md (both are
records of a past state). "Exists" means tracked by git (a file, or a directory
holding one), so an untracked local file cannot make this pass here and fail in CI.

Checked:
  * relative Markdown links and images, and HTML src/href/srcset;
  * in inline code and fenced blocks, paths that start with a tracked top-level
    directory (tests/, docs/, system_files/, ...); a glob must match something;
  * bare test-*.sh / test-*.py and *.yml / *.yaml names (workflows are mostly
    named that way), which must be some tracked file's name.

Not checked: #anchors, URLs, other bare file names (the docs name units and
runtime files that live in the base image, and abbreviate script names),
directory-relative shorthand such as build.d/..., brace or <placeholder> paths,
and paths under a top-level directory that no longer exists at all.
"""
import fnmatch
import posixpath
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]

# (doc, reference) pairs that are meant to point at nothing. An entry that no
# longer matches a missing reference fails the test, so this cannot rot.
RETIRED_R13 = 'r13 pipeline, retired 2026-11-27; the doc says so'
CLOISON = 'named by the Cloison PRP; planned, or moved to the private cloison repo'
ALLOWED = {
    ('.agent_native/agent_roadmap.md', 'tests/fixtures/base-bump/'): 'historical plan; the doc says it was removed',
    ('.agent_native/agent_roadmap.md', 'tests/fixtures/base-bump/.github/base-refresh-policy.json'): 'same historical plan',
    ('.agent_native/agent_roadmap.md', 'test-snitchwatch-ebpf-legacy.py'): 'historical plan for a retired test',
    ('docs/CODEMAPS/ci-cd.md', 'ci/r13-candidate-data.py'): RETIRED_R13,
    ('docs/CODEMAPS/ci-cd.md', 'docs/r13-publication.md'): RETIRED_R13,
    ('docs/CODEMAPS/image-build.md', 'ci/r13-candidate-data.py'): RETIRED_R13,
    ('docs/release-playbook.md', 'ci/r13-candidate-data.py'): RETIRED_R13,
    ('docs/release-playbook.md', 'docs/r13-publication.md'): RETIRED_R13,
    ('docs/downstream-change-tracking.md', 'ci/base-bump.sh'): 'removed bump automation; the doc says so',
    ('docs/RUNBOOK.md', 'docs/superpowers/specs/2026-10-26-vigie-endpoint-events.md'):
        'file in the Snitchwatch repository',
    **{(doc, name): RETIRED_R13 for doc in (
        'docs/CODEMAPS/ci-cd.md', 'docs/CODEMAPS/image-build.md', 'docs/release-playbook.md',
    ) for name in ('r13-candidate.yml', 'release.yml')},
    ('CLAUDE.md', 'release.yml'): RETIRED_R13,
    ('docs/prp/cloison-kvm-compartments.md', 'release.yml'): RETIRED_R13,
    ('docs/prp/cloison-kvm-compartments.md', 'build-cloison.yml'): CLOISON,
    ('.agent_native/agent_roadmap.md', 'base-bump.yml'): 'removed bump automation; the doc says so',
    ('docs/downstream-change-tracking.md', 'base-bump.yml'): 'removed bump automation; the doc says so',
    **{('docs/prp/cloison-kvm-compartments.md', path): CLOISON for path in (
        '.github/workflows/guest-templates.yml',
        'docs/CODEMAPS/cloison.md',
        'scripts/cloison-hw-report.sh',
        'system_files/usr/lib/systemd/system-sleep/bazzite-tower-cloison-vfio-guard',
        'system_files/usr/lib/systemd/user/cloison-session.service',
        'system_files/usr/lib/sysusers.d/cloison.conf',
        'system_files/usr/libexec/bazzite-tower-iommu-report',
        'system_files/usr/share/dbus-1/system.d/io.github.bearyjd.Cloison1.conf',
        'system_files/usr/share/krunner/dbusplugins/cloison.desktop',
        'system_files/usr/share/polkit-1/actions/io.github.bearyjd.cloison.policy',
        'system_files/usr/share/ublue-os/just/61-cloison.just',
        'tests/boot-check-cloison.sh',
        'tests/fixtures/cloison-policy/',
        'tests/smoke-cloison.sh',
        'tests/test-cloison-be200-conf-sync.sh',
        'tests/test-cloison-policy.py',
        'tests/vm/*.sh',
    )},
}

FENCE = re.compile(r'^[ \t]*(```+|~~~+)[^\n]*\n(.*?)^[ \t]*\1[ \t]*$', re.M | re.S)
CODE_SPAN = re.compile(r'(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)', re.S)
LINKS = (re.compile(r'\]\(\s*<?([^)\s>]+)'),
         re.compile(r'\b(?:src|href|srcset)="([^"]+)"'),
         re.compile(r'^[ \t]*\[[^\]^]+\]:[ \t]+<?([^\s>]+)', re.M))


def git_env():
    # Hooks and `git rebase -x` export GIT_DIR and friends, which override -C and
    # would point the calls below at the real repository instead of a temp copy.
    return {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}


def tracked(root):
    out = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], check=True,
                         capture_output=True, text=True, env=git_env()).stdout
    return [name for name in out.split('\0') if name]


def split_doc(text):
    """Return (prose without code, list of code snippets)."""
    code = [match.group(2) for match in FENCE.finditer(text)]
    prose = []
    # Per paragraph, so one stray backtick cannot swallow the rest of the file.
    for block in re.split(r'\n[ \t]*\n', FENCE.sub('\n', text)):
        code += [match.group(2) for match in CODE_SPAN.finditer(block)]
        prose.append(CODE_SPAN.sub(' ', block))
    return '\n\n'.join(prose), code


def scan(root):
    """Return (docs scanned, references checked, {(doc, reference)} missing)."""
    files = tracked(root)
    exists = set(files) | {''}
    for name in files:
        while '/' in name:
            name = posixpath.dirname(name)
            exists.add(name)
    tops = {name.split('/')[0] for name in files if '/' in name}
    basenames = {posixpath.basename(name) for name in files}
    docs = [f for f in files
            if f.endswith('.md') and f != 'CHANGELOG.md' and not f.startswith('docs/research/')]
    checked, missing = [], set()

    def found(path):
        if '*' in path:
            return any(fnmatch.fnmatchcase(name, path) for name in exists)
        return path in exists

    for doc in docs:
        prose, code = split_doc((Path(root) / doc).read_text(encoding='utf-8'))

        for pattern in LINKS:
            for value in pattern.findall(prose):
                for link in (part.split()[0] for part in value.split(',') if part.strip()):
                    if re.match(r'[a-zA-Z][a-zA-Z0-9+.-]*:|#|//', link):
                        continue
                    target = unquote(re.split(r'[#?]', link)[0])
                    base = '' if target.startswith('/') else posixpath.dirname(doc)
                    path = posixpath.normpath(posixpath.join(base, target.lstrip('/')))
                    checked.append((doc, link))
                    if path not in exists:
                        missing.add((doc, link))

        for token in (t for snippet in code for t in re.split(r'[\s=,;|()\[\]"\']+', snippet)):
            token = re.split(r'::|#', token)[0].rstrip('.:?!')
            token = re.sub(r':L?\d+(-L?\d+)?$', '', token).removeprefix('./')
            if re.search(r'[<>${}…\\]|\.\.\.', token):
                continue
            if '/' in token and token.split('/')[0] in tops:
                ok = found(token.rstrip('/'))
            elif re.fullmatch(r'test-[\w.*-]+\.(sh|py)|[\w.-]+\.ya?ml', token):
                ok = any(fnmatch.fnmatchcase(name, token) for name in basenames)
            else:
                continue
            checked.append((doc, token))
            if not ok:
                missing.add((doc, token))
    return docs, checked, missing


def problems(root):
    missing = scan(root)[2]
    return ([f'{doc}: missing reference {ref}' for doc, ref in sorted(missing - set(ALLOWED))]
            + [f'{doc}: stale allowlist entry {ref}' for doc, ref in sorted(set(ALLOWED) - missing)])


class DocReferences(unittest.TestCase):
    def test_current_docs_have_no_missing_references(self):
        found = problems(ROOT)
        self.assertFalse(found, '\n' + '\n'.join(found))

    def test_the_scan_is_not_vacuous(self):
        docs, checked, _ = scan(ROOT)
        for doc in ('README.md', 'CLAUDE.md', 'docs/RUNBOOK.md', 'docs/CODEMAPS/ci-cd.md'):
            self.assertIn(doc, docs)
        self.assertNotIn('CHANGELOG.md', docs)
        self.assertFalse([d for d in docs if d.startswith('docs/research/')])
        self.assertGreater(len(checked), 300)
        self.assertIn(('README.md', 'docs/RUNBOOK.md'), checked)


class PlantedReferences(unittest.TestCase):
    """The same check against a temporary copy with one bad reference planted."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.copy = Path(temp.name)
        for name in tracked(ROOT):
            (self.copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, self.copy / name, follow_symlinks=False)
        self.git('init', '-q')
        self.git('add', '-A', '-f')
        self.assertEqual(problems(self.copy), [])

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.copy), *args], check=True, capture_output=True,
                       env=git_env())

    def plant(self, doc, text):
        with (self.copy / doc).open('a', encoding='utf-8') as handle:
            handle.write(f'\n\n{text}\n')
        return problems(self.copy)

    def test_each_kind_of_bad_reference_fails(self):
        cases = [
            ('[x](no-such-file.md)', 'no-such-file.md'),
            ('<img src="docs/assets/no-such.svg">', 'docs/assets/no-such.svg'),
            ('Run `python3 tests/no-such.py`.', 'tests/no-such.py'),
            ('```sh\nbash scripts/no-such.sh\n```', 'scripts/no-such.sh'),
            ('See `build_files/no-such.d/*.sh`.', 'build_files/no-such.d/*.sh'),
            ('See `test-no-such.sh`.', 'test-no-such.sh'),
            ('See `no-such.yml`.', 'no-such.yml'),
        ]
        original = (self.copy / 'README.md').read_bytes()
        for text, reference in cases:
            with self.subTest(reference=reference):
                (self.copy / 'README.md').write_bytes(original)
                self.assertEqual(self.plant('README.md', text),
                                 [f'README.md: missing reference {reference}'])

    def test_deleting_a_referenced_file_fails(self):
        self.git('rm', '--cached', '-q', 'docs/RUNBOOK.md')
        self.assertIn('README.md: missing reference docs/RUNBOOK.md', problems(self.copy))

    def test_an_allowlist_entry_whose_target_appears_is_stale(self):
        (self.copy / 'ci/base-bump.sh').write_text('')
        self.git('add', '-f', 'ci/base-bump.sh')
        self.assertEqual(problems(self.copy),
                         ['docs/downstream-change-tracking.md: stale allowlist entry ci/base-bump.sh'])


if __name__ == '__main__':
    unittest.main()
