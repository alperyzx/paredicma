"""
Shell commands after the hardening:

* test_commands_equivalent_to_before  - for ordinary values every command is the same as before the hardening
  (tests/golden_commands.json was recorded from the old code). Commands are now argument lists (no local shell);
  they are compared word by word. Intended differences, already applied to the fixture: local pipelines such as
  'ps -ef | grep ...' are now 'ps -ef' filtered in Python, and every 'redis-cli ... | grep X' is a redis-cli argument
  list whose output is filtered in Python (redisCliQuery); the comparison ignores the removed 'grep' stage.
  The 'sed' rewrite of a node config in restart-slaves-with-a-version was removed (see below).
* test_hostile_values_never_execute   - the same functions get values such as '7001;touch /tmp/PWN_golden'. The
  commands they would run are executed for real (ssh replaced by a stub that runs its last argument in a local
  shell, which is what the remote shell does) and no marker file may appear.
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MARK = '/tmp/PWN_golden'


def collect(mode):
    handle, out = tempfile.mkstemp(suffix='.json')
    os.close(handle)
    done = subprocess.run([sys.executable, os.path.join(HERE, 'golden_commands.py'), mode, out],
                          capture_output=True, text=True, timeout=300)
    if done.returncode != 0 or not os.path.getsize(out):
        raise AssertionError(done.stdout + done.stderr)
    with open(out) as f:
        data = json.load(f)
    os.remove(out)
    return data


def tokens(text):
    lex = shlex.shlex(text.replace('\\$', '$'), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    return list(lex)


def normalize(cmd):
    if isinstance(cmd, list):
        words = [str(x) for x in cmd]
    elif cmd.startswith('#ERROR'):
        return [cmd]
    else:
        try:
            words = tokens(cmd)
        except ValueError:
            return ['RAW', cmd]
    if words[:1] == ['cd'] and words[2:3] == [';']:
        words = words[3:]                              # 'cd <dir>;prog' became cwd=<dir>
    if '|' in words and words[words.index('|') + 1:][:1] == ['grep']:
        words = words[:words.index('|')]               # 'redis-cli ... | grep X' is now filtered in Python (redisCliQuery)
    if words[:1] == ['env']:
        words = words[1:]                              # a local start runs 'env <redis-server> <conf>'
    if words[-2:] == ['>', '/dev/null']:
        words = words[:-2]                             # the redirect became stdout=DEVNULL
    if words and words[0] == 'ssh':
        words = [w for w in words if w != '-C']      # -C only turns compression on
        if ' ' in words[-1]:                          # the remote command: compare its words too
            words = words[:-1] + ['REMOTE:'] + normalize(words[-1])
    return words


def run_commands(commands):
    """Execute commands in an empty directory; return those that created the marker file."""
    work, stubs = tempfile.mkdtemp(), tempfile.mkdtemp()

    def stub(name, body):
        path = os.path.join(stubs, name)
        with open(path, 'w') as f:
            f.write('#!/bin/sh\n' + body + '\n')
        os.chmod(path, 0o755)
    stub('ssh', 'for last; do :; done\nexec sh -c "$last"')
    for name in ('rsync', 'scp', 'ping', 'wget', 'timeout'):
        stub(name, 'exit 0')
    env = {'PATH': stubs + ':/usr/bin:/bin', 'HOME': work}
    hits = []
    for label, cmd in commands:
        if os.path.exists(MARK):
            os.remove(MARK)
        try:
            if isinstance(cmd, list):
                subprocess.run(cmd, cwd=work, env=env, capture_output=True, timeout=10)
            elif not cmd.startswith('#ERROR'):
                subprocess.run(['sh', '-c', cmd], cwd=work, env=env, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        if os.path.exists(MARK):
            os.remove(MARK)
            hits.append((label, cmd))
    return hits


class GoldenCommands(unittest.TestCase):
    def test_commands_equivalent_to_before(self):
        with open(os.path.join(HERE, 'golden_commands.json')) as f:
            expected = json.load(f)
        actual = collect('dump')
        self.assertEqual(sorted(expected), sorted(actual))
        for name in sorted(expected):
            with self.subTest(scenario=name):
                self.assertEqual([normalize(c) for c in expected[name]], [normalize(c) for c in actual[name]])

    def test_hostile_values_never_execute(self):
        hostile = collect('dump-hostile')
        commands = [(name, c) for name, cmds in hostile.items() for c in cmds]
        self.assertGreater(len(commands), 20)         # the payload really reached command construction
        self.assertEqual(run_commands(commands), [])

    def test_the_runner_detects_injection(self):
        self.assertTrue(run_commands([('control', 'echo x;touch ' + MARK)]))
        self.assertTrue(run_commands([('control ssh', 'ssh -q user@host -C "echo x;touch %s"' % MARK)]))


if __name__ == '__main__':
    unittest.main()
