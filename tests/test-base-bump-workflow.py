#!/usr/bin/env python3
"""base-bump.yml 'Open or reuse the bump PR' step: a fork PR must not count as the bot's PR.

Runs the step's real shell body with stub git/gh on PATH. The gh stub feeds fixture JSON
through real jq with the --jq expression the workflow passes, so the filter is exercised.
"""
from pathlib import Path
import json
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/base-bump.yml'
STEP = '- name: Open or reuse the bump PR'
LATEST = 'sha256:' + 'ab' * 32
BRANCH = 'base-bump/' + ('ab' * 32)[:32]

GH = r'''#!/usr/bin/env bash
echo "gh $*" >> "$GH_LOG"
if [[ "$1 $2" == "pr list" ]]; then
    fix="$GH_FIX_OPEN"; jq_expr=""
    for ((i = 1; i <= $#; i++)); do
        [[ "${!i}" == "--head" ]] && fix="$GH_FIX_HEAD"
        [[ "${!i}" == "--jq" ]] && { j=$((i + 1)); jq_expr="${!j}"; }
    done
    printf '%s' "$fix" | jq -r "$jq_expr"
elif [[ "$1 $2" == "pr create" ]]; then
    echo "https://example.invalid/pull/99"
fi
exit 0
'''
GIT = '#!/usr/bin/env bash\nexit 0\n'


def step_body():
    lines = WORKFLOW.read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == STEP)
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == 'run: |')
    indent = len(lines[run + 1]) - len(lines[run + 1].lstrip())
    body = []
    for l in lines[run + 1:]:
        if l.strip() and len(l) - len(l.lstrip()) < indent:
            break
        body.append(l)
    return textwrap.dedent('\n'.join(body))


def pr(number, state, head, cross, ref=BRANCH):
    return {'number': number, 'state': state, 'headRefName': ref, 'isCrossRepository': cross,
            'headRepositoryOwner': {'login': 'someone' if cross else 'bearyjd'}}


def run_step(head_prs, open_prs):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, text in (('gh', GH), ('git', GIT)):
            p = tmp / 'bin' / name
            p.parent.mkdir(exist_ok=True)
            p.write_text(text)
            p.chmod(p.stat().st_mode | stat.S_IXUSR)
        log = tmp / 'gh.log'
        log.touch()
        env = dict(os.environ, PATH=f"{tmp / 'bin'}:{os.environ['PATH']}", GH_LOG=str(log),
                   GH_FIX_HEAD=json.dumps(head_prs), GH_FIX_OPEN=json.dumps(open_prs),
                   GH_TOKEN='t', LATEST=LATEST, CURRENT='sha256:old', VERSION='44.1',
                   AUTOMERGE='false', REASON='test', BLAST_REPORT='', GITHUB_REPOSITORY='bearyjd/x')
        res = subprocess.run(['bash', '-c', step_body()], env=env, capture_output=True, text=True)
        return res, log.read_text()


class ForkLookup(unittest.TestCase):
    def test_closed_fork_pr_does_not_suppress_real_pr(self):
        res, log = run_step([pr(5, 'CLOSED', 'x', True)], [])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('gh pr create', log)
        self.assertNotIn('already exists', res.stdout)

    def test_open_fork_pr_does_not_suppress_real_pr(self):
        res, log = run_step([pr(5, 'OPEN', 'x', True)], [])
        self.assertIn('gh pr create', log)

    def test_own_pr_is_reused(self):
        res, log = run_step([pr(7, 'MERGED', 'x', False)], [])
        self.assertIn('already exists (7 MERGED)', res.stdout)
        self.assertNotIn('gh pr create', log)

    def test_own_pr_wins_over_fork_pr(self):
        res, log = run_step([pr(5, 'CLOSED', 'x', True), pr(7, 'OPEN', 'x', False)], [])
        self.assertIn('already exists (7 OPEN)', res.stdout)
        self.assertNotIn('gh pr create', log)

    def test_fork_bump_prefixed_pr_is_not_closed_as_superseded(self):
        old = 'base-bump/' + 'cd' * 16
        res, log = run_step([], [pr(5, 'OPEN', 'x', True, old), pr(6, 'OPEN', 'x', False, old)])
        self.assertIn('gh pr close 6 ', log)
        self.assertNotIn('gh pr close 5 ', log)
        self.assertNotIn('--disable-auto 5', log)


if __name__ == '__main__':
    unittest.main()
