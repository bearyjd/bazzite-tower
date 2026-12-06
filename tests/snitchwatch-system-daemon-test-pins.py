#!/usr/bin/env python3
"""Bind the test-only patch to its reviewed paths and post-apply file hashes."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


TEST_PATH = re.compile(
    r'daemon/(?:(?:[\w.-]+/)*[\w.-]+_test\.go|netfilter/testdata/[\w.-]+\.c)',
    re.ASCII,
)


def combined_pins(runtime, tests, patch):
    files = tests['patchedFiles']
    if set(tests) != {'patchSha256', 'patchedFiles'} or not isinstance(files, dict) or not files:
        raise ValueError('expected nonempty test-only patch pins')
    if hashlib.sha256(patch.read_bytes()).hexdigest() != tests['patchSha256']:
        raise ValueError('daemon test patch differs from independent review')
    if files.keys() & runtime['patchedFiles'].keys():
        raise ValueError('daemon test pins overlap runtime pins')
    for name, digest in files.items():
        if (not TEST_PATH.fullmatch(name) or {'.', '..'}.intersection(name.split('/'))
                or not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest)):
            raise ValueError('invalid daemon test path or file hash: ' + name)

    stats = subprocess.check_output(['git', 'apply', '--numstat', '-z', str(patch.resolve())])
    inventory = [entry.split(b'\t', 2)[-1].decode() for entry in stats.split(b'\0') if entry]
    if len(inventory) != len(files) or set(inventory) != files.keys():
        raise ValueError('daemon test patch paths differ from test-only pins')
    return {**runtime, 'patchedFiles': {**runtime['patchedFiles'], **files}}


if __name__ == '__main__':
    runtime_path, test_pins_path, patch_path = map(Path, sys.argv[1:])
    runtime = json.loads(runtime_path.read_bytes())
    tests = json.loads(test_pins_path.read_bytes())
    print(json.dumps(combined_pins(runtime, tests, patch_path)))
