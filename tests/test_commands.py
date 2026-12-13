import os
import shlex
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pareFunc


class RedisConnectCmd(unittest.TestCase):
    def setUp(self):
        self.saved = (pareFunc.redisPwdAuthentication, pareFunc.redisPwd, pareFunc.redisBinaryDir)
        pareFunc.redisBinaryDir = '/opt/redis/'

    def tearDown(self):
        pareFunc.redisPwdAuthentication, pareFunc.redisPwd, pareFunc.redisBinaryDir = self.saved

    def test_plain_values_give_the_original_command(self):
        pareFunc.redisPwdAuthentication, pareFunc.redisPwd = True, 'secret123'
        self.assertEqual(pareFunc.redisConnectCmd('10.0.0.1', '7001', 'ping'),
                         '/opt/redis/src/redis-cli -h 10.0.0.1 -p 7001 --no-auth-warning -a secret123 ping')
        pareFunc.redisPwdAuthentication = False
        self.assertEqual(pareFunc.redisConnectCmd('10.0.0.1', '7001', 'ping', True),
                         '/opt/redis//src/redis-cli -h 10.0.0.1 -p 7001 -c ping')

    def test_hostile_host_port_and_password_stay_one_argument(self):
        pareFunc.redisPwdAuthentication, pareFunc.redisPwd = True, 'p;touch /tmp/x $(id)'
        cmd = pareFunc.redisConnectCmd('1.2.3.4;id', '7001 && id', 'ping')
        words = shlex.split(cmd)
        self.assertEqual(words[words.index('-h') + 1], '1.2.3.4;id')
        self.assertEqual(words[words.index('-p') + 1], '7001 && id')
        self.assertEqual(words[words.index('-a') + 1], 'p;touch /tmp/x $(id)')
        self.assertNotIn(';id ', cmd.replace("'1.2.3.4;id'", ''))


class ArgumentListHelpers(unittest.TestCase):
    def test_runArgs_matches_getstatusoutput(self):
        self.assertEqual(pareFunc.runArgs(['sh', '-c', 'echo out; echo err 1>&2; exit 3']), (3, 'out\nerr'))
        self.assertEqual(pareFunc.runArgs(['echo', 'a;b $(id) | c']), (0, 'a;b $(id) | c'))     # data, not shell syntax

    def test_runArgs_missing_program_and_cwd(self):
        status, output = pareFunc.runArgs(['/nonexistent/program'])
        self.assertEqual(status, 127)
        self.assertEqual(pareFunc.runArgs(['pwd'], cwd='/tmp')[1].replace('/private', ''), '/tmp')

    def test_sshArgs(self):
        self.assertEqual(pareFunc.sshArgs('10.0.0.5', 'free -g'),
                         ['ssh', '-q', '-o', 'StrictHostKeyChecking no', pareFunc.pareOSUser + '@10.0.0.5', '-C', 'free -g'])
        for bad in ('10.0.0.5;id', '-oProxyCommand=id', 'a b', ''):
            with self.assertRaises(ValueError):
                pareFunc.sshArgs(bad, 'id')

    def test_cmdText_hides_the_password(self):
        text = pareFunc.cmdText(['redis-cli', '-a', 'secret123', 'PING'])
        self.assertNotIn('secret123', text)
        self.assertIn('PING', text)

    def test_redisCliArgs_keeps_every_value_one_word(self):
        saved = (pareFunc.redisPwdAuthentication, pareFunc.redisPwd, pareFunc.redisBinaryDir)
        try:
            pareFunc.redisBinaryDir = '/opt/redis/'
            pareFunc.redisPwdAuthentication, pareFunc.redisPwd = 'on', 'p;w $x'
            argv = pareFunc.redisCliArgs('10.0.0.1', '7001', ['SET', 'k', 'a b; touch x'], cluster_mode=True)
            self.assertEqual(argv, ['/opt/redis/src/redis-cli', '-h', '10.0.0.1', '-p', '7001', '-c',
                                    '--no-auth-warning', '-a', 'p;w $x', 'SET', 'k', 'a b; touch x'])
        finally:
            pareFunc.redisPwdAuthentication, pareFunc.redisPwd, pareFunc.redisBinaryDir = saved

    def test_installedRedisServer_comes_from_the_listing(self):
        import tempfile
        base = tempfile.mkdtemp() + '/'
        os.makedirs(base + 'redis-8.4.8/src')
        open(base + 'redis-8.4.8/src/redis-server', 'w').close()
        saved = pareFunc.redisBinaryBase
        try:
            pareFunc.redisBinaryBase = base
            self.assertEqual(pareFunc.installedRedisServer('8.4.8'), base + 'redis-8.4.8/src/redis-server')
            for bad in ('8.4.9', '../etc', '8.4.8/../../x', '8.4.8;touch x', ''):
                self.assertIsNone(pareFunc.installedRedisServer(bad))
        finally:
            pareFunc.redisBinaryBase = saved

    def test_localRedisProcess_filters_like_the_old_pipeline(self):
        real = pareFunc.runArgs
        try:
            pareFunc.runArgs = lambda argv, **k: (0, 'u 4242 1 redis-server *:7001\nu 4243 1 grep redis-server 4242 \nu 99 1 vim x')
            self.assertEqual(pareFunc.localRedisProcess('4242'), (0, 'u 4242 1 redis-server *:7001'))
            self.assertEqual(pareFunc.localRedisProcess('5555'), (0, ''))
        finally:
            pareFunc.runArgs = real


if __name__ == '__main__':
    unittest.main()
