import os
import shlex
import subprocess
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

    def test_redisCliQuery_filters_like_grep(self):
        real = pareFunc.runArgs
        text = 'role:master\nconnected_slaves:1\nslave0:ip=10.0.0.2,port=7002,state=online\nmaster_repl_offset:5'
        try:
            pareFunc.runArgs = lambda argv, **k: (0, text)
            q = lambda **f: pareFunc.redisCliQuery('10.0.0.1', '7001', ['info', 'replication'], **f)
            self.assertEqual(q(), (0, text))                                          # no filter: unchanged
            self.assertEqual(q(grep=['role']), (0, 'role:master'))                    # | grep role
            self.assertEqual(q(grep=['slave', 'online']), (0, 'slave0:ip=10.0.0.2,port=7002,state=online'))  # two greps
            self.assertEqual(q(grep_any=['role:', 'offset']), (0, 'role:master\nmaster_repl_offset:5'))      # grep -e a -e b
            self.assertEqual(q(grep=['master'], exclude=['offset']), (0, 'role:master'))                      # | grep -v
            self.assertEqual(q(grep=['nothing']), (1, ''))                           # grep with no match: status 1
            with self.assertRaises(subprocess.CalledProcessError):
                pareFunc.redisCliOutput('10.0.0.1', '7001', ['info'], grep=['nothing'])
            self.assertEqual(pareFunc.redisCliOutput('10.0.0.1', '7001', ['info'], grep=['role']), 'role:master')
        finally:
            pareFunc.runArgs = real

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


class ConfigFileWriting(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.root = tempfile.mkdtemp() + '/'
        names = ('pareTmpDir', 'redisConfigDir', 'pareLogFile', 'unixSocketDir', 'pidFileDir', 'redisLogDir', 'is_local_server')
        self.saved = {n: getattr(pareFunc, n) for n in names}
        pareFunc.redisConfigDir = self.root + 'conf/'
        pareFunc.pareLogFile = self.root + 'test.log'
        pareFunc.is_local_server = lambda ip: True

    def tearDown(self):
        for n, v in self.saved.items():
            setattr(pareFunc, n, v)

    def test_a_missing_local_temp_directory_is_created(self):
        pareFunc.pareTmpDir = self.root + 'not-there-yet/'            # a fresh install has no such directory
        self.assertTrue(pareFunc.redisConfMaker('127.0.0.1', '1', '7001', '50mb'))
        self.assertTrue(os.path.isfile(self.root + 'not-there-yet/redisN1_P7001.conf'))
        self.assertTrue(os.path.isfile(self.root + 'conf/node1/redisN1_P7001.conf'))     # and it was copied on

    def test_redisDirMaker_prepares_the_binary_directory_of_the_given_version(self):
        base = self.root + 'bin/'
        saved = {n: getattr(pareFunc, n) for n in ('redisBinaryBase', 'redisBinaryDir', 'redisDataDir', 'redisLogDir')}
        try:
            pareFunc.redisBinaryBase, pareFunc.redisBinaryDir = base, base + 'redis-9.9.9/'      # 9.9.9 is the configured one
            pareFunc.redisDataDir, pareFunc.redisLogDir = self.root + 'data/', self.root + 'log/'
            pareFunc.unixSocketDir, pareFunc.pidFileDir = self.root + 'sock/', self.root + 'pid/'
            self.assertTrue(pareFunc.redisDirMaker('127.0.0.1', '1', '8.4.1'))
            self.assertTrue(os.path.isdir(base + 'redis-8.4.1'))
            self.assertFalse(os.path.exists(base + 'redis-9.9.9'))                          # the configured one is left alone
            self.assertTrue(pareFunc.redisDirMaker('127.0.0.1', '1'))                       # default: the configured version
            for bad in ('../x', '8.4.1/../../y', '/etc'):                                    # never builds a path outside the base
                self.assertFalse(pareFunc.redisDirMaker('127.0.0.1', '1', bad))
            self.assertFalse(os.path.exists(os.path.join(self.root, 'x')))
            self.assertTrue(os.path.isdir(base + 'redis-9.9.9'))
        finally:
            for n, v in saved.items():
                setattr(pareFunc, n, v)

    def test_redisConfText_is_pure_and_pins_the_data_directory(self):
        pareFunc.pareTmpDir = self.root + 'tmp-must-stay-empty/'
        saved = pareFunc.redisDataDir
        try:
            pareFunc.redisDataDir = '/data/u/projects/demo/'
            text = pareFunc.redisConfText('10.0.0.1', '3', '7003', '50mb')
        finally:
            pareFunc.redisDataDir = saved
        self.assertIn('dir "/data/u/projects/demo/"\n', text)       # rdb and aof must not depend on the start directory
        self.assertIn('bind 10.0.0.1\nport 7003\n', text)
        self.assertIn('maxmemory 50mb', text)
        self.assertFalse(os.path.exists(self.root + 'tmp-must-stay-empty'))      # nothing was written

    def test_a_failed_write_is_reported_not_ignored(self):
        open(self.root + 'a-file', 'w').close()
        pareFunc.pareTmpDir = self.root + 'a-file/sub/'              # cannot be created: its parent is a file
        self.assertFalse(pareFunc.redisConfMaker('127.0.0.1', '1', '7001', '50mb'))
        self.assertFalse(os.path.exists(self.root + 'conf/node1/redisN1_P7001.conf'))

    def test_fileClearWrite_reports_success(self):
        self.assertTrue(pareFunc.fileClearWrite(self.root + 'x.txt', 'hello'))
        self.assertFalse(pareFunc.fileClearWrite(self.root + 'no/such/dir/x.txt', 'hello'))


if __name__ == '__main__':
    unittest.main()
