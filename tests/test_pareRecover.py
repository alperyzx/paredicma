import ast
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import pareRecover as rec  # noqa: E402

ID1, ID2, ID3 = 'a' * 40, 'b' * 40, 'c' * 40

CLUSTER_NODES = f'''{ID1} 10.0.0.1:7001@17001 myself,master - 0 0 1 connected 0-5460
{ID2} 10.0.0.2:7001@17001,host2 master - 0 1700000000 2 connected 5461-10922
{ID3} 10.0.0.2:7002@17002 slave {ID2} 0 1700000001 2 connected
'''

INFO = '''# Server
redis_version:7.4.2
executable:/data/alper/.reBin/redis-7.4.2/src/redis-server
config_file:/data/alper/projects/demo/conf/node{n}/redisN{n}_P{port}.conf
process_id:1234
# Cluster
cluster_enabled:1
'''


def node(n, host, port, maxmemory='52428800', **config):
    base = {'dir': '/data/alper/projects/demo',   # Redis reports dir without a trailing slash
            'cluster-config-file': f'/data/alper/projects/demo/conf/node{n}/node{n}_P{port}.conf', 'logfile': f'/data/alper/projects/demo/log/redisN{n}_P{port}.log',
            'pidfile': f'/var/run/redisN{n}_P{port}.pid', 'unixsocket': f'/tmp/redisN{n}_P{port}.sock',
            'maxmemory': maxmemory, 'appendonly': 'yes', 'appendfsync': 'everysec',
            'save': '3600 1000 1800 10000', 'cluster-node-timeout': '5000',
            'cluster-replica-validity-factor': '0', 'cluster-migration-barrier': '1',
            'slowlog-log-slower-than': '1000', 'slowlog-max-len': '10', 'latency-monitor-threshold': '100'}
    base.update(config)
    info = rec.parse_info(INFO.format(n=n, port=port))
    return {'id': 'x' * 40, 'host': host, 'port': str(port), 'flags': ['master'], 'number': n,
            'info': info, 'config': base}


def discovery(*nodes):
    return {'seed': 'x', 'nodes': list(nodes)}


class Parsers(unittest.TestCase):
    def test_cluster_nodes(self):
        nodes = rec.parse_cluster_nodes(CLUSTER_NODES)
        self.assertEqual([(n['host'], n['port']) for n in nodes],
                         [('10.0.0.1', '7001'), ('10.0.0.2', '7001'), ('10.0.0.2', '7002')])
        self.assertEqual(nodes[2]['master_id'], ID2)
        self.assertEqual(nodes[0]['master_id'], '')

    def test_empty_address_uses_seed(self):
        nodes = rec.parse_cluster_nodes(f'{ID1} :7001@17001 myself,master - 0 0 1 connected 0-16383\n', '10.9.9.9')
        self.assertEqual(nodes[0]['host'], '10.9.9.9')

    def test_noaddr_and_bad_values_rejected(self):
        with self.assertRaises(rec.RecoverError):
            rec.parse_cluster_nodes(f'{ID1} :0@0 noaddr,master - 0 0 1 disconnected\n')
        with self.assertRaises(rec.sec.InputError):
            rec.parse_cluster_nodes(f'{ID1} $(id):7001@1 master - 0 0 1 connected\n')

    def test_config_get_keeps_empty_values(self):
        self.assertEqual(rec.parse_config_get('dir\n/x\nlogfile\n\nsave\n3600 1'),
                         {'dir': '/x', 'logfile': '', 'save': '3600 1'})
        with self.assertRaises(rec.RecoverError):
            rec.parse_config_get('dir\n/x\nlogfile')

    def test_human_memory(self):
        self.assertEqual(rec.human_memory('52428800'), '50mb')
        self.assertEqual(rec.human_memory('2147483648'), '2gb')
        self.assertEqual(rec.human_memory('0'), '0')
        self.assertEqual(rec.human_memory('1000'), '1000')
        with self.assertRaises(rec.RecoverError):
            rec.human_memory('1mb; rm')


class Checked(unittest.TestCase):
    def test_authentication_failures_are_named(self):
        for output in ('AUTH failed: WRONGPASS invalid username-password pair or user is disabled.',
                       'NOAUTH Authentication required.'):
            with self.assertRaisesRegex(rec.RecoverError, 'authentication failed'):
                rec._checked(0, output, 'node')

    def test_other_errors_and_good_output(self):
        with self.assertRaisesRegex(rec.RecoverError, 'Could not connect'):
            rec._checked(1, 'Could not connect to Redis at 1.2.3.4:7001: refused', 'node')
        with self.assertRaises(rec.RecoverError):
            rec._checked(0, '', 'node')
        self.assertEqual(rec._checked(0, 'dir\n/x', 'node'), 'dir\n/x')


class PreFlight(unittest.TestCase):
    """The pre-flight script runs for real (locally) against directories built in a temp dir."""

    def setUp(self):
        import tempfile
        self.root = os.path.realpath(tempfile.mkdtemp())
        r = self.root
        for d in ('data/appendonlydir', 'conf', 'log', 'pid', 'sock'):
            os.makedirs(f'{r}/{d}')
        self.write(f'{r}/data/dumpN1_P7001.rdb', 'x' * 100)
        self.write(f'{r}/data/appendonlydir/appendonlyN1_P7001.aof.manifest', 'm')
        self.write(f'{r}/redis-server', '#!/bin/sh\n')
        os.chmod(f'{r}/redis-server', 0o755)
        self.node = node(1, '127.0.0.1', 7001, dir=f'{r}/data', logfile=f'{r}/log/n.log', pidfile=f'{r}/pid/n.pid',
                         unixsocket=f'{r}/sock/n.sock', dbfilename='dumpN1_P7001.rdb', appendfilename='appendonlyN1_P7001.aof',
                         appenddirname='appendonlydir', **{'cluster-config-file': f'{r}/conf/node1/node1_P7001.conf'})
        self.node['info'].update(executable=f'{r}/redis-server', process_id=str(os.getpid()))
        self.runner = rec.Runner(os.environ.get('USER') or 'nobody')

    @staticmethod
    def write(path, text):
        with open(path, 'w') as f:
            f.write(text)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def states(self):
        return {name: (state, detail) for name, state, detail in rec.check_node(self.node, self.runner)}

    def test_a_healthy_node_passes(self):
        got = self.states()
        self.assertEqual([k for k, (s, _) in got.items() if s == 'fail'], [], got)
        self.assertEqual(got['dir.conf'][0], 'ok')
        self.assertIn('will be created', got['dir.conf'][1])           # node1/ does not exist yet
        self.assertIn('100 bytes', got['data.rdb'][1])

    def test_a_process_of_another_user_fails(self):
        self.node['info']['process_id'] = '1'                          # init/launchd runs as root
        self.assertEqual(self.states()['process'][0], 'fail')

    def test_a_missing_process_fails(self):
        self.node['info']['process_id'] = '999999'
        self.assertIn('not found', self.states()['process'][1])

    def test_missing_data_dir_and_files_fail(self):
        import shutil
        shutil.rmtree(f'{self.root}/data/appendonlydir')
        os.remove(f'{self.root}/data/dumpN1_P7001.rdb')
        got = self.states()
        self.assertEqual(got['data.aof'][0], 'fail')
        self.assertEqual(got['data.manifest'][0], 'fail')
        self.assertEqual(got['data.rdb'][0], 'warn')                   # never saved is not fatal

    def test_unwritable_directories(self):
        if os.geteuid() == 0:
            self.skipTest('root can write everywhere')
        os.chmod(f'{self.root}/log', 0o500)
        os.chmod(f'{self.root}/pid', 0o500)
        try:
            got = self.states()
        finally:
            os.chmod(f'{self.root}/log', 0o700)
            os.chmod(f'{self.root}/pid', 0o700)
        self.assertEqual(got['dir.log'][0], 'fail')
        self.assertEqual(got['dir.pid'][0], 'ok')                      # Redis runs without a pid file: not reported
        self.assertIn('not writable', got['dir.pid'][1])
        self.assertIn('harmless', got['dir.pid'][1])
        self.assertEqual(rec.group_check_results({'h:1': [(n, st, d) for n, (st, d) in got.items()]})[0][1], 'dir.log')
        self.assertNotIn('dir.pid', [g[1] for g in rec.group_check_results({'h:1': [(n, st, d) for n, (st, d) in got.items()]})])

    def test_data_on_another_disk_through_symlinks(self):
        # the only way to keep rdb and aof elsewhere: symlinks inside dir (Redis takes one dir, no paths in the names)
        import shutil
        other = f'{self.root}/disk2'
        os.makedirs(other)
        shutil.move(f'{self.root}/data/appendonlydir', f'{other}/appendonlydir')
        os.symlink(f'{other}/appendonlydir', f'{self.root}/data/appendonlydir')
        shutil.move(f'{self.root}/data/dumpN1_P7001.rdb', f'{other}/dump.rdb')
        os.symlink(f'{other}/dump.rdb', f'{self.root}/data/dumpN1_P7001.rdb')
        self.write(f'{other}/appendonlydir/big.aof', 'x' * 300000)
        got = self.states()
        self.assertEqual([k for k, (s, _) in got.items() if s == 'fail'], [], got)
        self.assertEqual(got['data.aof'][0], 'ok')
        self.assertEqual(got['data.manifest'][0], 'ok')
        used = int(got['disk'][1].split('data ')[1].rstrip('KB'))
        self.assertGreaterEqual(used, 300)                          # du followed the links: 300 KB of data counted

    def test_binary_and_existing_config(self):
        os.chmod(f'{self.root}/redis-server', 0o644)
        os.makedirs(f'{self.root}/conf/node1')
        self.write(f'{self.root}/conf/node1/redisN1_P7001.conf', 'x')
        got = self.states()
        self.assertEqual(got['binary'][0], 'fail')
        self.assertEqual(got['config'][0], 'ok')                          # information, not a warning
        self.assertIn('exists', got['config'][1])

    def test_unreachable_server_is_one_failed_check(self):
        self.node['host'] = '192.0.2.1'                                # TEST-NET, nothing answers
        runner = rec.Runner('alper')
        runner.run = lambda host, script, **k: (255, 'ssh: connect to host 192.0.2.1 port 22: Connection timed out')
        got = rec.check_node(self.node, runner)
        self.assertEqual(got, [('ssh', 'fail', 'ssh: connect to host 192.0.2.1 port 22: Connection timed out')])

    def test_hostile_file_names_are_rejected(self):
        self.node['config']['dbfilename'] = 'x"; touch /tmp/pwned; "'
        with self.assertRaises(rec.RecoverError):
            rec.check_node(self.node, self.runner)

    def test_the_script_changes_nothing(self):
        before = sorted(os.listdir(self.root))
        self.states()
        self.assertEqual(sorted(os.listdir(self.root)), before)
        self.assertFalse(os.path.exists(f'{self.root}/conf/node1'))


class RunnerInput(unittest.TestCase):
    def test_a_command_without_input_does_not_read_the_terminal(self):
        import subprocess as sp
        import sys
        code = ("import sys; sys.path.insert(0, %r); import pareRecover as r; "
                "print(r.Runner('x').run('127.0.0.1', 'cat; echo after')); print(repr(sys.stdin.readline()))"
                % os.path.join(os.path.dirname(__file__), '..'))
        out = sp.run([sys.executable, '-c', code], input='typed by the user\n', stdout=sp.PIPE, universal_newlines=True).stdout
        self.assertIn("(0, 'after')", out)                          # cat saw an empty stdin
        self.assertIn("'typed by the user\\n'", out)                 # and the user's line is still there


class RefreshProcessIds(unittest.TestCase):
    def test_a_restarted_node_gets_its_current_process_id(self):
        d = discovery(node(1, '10.0.0.1', 7001), node(2, '10.0.0.2', 7001), node(3, '10.0.0.3', 7001))
        saved = rec.redis_query

        def fake(host, port, args, password=None, redis_cli='redis-cli', **k):
            if host == '10.0.0.3':
                return 1, 'Could not connect'
            return 0, '# Server\nprocess_id:' + ('555' if host == '10.0.0.1' else 'junk') + '\n'
        rec.redis_query = fake
        try:
            rec.refresh_process_ids(d, 'pw')
        finally:
            rec.redis_query = saved
        pids = [n['info']['process_id'] for n in d['nodes']]
        self.assertEqual(pids, ['555', '1234', '1234'])             # updated; junk and unreachable keep the saved one


class RenamedCommands(unittest.TestCase):
    def setUp(self):
        self.saved = (rec.redis_query, dict(rec.COMMAND_NAMES))
        self.addCleanup(self.restore)

    def restore(self):
        rec.redis_query = self.saved[0]
        rec.COMMAND_NAMES.clear()
        rec.COMMAND_NAMES.update(self.saved[1])

    def fake_cluster(self, unavailable=(), names=None):
        """redis_query for a node where `unavailable` standard names do not work and names maps a new name -> command."""
        names = names or {}

        def fake(host, port, args, password=None, redis_cli='redis-cli', **k):
            args = [str(a) for a in args]
            if args[:2] == ['COMMAND', 'INFO']:
                name = args[2]
                if name in names:
                    return 0, names[name].lower() + '\n1\nwrite'
                known = {c for c in rec.PROBED}
                return 0, ('' if name.upper() in unavailable or name.upper() not in known
                           else name.lower() + '\n-1\nwrite')
            return 1, 'ERR'
        return fake

    def test_rename_values_are_validated(self):
        self.assertEqual(rec.parse_rename_args(['config=cfgx', 'DEBUG=']), {'CONFIG': 'cfgx', 'DEBUG': ''})
        # real names use symbols: the example shipped in pareConfig.py.default is aO**3p**qw
        self.assertEqual(rec.parse_rename_args(['FLUSHALL=aO**3p**qw', 'FLUSHDB=qw**f0**tU', 'KEYS=a$b!c#d%e']),
                         {'FLUSHALL': 'aO**3p**qw', 'FLUSHDB': 'qw**f0**tU', 'KEYS': 'a$b!c#d%e'})
        for bad in ('FLUSHALL=x"; shutdown', 'FLUSHALL=a b', 'FLUSHALL=ünï', 'x;id=abc', 'FLUSHALL', 'F=' + 'a' * 65,
                    'FLUSHALL=a\\b', 'FLUSHALL=a\nb', 'FLUSHALL=a\tb', 'FLUSHALL=a\x00b'):
            with self.assertRaises(rec.RecoverError, msg=bad):
                rec.parse_rename_args([bad])
        self.assertEqual(rec.rename_line('flushall', 'xabc_1'), 'rename-command FLUSHALL "xabc_1"')
        line = rec.rename_line('FLUSHALL', 'aO**3p**qw')
        self.assertEqual(line, 'rename-command FLUSHALL "aO**3p**qw"')
        self.assertEqual(rec.parse_renames([line]), {'FLUSHALL': 'aO**3p**qw'})        # survives the round trip
        text = 'port 7001\n' + line + '\nrename-command FLUSHDB  "qw**f0**tU"\n'          # like the shipped template
        self.assertEqual(rec.parse_renames(rec.parse_conf(text)[1]), {'FLUSHALL': 'aO**3p**qw', 'FLUSHDB': 'qw**f0**tU'})
        self.assertEqual(rec.parse_renames(['rename-command FLUSHALL "xabc"', 'rename-command DEBUG ""']),
                         {'FLUSHALL': 'xabc', 'DEBUG': ''})

    def test_availability_and_candidate_names(self):
        rec.redis_query = self.fake_cluster(unavailable=('FLUSHALL',), names={'faold': 'flushall'})
        self.assertTrue(rec.command_available('h', '1', 'KEYS', 'pw'))
        self.assertFalse(rec.command_available('h', '1', 'FLUSHALL', 'pw'))
        self.assertTrue(rec.name_works('h', '1', 'FLUSHALL', 'faold', 'pw'))
        self.assertFalse(rec.name_works('h', '1', 'FLUSHALL', 'nope', 'pw'))
        self.assertFalse(rec.name_works('h', '1', 'KEYS', 'faold', 'pw'))        # a name of another command
        self.assertFalse(rec.name_works('h', '1', 'FLUSHALL', '', 'pw'))
        rec.redis_query = lambda *a, **k: (0, 'WRONGPASS invalid username-password pair')
        with self.assertRaises(rec.RecoverError):
            rec.command_available('h', '1', 'KEYS', 'pw')
        rec.redis_query = lambda *a, **k: (0, "ERR unknown command 'command'")
        self.assertIsNone(rec.command_available('h', '1', 'KEYS', 'pw'))         # COMMAND itself renamed: cannot tell

    def test_classification(self):
        avail = {c: True for c in rec.PROBED}
        avail.update(FLUSHALL=False, DEBUG=False, CONFIG=False)
        works = lambda cmd, name: (cmd, name) in {('FLUSHALL', 'faold'), ('CONFIG', 'cfgx')}
        rows = {r['cmd']: r for r in rec.classify_renames(
            {'FLUSHALL': 'faold', 'CONFIG': 'newcfg', 'DEBUG': '', 'KEYS': 'k2', 'SET': 'myset'}, avail, works)}
        self.assertEqual(rows['FLUSHALL']['status'], 'verified')                 # the live node already behaves so
        self.assertEqual(rows['DEBUG']['status'], 'verified')                    # disabled live, disabled in the config
        self.assertEqual(rows['CONFIG']['status'], 'change')                     # a new name for CONFIG
        self.assertFalse(rows['CONFIG']['blocking'])                             # CONFIG is not stored anywhere
        self.assertEqual(rows['KEYS']['status'], 'change')                       # live KEYS is not renamed
        self.assertEqual(rows['SET']['status'], 'unchecked')
        rows = {r['cmd']: r for r in rec.classify_renames({}, avail, works)}
        self.assertEqual({c: r['status'] for c, r in rows.items()},
                         {'FLUSHALL': 'reenable', 'DEBUG': 'reenable', 'CONFIG': 'reenable'})
        self.assertTrue(rows['FLUSHALL']['blocking'])
        self.assertFalse(rows['DEBUG']['blocking'])
        rows = rec.classify_renames({'FLUSHALL': 'zzz'}, avail, works)
        self.assertTrue([r for r in rows if r['cmd'] == 'FLUSHALL'][0]['blocking'])       # a changed propagated name
        self.assertEqual(rec.classify_renames({}, {c: None for c in rec.PROBED}, works), [])     # nothing can be told

    def test_detection_and_proposals(self):
        rec.redis_query = self.fake_cluster(unavailable=('FLUSHALL', 'DEBUG'))
        d = discovery(node(1, '10.0.0.1', 7001), node(2, '10.0.0.2', 7001))
        found = rec.detect_renames(d, 'pw')
        self.assertEqual(len(found['FLUSHALL']['missing']), 2)
        self.assertEqual(found['KEYS']['missing'], [])
        proposed = rec.suggest_renames(found, known={'DEBUG'})
        self.assertEqual(list(proposed), ['FLUSHALL'])                           # DEBUG is already known
        self.assertRegex(proposed['FLUSHALL'], r'x[0-9a-f]{16}')
        self.assertNotEqual(proposed['FLUSHALL'], rec.suggest_renames(found, set())['FLUSHALL'])    # random each time
        found['KEYS'] = {'missing': ['10.0.0.1:7001'], 'present': ['10.0.0.2:7001']}
        self.assertNotIn('KEYS', rec.suggest_renames(found, set()))               # nodes disagree: nothing is proposed

    def test_supplied_names_are_verified_on_every_node(self):
        rec.redis_query = self.fake_cluster(unavailable=('FLUSHALL', 'DEBUG'), names={'faold': 'flushall'})
        d = discovery(node(1, '10.0.0.1', 7001), node(2, '10.0.0.2', 7001))
        self.assertEqual(rec.verify_supplied(d, {'FLUSHALL': 'faold', 'DEBUG': ''}, 'pw'), [])
        self.assertEqual(len(rec.verify_supplied(d, {'FLUSHALL': 'wrong'}, 'pw')), 2)
        self.assertEqual(len(rec.verify_supplied(d, {'KEYS': ''}, 'pw')), 2)      # KEYS works, so it is not disabled

    def test_a_renamed_command_word_is_used_for_queries(self):
        import subprocess as sp
        seen = []

        class Done:
            stdout, returncode = 'OK', 0
        real = sp.run
        sp.run = lambda argv, **k: seen.append(argv) or Done()
        try:
            rec.COMMAND_NAMES.update({'CONFIG': 'cfgx'})
            rec.redis_query = self.saved[0]
            rec.redis_query('127.0.0.1', '7001', ['CONFIG', 'GET', 'dir'], 'pw')
            rec.redis_query('127.0.0.1', '7001', ['config', 'get', 'dir'], 'pw')
            rec.redis_query('127.0.0.1', '7001', ['INFO'], 'pw')
        finally:
            sp.run = real
        self.assertEqual([a[5] for a in seen], ['cfgx', 'cfgx', 'INFO'])
        self.assertEqual(seen[0][6:], ['GET', 'dir'])

    def test_unknown_command_error_points_to_rename(self):
        with self.assertRaisesRegex(rec.RecoverError, '--rename'):
            rec._checked(0, "ERR unknown command 'CONFIG', with args beginning with: 'GET'", 'node')

    def test_renames_file_and_live_names(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        rec.save_renames({'CONFIG': {'name': 'cfgx', 'live': True}, 'FLUSHALL': {'name': 'xnew', 'live': False}}, d)
        self.assertEqual(oct(os.stat(f'{d}/renames.json').st_mode & 0o777), '0o600')
        loaded = rec.load_renames(d)
        self.assertEqual(loaded['FLUSHALL'], {'name': 'xnew', 'live': False})
        rec.use_live_names(loaded)
        self.assertEqual(rec.COMMAND_NAMES, {'CONFIG': 'cfgx'})                  # a proposed name is not live yet
        self.assertEqual(rec.load_renames(d + '/nothing'), {})

    def test_generated_config_carries_the_rename_lines(self):
        s = rec.derive_settings(discovery(node(1, '10.0.0.1', 7001)), 'alper', '',
                                renames={'FLUSHALL': 'faold', 'DEBUG': ''})
        self.assertIn('rename-command DEBUG ""\nrename-command FLUSHALL "faold"', s['redisParameters'])
        with self.assertRaises(rec.RecoverError):
            rec.derive_settings(discovery(node(1, '10.0.0.1', 7001)), 'alper', '', renames={'FLUSHALL': 'x"\nshutdown'})


class CompactOutput(unittest.TestCase):
    def test_check_results_are_grouped(self):
        report = {'h1:1': [('ssh', 'ok', 'x'), ('dir.pid', 'warn', 'not writable: /var/run')],
                  'h1:2': [('ssh', 'ok', 'x'), ('dir.pid', 'warn', 'not writable: /var/run')],
                  'h2:1': [('ssh', 'ok', 'x'), ('dir.log', 'fail', 'not writable: /l'), ('dir.pid', 'warn', 'not writable: /var/run')]}
        groups = rec.group_check_results(report)
        self.assertEqual([(s, n, len(nodes)) for s, n, _, nodes in groups], [('fail', 'dir.log', 1), ('warn', 'dir.pid', 3)])
        self.assertEqual(rec.group_check_results({'h:1': [('ssh', 'ok', 'x')]}), [])


class CommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location('pare_recover_cli', os.path.join(os.path.dirname(__file__), '..', 'pare-recover.py'))
        cls.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.cli)

    def parse(self, *argv):
        return self.cli.build_parser().parse_args(list(argv))

    def test_global_options_work_before_and_after_the_step(self):
        for argv in (('--redis-cli', '/x/redis-cli', 'discover', '--seed', 'h:1'),
                     ('discover', '--seed', 'h:1', '--redis-cli', '/x/redis-cli'),
                     ('discover', '--redis-cli', '/x/redis-cli', '--seed', 'h:1')):
            self.assertEqual(self.parse(*argv).redis_cli, '/x/redis-cli', argv)

    def test_ssh_user_and_seed_are_optional_and_restore_exists(self):
        args = self.parse('restore')
        self.assertEqual((args.ssh_user, args.seed, args.yes), (None, None, False))     # filled from pareConfig.py
        self.assertIsNone(self.parse('discover').seed)
        self.assertIsNone(self.parse('check').ssh_user)
        self.assertTrue(self.parse('check', '-v').verbose)

    def test_redis_cli_is_found_by_itself(self):
        import shutil
        import tempfile
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        real, standard = shutil.which, self.cli.STANDARD_REDIS_CLI
        try:
            self.cli.STANDARD_REDIS_CLI = (f'{root}/no-such-place/*',)         # isolate from this machine's own binaries
            shutil.which = lambda name: None                                   # not in PATH
            os.makedirs(f'{root}/bin/src')
            cli = f'{root}/bin/src/redis-cli'
            with open(cli, 'w') as f:
                f.write('#!/bin/sh\n')
            os.chmod(cli, 0o755)
            self.assertEqual(self.cli.resolve_redis_cli('/given/redis-cli', {}, root), '/given/redis-cli')
            self.assertEqual(self.cli.resolve_redis_cli(None, {'redisBinaryDir': f'{root}/bin/'}, root), cli)
            rec.save_discovery({'nodes': [{'info': {'executable': f'{root}/bin/src/redis-server'}}]}, root)
            self.assertEqual(self.cli.resolve_redis_cli(None, {}, root), cli)       # next to the binary the nodes run
            os.remove(cli)
            with self.assertRaisesRegex(rec.RecoverError, '--redis-cli'):
                self.cli.resolve_redis_cli(None, {'redisBinaryDir': f'{root}/bin/'}, root)
            shutil.which = lambda name: '/usr/bin/redis-cli'
            self.assertEqual(self.cli.resolve_redis_cli(None, {}, root), '/usr/bin/redis-cli')
        finally:
            shutil.which, self.cli.STANDARD_REDIS_CLI = real, standard

    def test_redis_cli_is_found_in_paredicmas_own_binary_directory(self):
        import shutil
        import tempfile
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        for version in ('8.4.1', '8.4.8', '8.10.0'):
            os.makedirs(f'{root}/user/.reBin/redis-{version}/src')
            path = f'{root}/user/.reBin/redis-{version}/src/redis-cli'
            with open(path, 'w') as f:
                f.write('#!/bin/sh\n')
            os.chmod(path, 0o755)
        os.makedirs(f'{root}/user/.reBin/redis-9.9.9/src')
        with open(f'{root}/user/.reBin/redis-9.9.9/src/redis-cli', 'w') as f:            # not executable: never used
            f.write('x')
        patterns = (f'{root}/*/.reBin/redis-*/src/redis-cli',)
        found = self.cli.find_standard_redis_cli(patterns)
        self.assertEqual([p.split('/redis-')[1].split('/')[0] for p in found], ['8.10.0', '8.4.8', '8.4.1'])   # newest first
        real = os.getuid
        try:
            os.getuid = lambda: real() + 1                                              # a file that belongs to someone else
            self.assertEqual(self.cli.find_standard_redis_cli(patterns), [])
        finally:
            os.getuid = real
        saved_patterns, real_which = self.cli.STANDARD_REDIS_CLI, shutil.which
        try:
            self.cli.STANDARD_REDIS_CLI = patterns
            shutil.which = lambda name: None
            self.assertTrue(self.cli.resolve_redis_cli(None, {}, root).endswith('redis-8.10.0/src/redis-cli'))
            self.assertEqual(self.cli.resolve_redis_cli('/given', {}, root), '/given')   # an explicit choice always wins
            self.cli.STANDARD_REDIS_CLI = (f'{root}/nothing/*',)
            with self.assertRaisesRegex(rec.RecoverError, "standard directories"):
                self.cli.resolve_redis_cli(None, {}, root)
        finally:
            self.cli.STANDARD_REDIS_CLI, shutil.which = saved_patterns, real_which

    def test_plan_runs_without_an_ssh_user_but_the_commands_that_log_in_insist(self):
        import argparse
        for command in ('plan', 'discover', 'renames'):
            args = argparse.Namespace(command=command, ssh_user=None)
            self.assertIsNone(self.cli.resolve_ssh_user(args, {}))
        for command in ('check', 'apply', 'restore', 'generate'):
            with self.assertRaisesRegex(rec.RecoverError, '--ssh-user'):
                self.cli.resolve_ssh_user(argparse.Namespace(command=command, ssh_user=None), {})
            self.assertEqual(self.cli.resolve_ssh_user(argparse.Namespace(command=command, ssh_user=None),
                                                       {'pareOSUser': 'bip'}), 'bip')
            self.assertEqual(self.cli.resolve_ssh_user(argparse.Namespace(command=command, ssh_user='me'),
                                                       {'pareOSUser': 'bip'}), 'me')

    def test_the_first_node_that_answers_is_the_seed_and_a_wrong_password_stops_at_once(self):
        calls = []
        saved = rec.discover

        def fake(host, port, password, redis_cli):
            calls.append(host)
            if host == 'down':
                raise rec.RecoverError(f'{host}:{port} CLUSTER NODES: Could not connect to Redis')
            if host == 'badpw':
                raise rec.RecoverError(f'{host}:{port}: authentication failed (wrong or missing Redis password).')
            return {'nodes': []}
        rec.discover = fake
        try:
            self.assertEqual(self.cli.discover_any(['down:1', 'up:2', 'other:3'], 'pw', 'rc')[0], 'up:2')
            self.assertEqual(calls, ['down', 'up'])
            calls.clear()
            with self.assertRaisesRegex(rec.RecoverError, 'authentication failed'):
                self.cli.discover_any(['badpw:1', 'up:2'], 'pw', 'rc')
            self.assertEqual(calls, ['badpw'])                                       # not retried against other nodes
            with self.assertRaisesRegex(rec.RecoverError, 'No node answered'):
                self.cli.discover_any(['down:1'], 'pw', 'rc')
        finally:
            rec.discover = saved

    def test_the_plan_is_explained_in_plain_words(self):
        import contextlib
        import io
        n = node(1, '192.168.50.144', 6379)
        items = [{'number': 1, 'node': n, 'text': '', 'renames': [],
                  'diffs': [('maxmemory', '50mb', '62914560')]},
                 {'number': 2, 'node': node(2, '192.168.50.144', 6389), 'text': '', 'diffs': [], 'renames': []}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            clean = self.cli.print_plan(items)
        text = out.getvalue()
        self.assertFalse(clean)
        self.assertIn('your files: 50mb', text)
        self.assertIn('the node runs: 60mb', text)                                    # bytes shown as people read them
        self.assertNotIn('62914560', text.replace('50mb', ''))
        self.assertIn('pareNodeList.py', text)
        self.assertIn('CONFIG SET maxmemory 50mb', text)
        self.assertNotIn('#2', text)                                                  # nodes that match are not listed
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            clean = self.cli.print_plan([items[1]])
        self.assertTrue(clean)
        self.assertIn('all 1 configs match', out.getvalue())

    def test_blocked_renames_are_explained_once_with_the_fix(self):
        import contextlib
        import io
        def item(n):
            return {'number': n, 'node': node(n, '10.0.0.1', 7000 + n), 'text': '', 'diffs': [],
                    'renames': [{'cmd': 'FLUSHALL', 'name': 'x', 'status': 'change', 'blocking': True},
                                {'cmd': 'FLUSHDB', 'name': None, 'status': 'reenable', 'blocking': True},
                                {'cmd': 'DEBUG', 'name': 'y', 'status': 'change', 'blocking': False}]}
        items = [item(i) for i in range(1, 7)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            clean = self.cli.print_plan(items)
        text = out.getvalue()
        self.assertFalse(clean)
        self.assertEqual(text.count('BLOCKED FLUSHALL'), 1)                           # once, not once per node
        self.assertIn('(all 6 nodes)', text)
        self.assertIn("renames --rename FLUSHALL='<the name the nodes use>'", text)    # how to fix it
        self.assertIn('RANDOM names', text)
        self.assertIn('rename-command FLUSHDB "<the name the nodes use>"', text)
        self.assertIn('NOTE    DEBUG', text)                                           # not stored anywhere: only a note
        self.assertNotIn('BLOCKED DEBUG', text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            clean = self.cli.print_plan(items, accept_renames=True)
        self.assertTrue(clean)
        self.assertNotIn('BLOCKED', out.getvalue())

    def test_defaults_and_precedence(self):
        args = self.parse('plan')
        self.assertEqual((args.redis_cli, args.dir), (None, 'recovery'))     # None: found by itself
        args = self.parse('--redis-cli', '/a', '--dir', 'd1', 'check', '--ssh-user', 'u')
        self.assertEqual((args.redis_cli, args.dir), ('/a', 'd1'))          # not reset by the step's own default
        args = self.parse('--redis-cli', '/a', 'check', '--ssh-user', 'u', '--redis-cli', '/b')
        self.assertEqual(args.redis_cli, '/b')                              # the later one wins
        for step in ('discover --seed h:1', 'renames', 'generate --ssh-user u', 'check --ssh-user u', 'plan',
                     'apply --ssh-user u'):
            self.assertEqual(self.parse(*step.split(), '--dir', 'x').dir, 'x', step)


class FindingNames(unittest.TestCase):
    MULTI = """redisParameters = '''
daemonize yes
rename-command FLUSHALL "aO**3p**qw"
rename-command FLUSHDB  "qw**f0**tU"
'''
"""
    ONELINE = ("redisParameters = '\\ndaemonize yes\\nrename-command FLUSHALL \"x737a5b1d3521068f\"\\n"
               "rename-command FLUSHDB \"xf4cf1528485a2909\"\\n'   # REVIEW\n")

    def test_names_are_read_from_either_layout_of_pareConfig(self):
        found = rec.candidate_renames([('pareConfig.py', self.ONELINE), ('pareConfig.py.bak', self.MULTI),
                                       ('pareConfig.py.default', self.MULTI)])
        self.assertEqual(found['FLUSHALL'], [('x737a5b1d3521068f', 'pareConfig.py'), ('aO**3p**qw', 'pareConfig.py.bak')])
        self.assertEqual([n for n, _ in found['FLUSHDB']], ['xf4cf1528485a2909', 'qw**f0**tU'])    # duplicates once
        self.assertEqual(rec.candidate_renames([('x', 'rename-command FLUSHALL "a\\"b"\nrename-command X "ok"')])['X'],
                         [('ok', 'x')])
        self.assertEqual(rec.candidate_renames([('x', 'rename-command DEBUG ""')]), {'DEBUG': [('', 'x')]})   # disabled
        self.assertEqual(rec.candidate_renames([('x', 'nothing here')]), {})

    def run_renames(self, sources, working):
        """cmd_renames against a fake cluster where FLUSHALL answers to 'aO**3p**qw' only."""
        import argparse
        import contextlib
        import io
        import shutil
        import tempfile
        cli = CommandLine.cli
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory, True)
        saved = (rec.load_discovery, rec.detect_renames, rec.verify_supplied, cli.get_password, cli.config_sources)
        calls = []
        rec.load_discovery = lambda d: {'nodes': [node(1, '10.0.0.1', 7001), node(2, '10.0.0.2', 7001)]}
        rec.detect_renames = lambda *a: {c: {'missing': ['a', 'b'] if c in ('FLUSHALL', 'FLUSHDB') else [], 'present': []}
                                         for c in rec.PROBED}
        def verify(discovery, names, *args):
            calls.append(names)
            return [] if not names or names in [{c: n} for c, n in working] else [f'{c}={n} on h:1' for c, n in names.items()]
        rec.verify_supplied = verify
        cli.get_password = lambda: 'pw'
        cli.config_sources = lambda: sources
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                status = cli.cmd_renames(argparse.Namespace(dir=directory, redis_cli='rc', rename=None))
        finally:
            rec.load_discovery, rec.detect_renames, rec.verify_supplied, cli.get_password, cli.config_sources = saved
        return status, out.getvalue(), rec.load_renames(directory)

    def test_the_names_in_your_files_are_found_and_verified_instead_of_proposing_random_ones(self):
        # pareConfig.py has random names (a generated file was copied over it): they do not verify, the default does
        sources = [('pareConfig.py', self.ONELINE), ('pareConfig.py.default', self.MULTI)]
        status, text, saved = self.run_renames(sources, [('FLUSHALL', 'aO**3p**qw'), ('FLUSHDB', 'qw**f0**tU')])
        self.assertEqual(status, 0)
        self.assertEqual(saved['FLUSHALL'], {'name': 'aO**3p**qw', 'live': True})
        self.assertEqual(saved['FLUSHDB'], {'name': 'qw**f0**tU', 'live': True})
        self.assertIn('found in pareConfig.py.default and verified on every node: in use', text)
        self.assertNotIn('NEW name was proposed', text)
        self.assertNotIn('Proposed names are NEW', text)

    def test_a_proposal_is_made_only_when_nothing_found_verifies(self):
        status, text, saved = self.run_renames([('pareConfig.py', self.ONELINE)], [])
        self.assertEqual(status, 0)
        self.assertFalse(saved['FLUSHALL']['live'])
        self.assertIn('NEW name was proposed', text)

    def test_only_a_name_that_every_node_answers_to_is_used(self):
        # one command found, the other not
        status, text, saved = self.run_renames([('pareConfig.py.default', self.MULTI)], [('FLUSHALL', 'aO**3p**qw')])
        self.assertTrue(saved['FLUSHALL']['live'])
        self.assertFalse(saved['FLUSHDB']['live'])


class UpdaterModes(unittest.TestCase):
    def test_the_updater_makes_the_scripts_you_run_directly_executable(self):
        import shutil
        import tempfile
        import updater
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        for name in ('run.sh', 'pare-recover.py', 'updater.py'):                    # a zip from GitHub has no exec bits
            with open(os.path.join(root, name), 'w') as f:
                f.write('x')
            os.chmod(os.path.join(root, name), 0o644)
        updater.ParedicmaUpdater(root).ensure_scripts_executable()
        self.assertTrue(os.access(os.path.join(root, 'run.sh'), os.X_OK))
        self.assertTrue(os.access(os.path.join(root, 'pare-recover.py'), os.X_OK))
        self.assertFalse(os.access(os.path.join(root, 'updater.py'), os.X_OK))      # run as python3 updater.py

    def test_pare_recover_is_executable_in_the_repository(self):
        import subprocess
        out = subprocess.run(['git', 'ls-files', '-s', 'pare-recover.py'], cwd=os.path.join(os.path.dirname(__file__), '..'),
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertTrue(out.startswith('100755'), out)


class OneProbePerServer(unittest.TestCase):
    def test_a_server_that_cannot_be_reached_is_tried_once_not_once_per_node(self):
        nodes = [node(i, '192.0.2.7', 7000 + i) for i in range(1, 7)]
        calls = []
        runner = rec.Runner('alper')

        def refuse(host, script, **kwargs):
            calls.append(host)
            return 255, 'alper@192.0.2.7: Permission denied (publickey).'
        runner.run = refuse
        report = rec.check_all(discovery(*nodes), runner)
        self.assertEqual(calls, ['192.0.2.7'])                       # one login attempt for six nodes
        self.assertEqual(len(report), 6)
        self.assertTrue(all(r == [('ssh', 'fail', 'alper@192.0.2.7: Permission denied (publickey).')] for r in report.values()))
        self.assertTrue(rec.check_failed(report))


class PlanAndApply(unittest.TestCase):
    TEXT = """#######This config file was generated by paredicma#######
bind 10.0.0.1
port 7001
dir "/data/demo/"
logfile "/data/demo/log/redisN1_P7001.log"
dbfilename  "dumpN1_P7001.rdb"
save 3600 1000
save 1800 10000
appendonly yes
appendfilename  "appendonlyN1_P7001.aof"
appendfsync everysec
cluster-enabled yes
cluster-node-timeout 5000
maxmemory 50mb
requirepass "secret"
masterauth "secret"
rename-command FLUSHALL "xyz"
daemonize yes
"""
    LIVE = {'bind': '10.0.0.1', 'port': '7001', 'dir': '/data/demo', 'logfile': '/data/demo/log/redisN1_P7001.log',
            'dbfilename': 'dumpN1_P7001.rdb', 'save': '3600 1000 1800 10000', 'appendonly': 'yes',
            'appendfilename': 'appendonlyN1_P7001.aof', 'appendfsync': 'everysec', 'cluster-enabled': 'yes',
            'cluster-node-timeout': '5000', 'maxmemory': '52428800', 'requirepass': 'secret', 'masterauth': 'secret'}

    def test_parse_conf(self):
        values, renames = rec.parse_conf(self.TEXT)
        self.assertEqual(values['dir'], '/data/demo/')
        self.assertEqual(values['save'], '3600 1000 1800 10000')
        self.assertEqual(values['dbfilename'], 'dumpN1_P7001.rdb')
        self.assertEqual(renames, ['rename-command FLUSHALL "xyz"'])

    def test_identical_settings_in_other_spellings_match(self):
        self.assertEqual(rec.compare_with_live(self.TEXT, self.LIVE), [])         # 50mb == 52428800, dir slash, save pairs

    def test_a_different_data_file_name_or_limit_is_reported(self):
        live = dict(self.LIVE, dbfilename='dump.rdb', maxmemory='1073741824', appendfilename='other.aof')
        keys = [k for k, _, _ in rec.compare_with_live(self.TEXT, live)]
        self.assertEqual(sorted(keys), ['appendfilename', 'dbfilename', 'maxmemory'])

    def test_a_different_password_is_reported_but_never_shown(self):
        diffs = rec.compare_with_live(self.TEXT, dict(self.LIVE, requirepass='other', masterauth='other'))
        self.assertEqual(sorted(k for k, _, _ in diffs), ['masterauth', 'requirepass'])
        self.assertNotIn('secret', repr(diffs))
        self.assertNotIn('other', repr(diffs))

    def test_a_custom_data_setting_the_template_does_not_write_is_caught(self):
        # Redis 8.4.8: a node with appenddirname "aofdata" restarted with a config that says nothing loads 0 keys
        live = dict(self.LIVE, appenddirname='aofdata')
        self.assertEqual(rec.compare_with_live(self.TEXT, live), [('appenddirname', '(not set: default appendonlydir)', 'aofdata')])
        self.assertEqual(rec.compare_with_live(self.TEXT, dict(self.LIVE, appenddirname='appendonlydir')), [])
        self.assertEqual(rec.compare_with_live(self.TEXT, self.LIVE), [])          # an older Redis has no such setting
        fixed = self.TEXT + 'appenddirname "aofdata"\n'                          # the user adds it to redisParameters
        self.assertEqual(rec.compare_with_live(fixed, live), [])

    def test_aof_switched_on_in_redis_but_not_in_the_config(self):
        text = self.TEXT.replace('appendonly yes\n', '')
        self.assertEqual([k for k, _, _ in rec.compare_with_live(text, self.LIVE)], ['appendonly'])

    def test_a_dir_spelled_through_a_symlink_is_the_same_directory(self):
        diffs = [('dir', '/data/demo/', '/mnt/disk1/data/demo'), ('maxmemory', '50mb', '62914560')]
        resolver = lambda host, path: {'/data/demo/': '/mnt/disk1/data/demo'}.get(path)
        kept = rec._forgive_symlinked_dir(diffs, 'h', resolver)
        self.assertEqual([k for k, _, _ in kept], ['maxmemory'])                    # only dir is forgiven
        other = rec._forgive_symlinked_dir(diffs, 'h', lambda h, p: '/somewhere/else')
        self.assertEqual([k for k, _, _ in other], ['dir', 'maxmemory'])             # a really different dir stays
        self.assertEqual(rec._forgive_symlinked_dir(diffs, 'h', lambda h, p: None), diffs)    # cannot resolve: stays
        self.assertEqual(rec._forgive_symlinked_dir(diffs, 'h', None), diffs)         # no server access: stays

    def test_the_server_resolves_a_real_path(self):
        import shutil
        import tempfile
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(f'{root}/real/data')
        os.symlink(f'{root}/real', f'{root}/link')
        resolve = rec.resolver(rec.Runner('x'))
        self.assertEqual(resolve('127.0.0.1', f'{root}/link/data/'), f'{root}/real/data')
        self.assertIsNone(resolve('127.0.0.1', f'{root}/nothing/here'))
        with self.assertRaises(rec.RecoverError):
            resolve('127.0.0.1', '/data/x"; id; "')

    def test_node_list_must_match_the_cluster(self):
        d = discovery(node(1, '10.0.0.1', 7001), node(2, '10.0.0.2', 7001))
        matched, problems = rec.expected_nodes([('10.0.0.1', '7001', '50mb', True), ('10.0.0.2', '7001', '50mb', True)], d)
        self.assertEqual((len(matched), problems), (2, []))
        _, problems = rec.expected_nodes([('10.0.0.2', '7001', '50mb', True), ('10.0.0.1', '7001', '50mb', True)], d)
        self.assertEqual(len(problems), 2)                                        # numbers swapped
        _, problems = rec.expected_nodes([('10.0.0.1', '7001', '50mb', True)], d)
        self.assertIn('does not', problems[0])
        _, problems = rec.expected_nodes([('10.0.0.1', '7001', '50mb', True), ('10.0.0.9', '7001', '50mb', True)], d)
        self.assertEqual(len(problems), 2)

    def test_install_script_is_validated(self):
        with self.assertRaises(rec.RecoverError):
            rec.write_script('/data/conf/node1/x.conf', '2026; id')
        with self.assertRaises(rec.RecoverError):
            rec.write_script('/data/conf/x"; id; "', '20261213101010')

    def test_a_correct_config_is_left_alone(self):
        import tempfile
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, root, True)
        n = node(1, '127.0.0.1', 7001, **{'cluster-config-file': f'{root}/conf/node1/node1_P7001.conf', 'dir': root + '/data'})
        n['info']['config_file'] = f'{root}/conf/node1/redisN1_P7001.conf'
        n['info']['executable'] = '/x/redis-7.4.2/src/redis-server'
        item = {'node': n, 'text': self.TEXT}
        runner = rec.Runner('x')
        calls = []
        saved = rec.redis_query
        rec.redis_query = lambda *a, **k: calls.append(a[2]) or (0, 'OK')
        try:
            first = rec.apply_node(item, runner, 'pw', 'redis-cli', '20261213101010')
            self.assertEqual(dict((s, d) for s, _, d in first)['nodes.conf'], 'recreated (CLUSTER SAVECONFIG)')
            path = f'{root}/conf/node1/redisN1_P7001.conf'
            with open(f'{root}/conf/node1/node1_P7001.conf', 'w') as f:                  # nodes.conf exists now
                f.write('cluster state')
            os.chmod(path, 0o644)                                                         # right content, wrong mode
            before = os.stat(path).st_mtime_ns
            calls.clear()
            second = rec.apply_node(item, runner, 'pw', 'redis-cli', '20261213101011')
        finally:
            rec.redis_query = saved
        steps = {s: d for s, _, d in second}
        self.assertEqual(steps['config'], 'already correct')
        self.assertEqual(steps['nodes.conf'], 'already present')
        self.assertNotIn('backup', steps)                                                 # no .bak noise
        self.assertEqual(calls, [])                                                       # CLUSTER SAVECONFIG not sent
        self.assertEqual(os.stat(path).st_mtime_ns, before)                               # the file was not rewritten
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), '0o600')                     # but the mode was fixed
        self.assertEqual([f for f in os.listdir(f'{root}/conf/node1') if '.bak.' in f], [])
        os.remove(f'{root}/conf/node1/node1_P7001.conf')                                  # nodes.conf lost: recreated
        calls.clear()
        rec.redis_query = lambda *a, **k: calls.append(a[2]) or (0, 'OK')
        try:
            third = rec.apply_node(item, runner, 'pw', 'redis-cli', '20261213101012')
        finally:
            rec.redis_query = saved
        self.assertEqual(dict((s, d) for s, _, d in third)['config'], 'already correct')
        self.assertEqual(calls, [['CLUSTER', 'SAVECONFIG']])

    def test_install_script_arguments_are_validated(self):
        with self.assertRaises(rec.RecoverError):
            rec.write_script('/data/conf/node1/x.conf', '20261213101010', 'not-a-checksum')
        with self.assertRaises(rec.RecoverError):
            rec.write_script('/data/conf/node1/x.conf', '20261213101010', 'a' * 64, '/data/x"; id; "')

    def test_apply_node_installs_backs_up_and_checks_the_result(self):
        import hashlib
        import tempfile
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, root, True)
        n = node(1, '127.0.0.1', 7001, **{'cluster-config-file': f'{root}/conf/node1/node1_P7001.conf', 'dir': root + '/data'})
        n['info']['config_file'] = f'{root}/conf/node1/redisN1_P7001.conf'
        n['info']['executable'] = '/x/redis-7.4.2/src/redis-server'
        item = {'node': n, 'text': self.TEXT}
        runner = rec.Runner('x')
        saved = rec.redis_query
        rec.redis_query = lambda *a, **k: (0, 'OK')
        try:
            first = rec.apply_node(item, runner, 'pw', 'redis-cli', '20261213101010')
            self.assertEqual([(s, st) for s, st, _ in first], [('config', 'ok'), ('mode', 'ok'), ('nodes.conf', 'ok')])
            path = f'{root}/conf/node1/redisN1_P7001.conf'
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), '0o600')
            with open(path) as f:
                self.assertEqual(hashlib.sha256(f.read().encode()).hexdigest(), hashlib.sha256((self.TEXT + '\n').encode()).hexdigest())
            second = rec.apply_node(dict(item, text=self.TEXT + '# changed\n'), runner, 'pw', 'redis-cli', '20261213101011')
            self.assertEqual(second[0][0], 'backup')                              # the existing file was kept
            self.assertTrue(os.path.exists(path + '.bak.20261213101011'))
            with open(path + '.bak.20261213101011') as f:
                self.assertEqual(f.read(), self.TEXT + '\n')
            self.assertFalse(os.path.exists(path + '.tmp'))
        finally:
            rec.redis_query = saved


class Analysis(unittest.TestCase):
    def test_standard_layout_ok(self):
        problems, warnings = rec.analyse(discovery(node(1, '10.0.0.1', 7001), node(2, '10.0.0.2', 7001)))
        self.assertEqual((problems, warnings), ([], []))

    def test_a_custom_aof_directory_is_warned_about_early(self):
        problems, warnings = rec.analyse(discovery(node(1, '10.0.0.1', 7001, appenddirname='aofdata')))
        self.assertEqual(problems, [])
        self.assertIn('appenddirname aofdata', warnings[0])
        self.assertEqual(rec.analyse(discovery(node(1, '10.0.0.1', 7001, appenddirname='appendonlydir')))[1], [])

    def test_other_layout_is_a_problem(self):
        n = node(1, '10.0.0.1', 7001)
        n['number'] = None
        n['info']['config_file'] = '/etc/redis/7001.conf'
        problems, _ = rec.analyse(discovery(n))
        self.assertIn('/etc/redis/7001.conf', problems[0])

    def test_unreadable_node_and_gap(self):
        bad = {'host': '10.0.0.3', 'port': '7001', 'error': 'NOAUTH', 'number': None}
        self.assertIn('cannot be read', rec.analyse(discovery(node(1, '10.0.0.1', 7001), bad))[0][0])
        _, warnings = rec.analyse(discovery(node(1, '10.0.0.1', 7001), node(3, '10.0.0.2', 7001)))
        self.assertIn('inactive', warnings[0])

    def test_duplicate_numbers(self):
        problems, _ = rec.analyse(discovery(node(1, '10.0.0.1', 7001), node(1, '10.0.0.2', 7001)))
        self.assertIn('same node number', problems[0])


class Generate(unittest.TestCase):
    def setUp(self):
        self.d = discovery(node(2, '10.0.0.2', 7001), node(1, '10.0.0.1', 7001))

    def test_settings_come_from_the_live_nodes(self):
        s = rec.derive_settings(self.d, 'alper', 'secret', manager_ip='10.0.0.9')
        self.assertEqual(s['projectName'], 'demo')
        self.assertEqual(s['redisVersion'], '7.4.2')
        self.assertEqual(s['redisDataDir'], '/data/alper/projects/demo/')
        self.assertEqual(s['redisConfigDir'], '/data/alper/projects/demo/conf/')
        self.assertEqual(s['redisLogDir'], '/data/alper/projects/demo/log/')
        self.assertEqual(s['redisBinaryDir'], '/data/alper/.reBin/redis-7.4.2/')
        self.assertEqual(s['redisBinaryBase'], '/data/alper/.reBin/')
        self.assertEqual(s['pidFileDir'], '/var/run/')
        self.assertEqual(s['rdbValue'], 'save 3600 1000\nsave 1800 10000')
        self.assertEqual((s['rdb'], s['aof'], s['redisCluster'], s['maxMemory']), ('on', 'on', 'on', 'on'))
        self.assertEqual(s['clusterNodeTimeout'], 'cluster-node-timeout 5000')
        self.assertEqual(s['clusterParameters'], 'cluster-replica-validity-factor 0\ncluster-migration-barrier 1')
        # sorted by node number
        self.assertEqual([e[0][0] for e in s['pareNodes']], ['10.0.0.1', '10.0.0.2'])
        self.assertEqual(s['pareNodes'][0], [['10.0.0.1'], ['7001'], [''], ['50mb'], True])

    def test_rendered_files_are_valid_python_with_the_same_values(self):
        s = rec.derive_settings(self.d, 'alper', 'secret', manager_ip='10.0.0.9')
        text =rec.render_pare_config(s, '# ─── AI Configuration ───\naiProvider = "ollama"\n')
        tree = ast.parse(text.replace('from pareNodeList import *', ''))
        values = {t.targets[0].id: ast.literal_eval(t.value) for t in tree.body
                  if isinstance(t, ast.Assign) and isinstance(t.targets[0], ast.Name) and isinstance(t.value, (ast.Constant,))}
        self.assertEqual(values['redisPwd'], 'secret')
        self.assertEqual(values['redisVersion'], '7.4.2')
        self.assertIn('aiProvider = "ollama"', text)
        nodes_ns = {}
        exec(rec.render_node_list(s['pareNodes']), nodes_ns)
        self.assertEqual(nodes_ns['pareNodes'], s['pareNodes'])

    def test_dir_is_the_real_path_and_the_rest_keeps_its_configured_spelling(self):
        # /data is a symlink to /mnt/disk1/data: Redis reports dir resolved, cluster-config-file as configured
        n = node(1, '10.0.0.1', 7001, dir='/mnt/disk1/data/alper/projects/demo')
        n['info']['config_file'] = '/mnt/disk1/data/alper/projects/demo/conf/node1/redisN1_P7001.conf'
        s = rec.derive_settings(discovery(n), 'alper', '')
        self.assertEqual(s['redisDataDir'], '/mnt/disk1/data/alper/projects/demo/')
        self.assertEqual(s['redisConfigDir'], '/data/alper/projects/demo/conf/')
        self.assertEqual(s['redisLogDir'], '/data/alper/projects/demo/log/')
        text = 'dir "%s"\n' % s['redisDataDir']
        self.assertEqual(rec.compare_with_live(text, {'dir': n['config']['dir']}), [])      # so plan matches exactly

    def test_gap_becomes_inactive_placeholder(self):
        s = rec.derive_settings(discovery(node(1, '10.0.0.1', 7001), node(3, '10.0.0.2', 7001)), 'alper', '')
        self.assertEqual(len(s['pareNodes']), 3)
        self.assertFalse(s['pareNodes'][1][4])
        self.assertEqual(s['redisPwdAuthentication'], 'off')

    def test_hostile_values_cannot_reach_the_generated_source(self):
        for key, value in (('dir', "/x'\nimport os; os.system('id')#"), ('logfile', '/x" ; rm -rf /'),
                           ('cluster-node-timeout', '5000\nshutdown')):
            with self.assertRaises(rec.RecoverError, msg=key):
                rec.derive_settings(discovery(node(1, '10.0.0.1', 7001, **{key: value})), 'alper', '')
        with self.assertRaises(rec.RecoverError):
            rec.derive_settings(self.d, 'alper', 'pa"ss')

    def test_ssh_user_is_validated(self):
        with self.assertRaises(rec.sec.InputError):
            rec.derive_settings(self.d, 'alper; id', '')

    def test_unreadable_nodes_block_generation(self):
        bad = {'host': '10.0.0.3', 'port': '7001', 'error': 'x', 'number': None}
        with self.assertRaises(rec.RecoverError):
            rec.derive_settings(discovery(node(1, '10.0.0.1', 7001), bad), 'alper', '')


if __name__ == '__main__':
    unittest.main()
