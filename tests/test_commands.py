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


if __name__ == '__main__':
    unittest.main()
