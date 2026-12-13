"""Unit tests for pareSecurity. Run from the project folder:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pareSecurity as s

SHELL_PAYLOADS = ['1.2.3.4; id', '1.2.3.4 && id', '1.2.3.4|id', '$(id)', '`id`', '1.2.3.4\nid', "1.2.3.4'", '1.2.3.4"',
                  '../../etc/passwd', '/etc/passwd', 'a b', '', ' ', '1.2.3.4#', "x'];import os;os.system('id');#"]


class Escaping(unittest.TestCase):
    def test_esc(self):
        self.assertEqual(s.esc('<script>alert("x")</script>'), '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;')
        self.assertEqual(s.esc(None), '')
        self.assertEqual(s.esc(17001), '17001')


class Hosts(unittest.TestCase):
    def test_accepts(self):
        for v in ('127.0.0.1', '192.168.1.29', 'redis-1.example.com', 'node1', ' 10.0.0.1 '):
            self.assertEqual(s.valid_host(v), v.strip())

    def test_rejects(self):
        for v in SHELL_PAYLOADS + ['127.1', '1.2.3', '256.1.1.1', '1.2.3.4.5', '-bad.com', 'bad-.com', 'a..b', 'x' * 300, None, 5]:
            if v in ('', ' '):
                with self.assertRaises(s.InputError): s.valid_host(v)
                continue
            with self.assertRaises(s.InputError, msg=repr(v)): s.valid_host(v)

    def test_unicode_digits_are_not_digits(self):
        with self.assertRaises(s.InputError): s.valid_port('١٢٣')           # Arabic-Indic digits
        with self.assertRaises(s.InputError): s.valid_version('١.٢.٣')


class Whitespace(unittest.TestCase):
    def test_surrounding_whitespace_is_stripped_and_the_returned_value_is_clean(self):
        """Callers must use the value a validator RETURNS, never the original."""
        self.assertEqual(s.valid_version('8.4.8\n'), '8.4.8')
        self.assertEqual(s.valid_memory(' 50mb\n'), '50mb')
        self.assertEqual(s.valid_choice('all\n', s.INFO_SECTIONS, 'command'), 'all')
        self.assertEqual(s.valid_host('127.0.0.1\r\n'), '127.0.0.1')


class Ports(unittest.TestCase):
    def test_ports(self):
        self.assertEqual(s.valid_port('6379'), '6379')
        self.assertEqual(s.valid_port(7000), '7000')
        for v in ('0', '65536', '-1', '1e3', '12.5', '', 'abc', '1; id', '99999999'):
            with self.assertRaises(s.InputError, msg=v): s.valid_port(v)


class Nodes(unittest.TestCase):
    def test_node(self):
        self.assertEqual(s.valid_node('127.0.0.1:17001'), '127.0.0.1:17001')
        self.assertEqual(s.split_node('10.0.0.5:7000'), ('10.0.0.5', '7000'))
        for v in ('127.0.0.1', '127.0.0.1:', ':7000', '127.0.0.1:7000;id', '$(id):7000', "127.0.0.1:7000'", '1.2.3.4:5:6'):
            with self.assertRaises(s.InputError, msg=v): s.valid_node(v)

    def test_node_id(self):
        good = 'a' * 40
        self.assertEqual(s.valid_node_id(good), good)
        for v in ('a' * 39, 'a' * 41, 'A' * 40, 'g' * 40, good + '; id', "x' OR '1", ''):
            with self.assertRaises(s.InputError, msg=v): s.valid_node_id(v)


class Versions(unittest.TestCase):
    def test_version_and_tarball(self):
        self.assertEqual(s.valid_version('8.4.8'), '8.4.8')
        self.assertEqual(s.valid_tarball('redis-8.4.8.tar.gz'), 'redis-8.4.8.tar.gz')
        for v in ('8.4', '8.4.8.1', '8.4.x', '8.4.8; id', '../8.4.8', '8.4\n.8'):
            with self.assertRaises(s.InputError, msg=v): s.valid_version(v)
        for v in ('redis-8.4.8.tar.gz; id', '../redis-8.4.8.tar.gz', '/tmp/redis-8.4.8.tar.gz', 'redis-8.4.tar.gz',
                  'redis-8.4.8.tar.gz\nid', 'x/redis-8.4.8.tar.gz', 'redis-8.4.8.tar'):
            with self.assertRaises(s.InputError, msg=v): s.valid_tarball(v)

    def test_download_name(self):
        for v in ('redis-7.2.4.tar.gz', 'redis-8.0-rc1.tar.gz', 'redis-6.2.14.tar.gz'):
            self.assertEqual(s.valid_download_name(v), v)
        for v in ('redis-7.2.4.tar.gz/../x', '../redis-7.2.4.tar.gz', 'redis-7.2.4.tar.gz?x=1', 'http://evil/redis-1.tar.gz',
                  'redis-.tar.gz', 'redis-7.2.4.tgz', 'redis-7 2.tar.gz'):
            with self.assertRaises(s.InputError, msg=v): s.valid_download_name(v)


class NodeListFields(unittest.TestCase):
    def test_cpu_and_memory(self):
        for v in ('1', '1,2,3', '0-3', '1;2', ''):
            self.assertEqual(s.valid_cpu_list(v), v)
        for v in ('1,', 'a', "1']);import os", '1 2', '-1', '1,,2'):
            with self.assertRaises(s.InputError, msg=v): s.valid_cpu_list(v)
        for v in ('2gb', '500mb', '1024', '1.5gb', '50 MB', '100K'):
            self.assertEqual(s.valid_memory(v), v)
        for v in ('gb', '2 gb extra', "50mb'];import os;#", '-5mb', '50\nmb', ''):
            with self.assertRaises(s.InputError, msg=v): s.valid_memory(v)

    def test_node_definition_line_cannot_carry_code(self):
        """The add-node endpoint writes these values into pareNodeList.py (Python source)."""
        payload = "6379']]);import os;os.system('id');#"
        for validator in (s.valid_port, s.valid_cpu_list, s.valid_memory, s.valid_host):
            with self.assertRaises(s.InputError): validator(payload)


class Choices(unittest.TestCase):
    def test_choices(self):
        self.assertEqual(s.valid_choice('Restart', s.NODE_ACTIONS, 'action', lower=True), 'restart')
        self.assertEqual(s.valid_choice('memory', s.INFO_SECTIONS, 'command'), 'memory')
        for v in ('restart; id', 'kill', '', 'server | grep x', 'all\nid'):
            with self.assertRaises(s.InputError, msg=v): s.valid_choice(v, s.INFO_SECTIONS, 'command')

    def test_ints(self):
        self.assertEqual(s.valid_int('50', 1, 100), 50)
        for v in ('0', '101', 'x', None, '5; id'):
            with self.assertRaises(s.InputError): s.valid_int(v, 1, 100)

    def test_config_name(self):
        for v in ('maxmemory-policy', 'slowlog-max-len', 'client-output-buffer-limit', 'save'):
            self.assertEqual(s.valid_config_name(v), v)
        for v in ('maxmemory; id', 'a b', '$(id)', '-x', '', 'x' * 100, 'a\nb'):
            with self.assertRaises(s.InputError, msg=v): s.valid_config_name(v)


class FreeFormCommands(unittest.TestCase):
    def test_arguments_keep_quotes_but_never_reach_a_shell(self):
        self.assertEqual(s.redis_args('SET smoke:a "hello world"'), ['SET', 'smoke:a', 'hello world'])
        self.assertEqual(s.redis_args("GET 'a b'"), ['GET', 'a b'])
        self.assertEqual(s.redis_args('KEYS smoke*'), ['KEYS', 'smoke*'])
        self.assertEqual(s.redis_args('PING'), ['PING'])

    def test_shell_metacharacters_become_plain_arguments(self):
        args = s.redis_args('GET a; rm -rf / && echo $(id) `id` | cat > /tmp/x')
        quoted = s.shell_join(args)
        import shlex
        self.assertEqual(shlex.split(quoted), args)                      # round trip: a shell sees only data
        for danger in (';', '&&', '|', '$(id)', '`id`', '>'):
            self.assertNotIn(' ' + danger + ' ', ' ' + quoted + ' ')    # none of them stands alone as an operator

    def test_rejects(self):
        for v in ('', '   ', 'SET a "unbalanced', 'GET a\x00b', 'x' * 5000, 'GET a\nGET b'):
            with self.assertRaises(s.InputError, msg=repr(v)): s.redis_args(v)

    def test_shell_join_neutralises_every_argument(self):
        import shlex
        nasty = ["a'b", 'a"b', 'a b', '$(id)', '`id`', 'a;b', '*', '\\', '', "it's"]
        self.assertEqual(shlex.split(s.shell_join(nasty)), nasty)


class Paths(unittest.TestCase):
    def test_safe_join(self):
        with tempfile.TemporaryDirectory() as base:
            ok = s.safe_join(base, 'redis-8.4.8.tar.gz')
            self.assertEqual(os.path.dirname(ok), os.path.realpath(base))
            for v in ('../x', '/etc/passwd', 'a/b', '..', '.', '', 'a\\b', 'x\x00y'):
                with self.assertRaises(s.InputError, msg=repr(v)): s.safe_join(base, v)

    def test_symlink_cannot_escape(self):
        with tempfile.TemporaryDirectory() as base, tempfile.TemporaryDirectory() as outside:
            os.symlink(outside, os.path.join(base, 'link'))
            with self.assertRaises(s.InputError): s.safe_join(base, 'link')


class Errors(unittest.TestCase):
    def test_secret_and_traceback_do_not_leak(self):
        s.register_secret('S3cr3t!pw')
        try:
            raise RuntimeError('redis-cli -h 1.2.3.4 -a S3cr3t!pw failed')
        except RuntimeError as e:
            import contextlib, io
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                shown = s.safe_error(e, 'test')
        self.assertNotIn('S3cr3t!pw', shown)
        self.assertNotIn('Traceback', shown)
        self.assertIn('reference ', shown)
        self.assertNotIn('S3cr3t!pw', err.getvalue())                    # not in the server log either
        self.assertIn('Traceback', err.getvalue())                       # but the traceback IS in the log

    def test_message_is_escaped(self):
        class Boom(Exception): pass
        import contextlib, io
        with contextlib.redirect_stderr(io.StringIO()):
            shown = s.safe_error(Boom('<img src=x onerror=alert(1)>'))
        self.assertNotIn('<img', shown)
        self.assertNotIn('onerror', shown)                               # the exception text is not shown at all

    def test_unexpected_error_text_stays_in_the_log(self):
        import contextlib, io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            shown = s.safe_error(FileNotFoundError("[Errno 2] No such file: '/etc/secret-path'"))
        self.assertNotIn('/etc/secret-path', shown)
        self.assertIn('/etc/secret-path', err.getvalue())

    def test_input_error_is_shown_as_is(self):
        self.assertEqual(s.safe_error(s.InputError('Invalid port.')), 'Invalid port.')

    def test_path_inside(self):
        import tempfile
        base = tempfile.mkdtemp()
        inside = s.path_inside(base, 'redis-8.4.8/src/redis-server')
        self.assertEqual(inside, os.path.normpath(base) + '/redis-8.4.8/src/redis-server')
        for bad in ('../outside', '/etc/passwd', 'a/../../b', 'redis-8.4.8/../../x'):
            with self.assertRaises(s.InputError):
                s.path_inside(base, bad)

    def test_path_inside_accepts_a_symlinked_version_directory(self):
        import tempfile
        base, elsewhere = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.symlink(elsewhere, os.path.join(base, 'redis-8.4.8'))
        self.assertEqual(s.path_inside(base, 'redis-8.4.8/src/redis-server'),
                         os.path.normpath(base) + '/redis-8.4.8/src/redis-server')

    def test_public_message_only_shows_validator_messages(self):
        self.assertEqual(s.public_message(s.InputError('Invalid port.')), 'Invalid port.')
        self.assertEqual(s.public_message(ValueError('<script>alert(1)</script>')), 'Invalid value.')
        self.assertEqual(s.public_message(Exception('secret /etc/path')), 'Invalid value.')
        with self.assertRaises(s.InputError) as ctx:
            s.valid_port('99999')
        self.assertEqual(s.public_message(ctx.exception), 'Invalid port.')

    def test_redact_patterns(self):
        self.assertNotIn('hunter2', s.redact('cmd -a hunter2 --no-auth-warning'))
        self.assertNotIn('hunter2', s.redact('requirepass "hunter2"'))


if __name__ == '__main__':
    unittest.main()
