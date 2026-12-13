"""
Records the shell commands the app would run for a fixed set of scenarios (fake runners, benign values).

    GOLDEN_ROOT=<dir with the code> python tests/golden_commands.py dump out.json

tests/test_golden_commands.py compares the recorded commands with tests/golden_commands.json, which was recorded from
the code before the shell hardening. For ordinary values the commands have to stay equivalent.
"""
import builtins
import json
import os
import subprocess
import sys

ROOT = os.environ.get('GOLDEN_ROOT') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import pareFunc as pf          # noqa: E402
import pareFuncWeb as pw       # noqa: E402

LOCAL, REMOTE = '10.9.0.1', '10.9.0.2'
NODE_ID = '07c37dfeb235213a872192d90877d0cd55635b97'
REC = []


PAYLOAD = ';touch /tmp/PWN_golden'
HOSTILE_PID = [False]


def canned(cmd):
    text = cmd if isinstance(cmd, str) else ' '.join(map(str, cmd))
    if HOSTILE_PID[0] and ('process_id' in text or text.split()[-2:] == ['info', 'server']) and 'ps -ef' not in text:
        return 'process_id:99999999' + PAYLOAD
    if 'ps -ef' in text:
        return ''
    words = text.split()
    if 'process_id' in text or (words[-2:] == ['info', 'server'] and 'ps' not in words[:1]):
        return 'process_id:99999999\nredis_version:8.0.2'
    if 'grep myself' in text or 'CLUSTER NODES' in text.upper():
        return NODE_ID + ' 10.9.0.1:7001@17001 myself,master - 0 0 1 connected 0-5460'
    return 'PONG\nyesThereIs\nEXISTS\nrole:master\nconnected_slaves:1\nredis_version:8.0.2\nOK\n[OK] All 16384 slots covered.\nHint: It is a good idea to run \'make test\''


def fake_gso(cmd, *a, **k):
    REC.append(cmd if isinstance(cmd, str) else list(cmd))
    return 0, canned(cmd)


def fake_system(cmd, *a, **k):
    REC.append(cmd)
    return 0


class Done:
    returncode = 0
    stderr = ''

    def __init__(self, stdout):
        self.stdout = stdout


def fake_run(cmd, *a, **k):
    REC.append(cmd if isinstance(cmd, str) else list(cmd))
    return Done(canned(cmd))


def fake_call(cmd, *a, **k):
    REC.append(cmd if isinstance(cmd, str) else list(cmd))
    return 0


def fake_check_output(cmd, *a, **k):
    REC.append(cmd if isinstance(cmd, str) else list(cmd))
    return canned(cmd).encode()


def setall(name, value):
    for mod in (pf, pw):
        setattr(mod, name, value)


def configure(password):
    nodes = [[[LOCAL], ['7001'], ['1'], ['1gb'], True], [[REMOTE], ['7002'], ['2'], ['1gb'], True]]
    for name, value in dict(
            pareNodes=nodes, pareOSUser='redisuser', pareTmpDir='/tmp/pt/', redisBinaryDir='/opt/redis/',
            redisBinaryBase='/opt/rbase/', redisConfigDir='/opt/conf/', redisDataDir='/opt/data/',
            redisLogDir='/opt/log/', redisVersion='8.0.2', redisPwd='secret123', redisPwdAuthentication=password,
            pareLogFile='/tmp/pare_golden.log').items():
        setall(name, value)
    setall('is_local_server', lambda ip: ip == LOCAL)
    setall('sleep', lambda *a, **k: None)
    setall('logWrite', lambda *a, **k: None)
    setall('fileClearWrite', lambda *a, **k: True)
    setall('fileAppendWrite', lambda *a, **k: None)
    setall('pingServer', lambda ip: True)
    setall('pingredisNode', lambda ip, port: True)
    setall('makeDir', lambda d: True)
    setall('findRedisTarball', lambda name: '/opt/rbase/tarballs/redis-8.0.2.tar.gz')
    setall('check_redis_build_requirements', lambda *a, **k: {'ok': True, 'missing_required': [], 'missing_optional': [], 'message': ''})
    setall('check_redis_module_requirements', lambda *a, **k: {'ok': True, 'message': ''})
    setall('check_redis_compile_requirements_remote', lambda *a, **k: {'ok': True, 'missing_required': [], 'missing_optional': [], 'message': ''})
    setall('redisBuildSucceeded', lambda *a, **k: True)
    setall('installedRedisServer', lambda version: '/opt/rbase/redis-%s/src/redis-server' % version)
    setall('slaveORMasterNode', lambda ip, port: 'S' if ip == REMOTE else 'M')


def down(fn):
    """Run fn while the nodes look stopped (startNode refuses to start a node that answers a ping)."""
    calls = {'n': 0}

    def ping(ip, port):
        calls['n'] += 1
        return calls['n'] > 1
    setall('pingredisNode', ping)
    try:
        return fn()
    finally:
        setall('pingredisNode', lambda ip, port: True)


def pinned(fn):
    """Run fn with CPU pinning (numactl) switched on."""
    setall('dedicateCore', True)
    try:
        return fn()
    finally:
        setall('dedicateCore', False)


def scenarios():
    S = {}
    S['clusterCheck'] = lambda: pf.clusterCheck(1)
    S['clusterFix'] = lambda: pf.clusterFix(1)
    S['showLog local'] = lambda: pf.showRedisLogFile(LOCAL, '1', '7001', '20')
    S['showLog remote'] = lambda: pf.showRedisLogFile(REMOTE, '2', '7002', '20')
    S['reshardSilent'] = lambda: pf.reshardClusterSilent(1, NODE_ID, NODE_ID, '100')
    S['reshard'] = lambda: pf.reshardCluster(1, NODE_ID, NODE_ID, '100')
    S['clusterInfo'] = lambda: pf.clusterInfo(LOCAL, '7001')
    S['slotInfo'] = lambda: pf.slotInfo(LOCAL, '7001')
    S['serverInfo local'] = lambda: pf.serverInfo(LOCAL)
    S['serverInfo remote'] = lambda: pf.serverInfo(REMOTE)
    S['migrate nopwd'] = lambda: pf.migrateDataFrom(LOCAL, '7001', REMOTE, '7002', '')
    S['migrate pwd'] = lambda: pf.migrateDataFrom(LOCAL, '7001', REMOTE, '7002', 'oldpass')
    S['makeCluster'] = lambda: pf.makeRedisCluster('10.9.0.1:7001 10.9.0.2:7002 10.9.0.1:7003', '1')
    S['makeCluster r0'] = lambda: pf.makeRedisCluster('10.9.0.1:7001 10.9.0.2:7002 10.9.0.1:7003', '0')
    S['addMaster'] = lambda: pf.addMasterNode('10.9.0.3', '7009')
    S['addSlave'] = lambda: pf.addSpecificSlaveNode('10.9.0.3', '7009', NODE_ID)
    S['delNode'] = lambda: pf.delPareNode(1)
    S['start local cores'] = lambda: down(lambda: pf.startNode(LOCAL, '1', '7001', '1,2', '8.0.2'))
    S['start local plain'] = lambda: down(lambda: pf.startNode(LOCAL, '1', '7001', '', '8.0.2'))
    S['start remote cores'] = lambda: down(lambda: pf.startNode(REMOTE, '2', '7002', '3', '8.0.2'))
    S['start local pinned'] = lambda: pinned(lambda: down(lambda: pf.startNode(LOCAL, '1', '7001', '1,2', '8.0.2')))
    S['start remote pinned'] = lambda: pinned(lambda: down(lambda: pf.startNode(REMOTE, '2', '7002', '3', '8.0.2')))
    S['start remote plain'] = lambda: down(lambda: pf.startNode(REMOTE, '2', '7002', '', '8.0.2'))
    S['kill local'] = lambda: pf.kill_node_non_interactive(LOCAL, '1', '7001')
    S['kill remote'] = lambda: pf.kill_node_non_interactive(REMOTE, '2', '7002')
    S['killNode local'] = lambda: pf.killNode(LOCAL, '1', '7001')
    S['killNode remote'] = lambda: pf.killNode(REMOTE, '2', '7002')
    S['sshAvailable'] = lambda: pf.is_ssh_available(REMOTE)
    S['platform remote'] = lambda: pf.serverPlatform(REMOTE)
    S['platform local'] = lambda: pf.serverPlatform(None)
    S['confMaker local'] = lambda: pf.redisConfMaker(LOCAL, '1', '7001', '1gb')
    S['confMaker remote'] = lambda: pf.redisConfMaker(REMOTE, '2', '7002', '1gb')
    S['dirMaker remote'] = lambda: pf.redisDirMaker(REMOTE, '2')
    S['copyBinary remote'] = lambda: pf.redisNewBinaryCopier(REMOTE, '8.0.2')
    S['copyBinary local'] = lambda: pf.redisBinaryCopier(LOCAL, '8.1.0')
    S['compileRemote'] = lambda: pf.compileRedisRemote(REMOTE, 'redis-8.0.2.tar.gz', '8.0.2', True)
    S['compileRemote plain'] = lambda: pf.compileRedisRemote(REMOTE, 'redis-8.0.2.tar.gz', '8.0.2', None)
    S['w getcmd local'] = lambda: pw.getcmdOutput_wv(LOCAL, 'free -g')
    S['w getcmd remote'] = lambda: pw.getcmdOutput_wv(REMOTE, 'numactl --hardware')
    S['w copy remote'] = lambda: pw.copy_redis_binary_remote_wv(REMOTE, '8.0.2', '/opt/rbase/redis-8.0.2/')
    S['w copy local'] = lambda: pw.copy_redis_binary_local_wv('8.0.2', '/opt/rbase/.build/redis-8.0.2/')
    S['w runs local'] = lambda: pw.redis_binary_runs_wv(LOCAL, '/opt/rbase/redis-8.0.2/src/redis-server', '8.0.2')
    S['w runs remote'] = lambda: pw.redis_binary_runs_wv(REMOTE, '/opt/rbase/redis-8.0.2/src/redis-server', '8.0.2')
    S['w compile remote'] = lambda: pw.compile_redis_remote_wv(REMOTE, 'redis-8.0.2.tar.gz', '8.0.2', True)
    S['w make cluster'] = lambda: pw.make_redis_cluster_wv('10.9.0.1:7001 10.9.0.2:7002 10.9.0.1:7003', '1', '8.0.2')
    S['w make cluster r0'] = lambda: pw.make_redis_cluster_wv('10.9.0.1:7001 10.9.0.2:7002 10.9.0.1:7003', '0', '8.0.2')
    S['w slotInfo'] = lambda: pw.slotInfo_wv(LOCAL, '7001')
    S['w restart slaves'] = lambda: pw.restartAllSlaves_wv(0, '8.0.2')
    S['w config'] = lambda: (pw.change_config_wv(LOCAL + ':7001', 'maxmemory', '1gb', True), pw.get_config_wv(LOCAL + ':7001', '*'),
                             pw.save_config_wv('all'), pw.execute_command_wv('SET a "b c"', False, 0, False),
                             pw.nodeInfo_wv(LOCAL + ':7001', 'memory'), pw.show_redis_log_wv(REMOTE + ':7002', 20))
    S['w verify master'] = lambda: pw.check_if_master(LOCAL, '7001')
    return S


def hostile_scenarios():
    P = PAYLOAD
    BAD_IP, BAD_PORT, BAD_ID = '10.9.0.9' + P, '7001' + P, NODE_ID + P
    S = {}
    S['showLog'] = lambda: (pf.showRedisLogFile(BAD_IP, '1', '7001', '20'), pf.showRedisLogFile(LOCAL, '1' + P, '7001' + P, '20' + P))
    S['reshard'] = lambda: (pf.reshardClusterSilent(1, BAD_ID, BAD_ID, '100' + P), pf.reshardCluster(1, BAD_ID, BAD_ID, '100' + P))
    S['makeCluster'] = lambda: (pf.makeRedisCluster('10.9.0.1:7001 10.9.0.2:7002' + P, '1' + P), pf.makeRedisCluster('10.9.0.1:7001' + P, '0'))
    S['addNode'] = lambda: (pf.addMasterNode(BAD_IP, BAD_PORT), pf.addSpecificSlaveNode(BAD_IP, BAD_PORT, BAD_ID), pf.addSpecificSlaveNode('10.9.0.3', '7009', BAD_ID))
    S['start'] = lambda: down(lambda: (pf.startNode(BAD_IP, '1' + P, '7001' + P, '1' + P, '8.0.2'), pf.startNode(LOCAL, '1' + P, '7001' + P, '1' + P, '8.0.2')))
    S['confMaker'] = lambda: (pf.redisConfMaker(BAD_IP, '1' + P, '7001' + P, '1gb' + P), pf.redisConfMaker(LOCAL, '1' + P, '7001' + P, '1gb' + P))
    S['migrate'] = lambda: pf.migrateDataFrom(LOCAL + P, '7001' + P, REMOTE + P, '7002' + P, 'pw' + P)
    S['dirs'] = lambda: (pf.makeRemoteDir('/opt/x' + P, REMOTE), pf.makeRemoteDir('/opt/x' + P, BAD_IP))
    S['compileRemote'] = lambda: (pf.compileRedisRemote(BAD_IP, 'redis-8.0.2.tar.gz', '8.0.2', True), pf.compileRedisRemote(REMOTE, 'redis-8.0.2.tar.gz', '8.0.2' + P, True))
    S['w copy'] = lambda: (pw.copy_redis_binary_remote_wv(BAD_IP, '8.0.2' + P, '/opt/x' + P), pw.copy_redis_binary_local_wv('8.0.2' + P, '/opt/x' + P),
                           pw.redis_binary_runs_wv(BAD_IP, '/opt/x' + P, '8.0.2'), pw.redis_binary_runs_wv(REMOTE, '/opt/x' + P, '8.0.2'))
    S['w compile'] = lambda: (pw.compile_redis_remote_wv(BAD_IP, 'redis-8.0.2.tar.gz', '8.0.2', True), pw.compile_redis_remote_wv(REMOTE, 'redis-8.0.2.tar.gz', '8.0.2' + P, True))
    S['w cluster'] = lambda: (pw.make_redis_cluster_wv('10.9.0.1:7001' + P, '1' + P, '8.0.2'), pw.make_redis_cluster_wv('10.9.0.1:7001' + P, '0', '8.0.2'))
    S['w config'] = lambda: (pw.change_config_wv(LOCAL + ':7001', 'maxmemory', '1gb' + P, True), pw.get_config_wv(LOCAL + ':7001', '*' + P),
                             pw.execute_command_wv('SET a b' + P + ' | touch /tmp/PWN_golden $(touch /tmp/PWN_golden)', False, 0, False))
    S['kill pid'] = lambda: (HOSTILE_PID.__setitem__(0, True), pf.kill_node_non_interactive(LOCAL, '1', '7001'),
                            pf.kill_node_non_interactive(REMOTE, '2', '7002'), pf.killNode(LOCAL, '1', '7001'), pf.killNode(REMOTE, '2', '7002'))
    return S


def collect_hostile():
    install()
    result = {}
    configure('on')
    for name, fn in hostile_scenarios().items():
        del REC[:]
        HOSTILE_PID[0] = False
        try:
            fn()
        except BaseException as e:
            REC.append('#ERROR ' + type(e).__name__ + ': ' + str(e)[:80])
        result[name] = list(REC)
    return result


def install():
    subprocess.getstatusoutput = fake_gso
    subprocess.run = fake_run
    subprocess.call = fake_call
    subprocess.check_output = fake_check_output
    os.system = fake_system
    builtins.input = lambda *a, **k: 'yes'
    os.makedirs = lambda *a, **k: None
    os.path.exists = lambda p: True
    os.path.isfile = lambda p: True


def collect():
    install()
    result = {}
    for password in ('off', 'on'):
        configure(password)
        for name, fn in scenarios().items():
            del REC[:]
            try:
                fn()
            except BaseException as e:      # keep the commands recorded up to the error
                REC.append('#ERROR ' + type(e).__name__ + ': ' + str(e)[:80])
            result[f'{name} [pwd {password}]'] = list(REC)
    return result


if __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == 'dump-hostile':
    with open(sys.argv[2], 'w') as f:
        json.dump(collect_hostile(), f, indent=1, sort_keys=True)

if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'dump':
        data = collect()
        with open(sys.argv[2], 'w') as f:
            json.dump(data, f, indent=1, sort_keys=True)
        print(sum(len(v) for v in data.values()), 'commands in', len(data), 'scenarios')
