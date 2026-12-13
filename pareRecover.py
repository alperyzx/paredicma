# !/usr/bin/python
"""
Recovery of a lost Paredicma configuration from running Redis nodes.

Used by pare-recover.py. It needs neither pareConfig.py nor pareNodeList.py (they may be lost), so it imports only
the standard library and pareSecurity. Everything read from a node is untrusted: it ends up in generated Python
source and in Redis config files, so each value is validated before it is used.

Phases implemented here: discover (read-only, over redis-cli) and generate (writes only into the staging directory).
"""
import json
import os
import re
import hashlib
import shlex
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import pareSecurity as sec

# CONFIG GET parameters kept in the discovery file. The authentication parameters (requirepass, masterauth, ...) are
# never stored: the password is only ever held in memory.
KEPT_PARAMS = (
    'dir', 'logfile', 'pidfile', 'unixsocket', 'bind', 'port', 'maxmemory', 'daemonize', 'dbfilename',
    'appendonly', 'appendfilename', 'appenddirname', 'appendfsync', 'save', 'cluster-enabled', 'cluster-config-file',
    'cluster-node-timeout', 'cluster-replica-validity-factor', 'cluster-slave-validity-factor',
    'cluster-migration-barrier', 'slowlog-log-slower-than', 'slowlog-max-len', 'latency-monitor-threshold',
)

# a path that is safe to write into a config file and into Python source
_SAFE_PATH = re.compile(r'/[A-Za-z0-9._/@+:=-]*')
_CONFIG_FILE = re.compile(r'(?P<confdir>/.*/)node(?P<n>[0-9]+)/redisN(?P=n)_P(?P<port>[0-9]+)\.conf')
_CLUSTER_FILE = re.compile(r'(?P<confdir>/.*/)node(?P<n>[0-9]+)/node(?P=n)_P(?P<port>[0-9]+)\.conf')
_BINARY =re.compile(r'(?P<dir>/.*/)src/redis-server')
_NUMBER = re.compile(r'[0-9]{1,15}')


class RecoverError(Exception):
    """A problem the user can fix; the message is shown as is."""


# ───────────────────────────── talking to redis ─────────────────────────────

# Commands this cluster really answers to under another name: standard name -> current name (set by the CLI from
# --rename and recovery/renames.json). redis_query uses them for the command word, so a renamed CONFIG still works.
COMMAND_NAMES = {}


def _translate(args):
    args = [str(a) for a in args]
    if args and COMMAND_NAMES.get(args[0].upper()):
        args[0] = COMMAND_NAMES[args[0].upper()]
    return args

def redis_query(host, port, args, password=None, redis_cli='redis-cli', timeout=10):
    """
    One redis-cli command, run as an argument list (no shell). The password goes in the REDISCLI_AUTH environment
    variable, so it never appears in the process list. Returns (status, output).
    """
    sec.valid_host(host)
    sec.valid_port(port)
    args = _translate(args)
    env = dict(os.environ)
    env.pop('REDISCLI_AUTH', None)
    if password:
        env['REDISCLI_AUTH'] = password
    argv = [redis_cli, '-h', host, '-p', str(port)] + [str(a) for a in args]
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                              timeout=timeout, env=env)
    except FileNotFoundError:
        raise RecoverError(f'redis-cli was not found ({redis_cli}). Install it or pass --redis-cli <path>.')
    except subprocess.TimeoutExpired:
        return 124, 'timed out'
    out = done.stdout or ''
    return done.returncode, out[:-1] if out.endswith('\n') else out


def _checked(status, output, what):
    """The output of a redis-cli command, or a RecoverError that names the node problem."""
    first = output.splitlines()[0] if output else ''
    if any(word in first for word in ('WRONGPASS', 'NOAUTH', 'AUTH failed', 'invalid password')):
        raise RecoverError(f'{what}: authentication failed (wrong or missing Redis password).')
    if 'unknown command' in first:
        raise RecoverError(f'{what}: {first}. A renamed command? Pass its name with --rename COMMAND=<name> '
                           '(see the "renames" step).')
    if status != 0 or not output or first.startswith(('ERR', '(error)')) or 'Could not connect' in first:
        raise RecoverError(f'{what}: {first or "no answer"}')
    return output


# ───────────────────────────────── parsers ──────────────────────────────────

def parse_cluster_nodes(text, seed_host=None):
    """
    CLUSTER NODES output -> list of dicts (id, host, port, cport, flags, master_id, link, slots).
    An empty address (the node that answered, on old Redis versions) is replaced with seed_host.
    """
    nodes = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 8:
            continue
        node_id, address, flags, master_id, _ping, _pong, _epoch, link = parts[:8]
        host_port = address.split(',')[0]                      # Redis 7 may add ',hostname'
        endpoint, _, cport = host_port.partition('@')
        host, _, port = endpoint.rpartition(':')
        flag_set = flags.split(',')
        if not host:
            host = seed_host or ''
        if port in ('', '0') or 'noaddr' in flag_set:
            raise RecoverError(f'Node {node_id[:8]} has no usable address in CLUSTER NODES (flags: {flags}).')
        nodes.append({
            'id': sec.valid_node_id(node_id),
            'host': sec.valid_host(host, 'node address'),
            'port': sec.valid_port(port, 'node port'),
            'cport': cport,
            'flags': flag_set,
            'master_id': '' if master_id == '-' else sec.valid_node_id(master_id),
            'link': link,
            'slots': parts[8:],
        })
    return nodes


def parse_info(text):
    """INFO output -> {key: value}."""
    info = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith('#') and ':' in line:
            key, _, value = line.partition(':')
            info[key] = value
    return info


def parse_config_get(text):
    """CONFIG GET output (alternating name and value lines, values may be empty) -> {name: value}."""
    lines = text.split('\n')
    if len(lines) % 2:
        raise RecoverError('Unexpected CONFIG GET output.')
    return {lines[i]: lines[i + 1] for i in range(0, len(lines), 2)}


def human_memory(value):
    """Bytes -> '512mb' style size (the form pareNodeList.py and redis.conf use)."""
    if not _NUMBER.fullmatch(str(value)):
        raise RecoverError('Invalid maxmemory value.')
    n = int(value)
    for unit, size in (('gb', 1 << 30), ('mb', 1 << 20), ('kb', 1 << 10)):
        if n and n % size == 0:
            return f'{n // size}{unit}'
    return str(n)


def _abs_path(value, what, base=None):
    """A safe absolute path (made absolute against base when relative), without a trailing check."""
    value = str(value)
    if base is not None and value and not value.startswith('/'):
        value = os.path.normpath(os.path.join(base, value))
    if not _SAFE_PATH.fullmatch(value):
        raise RecoverError(f'{what} is not a plain absolute path: {value!r}')
    return value


def _dir_of(path):
    return os.path.dirname(path).rstrip('/') + '/'


# ───────────────────────────────── discovery ────────────────────────────────

def _discover_node(node, password, redis_cli):
    """Ask one node about itself. Never raises: a node that cannot be read is reported as unreachable."""
    host, port = node['host'], node['port']
    try:
        info = parse_info(_checked(*redis_query(host, port, ['INFO'], password, redis_cli), f'{host}:{port} INFO'))
        raw = parse_config_get(_checked(*redis_query(host, port, ['CONFIG', 'GET', '*'], password, redis_cli),
                                        f'{host}:{port} CONFIG GET'))
    except RecoverError as e:
        node['error'] = str(e)
        return node
    config = {k: raw[k] for k in KEPT_PARAMS if k in raw}
    node['info'] = {k: info.get(k, '') for k in (
        'redis_version', 'executable', 'config_file', 'process_id', 'role', 'cluster_enabled', 'os', 'arch_bits',
        'rdb_last_save_time', 'rdb_last_bgsave_status', 'aof_enabled', 'aof_last_write_status',
        'aof_last_bgrewrite_status')}
    node['config'] = config
    return node


def discover(seed_host, seed_port, password, redis_cli='redis-cli'):
    """
    Read-only discovery: the seed node lists the cluster, then every node is asked for INFO and CONFIG GET.
    Returns a dict (JSON-serializable, no secrets).
    """
    seed_host, seed_port = sec.valid_host(seed_host), sec.valid_port(seed_port)
    text = _checked(*redis_query(seed_host, seed_port, ['CLUSTER', 'NODES'], password, redis_cli),
                    f'{seed_host}:{seed_port} CLUSTER NODES')
    nodes = parse_cluster_nodes(text, seed_host)
    if not nodes:
        raise RecoverError('The seed node returned no cluster nodes (is cluster mode on?).')
    with ThreadPoolExecutor(max_workers=min(8, len(nodes))) as pool:
        nodes = list(pool.map(lambda n: _discover_node(n, password, redis_cli), nodes))
    for node in nodes:
        node['number'] = None
        info, config = node.get('info'), node.get('config')
        if not info:
            continue
        match = _CONFIG_FILE.fullmatch(info.get('config_file', ''))
        if match and match.group('port') == node['port']:
            node['number'] = int(match.group('n'))
    return {'seed': f'{seed_host}:{seed_port}', 'nodes': nodes}


# ──────────────────────────────── analysis ──────────────────────────────────

def analyse(discovery):
    """
    Check what was discovered against the layout Paredicma uses. Returns (problems, warnings): problems stop
    'generate', warnings are shown.
    """
    problems, warnings = [], []
    nodes = discovery['nodes']
    for node in nodes:
        label = f"{node['host']}:{node['port']}"
        if node.get('error'):
            problems.append(f'{label} cannot be read: {node["error"]}')
        elif node['number'] is None:
            problems.append(
                f'{label}: config_file {node["info"].get("config_file") or "(none, started without a config file)"} '
                'does not follow <conf dir>/node<N>/redisN<N>_P<port>.conf')
    readable = [n for n in nodes if not n.get('error')]
    numbers = sorted(n['number'] for n in readable if n['number'] is not None)
    if len(set(numbers)) != len(numbers):
        problems.append('Two nodes claim the same node number: ' + ', '.join(str(n) for n in numbers))
    elif numbers and numbers != list(range(1, len(numbers) + 1)) and len(numbers) == len(readable):
        warnings.append('Node numbers are not 1..N without gaps (' + ', '.join(map(str, numbers)) +
                        '); the missing positions are written as inactive nodes in pareNodeList.py.')
    for node in readable:
        name = node['config'].get('appenddirname', DATA_DEFAULTS['appenddirname'])
        if name != DATA_DEFAULTS['appenddirname']:
            warnings.append(f'{node["host"]}:{node["port"]} keeps its AOF in "{name}", not "appendonlydir". The template does '
                            f'not write that: add the line  appenddirname {name}  to redisParameters in pareConfig.py.')
    for key, label in (('redis_version', 'Redis version'), ('executable', 'binary')):
        if len({n['info'].get(key) for n in readable}) > 1:
            warnings.append(f'The nodes run different {label}s (a rolling upgrade in progress?); the first node is used.')
    return problems, warnings


# ──────────────────────────────── generating ────────────────────────────────

def _first(readable, key, section='config', default=''):
    return readable[0][section].get(key, default)


def local_address_towards(host):
    """The local address used to reach host (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((host, 9))
            return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'


def derive_settings(discovery, ssh_user, password, project=None, manager_ip=None, web_port=8000, cpu_cores=None,
                    renames=None):
    """Everything pareConfig.py needs, as an ordered dict, from the live nodes. Raises RecoverError on bad data."""
    problems, _ = analyse(discovery)
    if problems:
        raise RecoverError('Cannot generate yet:\n  - ' + '\n  - '.join(problems))
    readable = sorted(discovery['nodes'], key=lambda n: n['number'])
    first = readable[0]
    cfg, info = first['config'], first['info']

    # 'dir' is what the node really uses: Redis reports it with symlinks resolved (a linked /data shows as its target),
    # so it is written as is and plan can compare it exactly. cluster-config-file, logfile and pidfile are reported
    # as configured, and keep their spelling.
    cluster_file = _CLUSTER_FILE.fullmatch(cfg.get('cluster-config-file', ''))
    conf_dir = (cluster_file or _CONFIG_FILE.fullmatch(info['config_file'])).group('confdir')
    data_dir = _abs_path(cfg['dir'], 'dir').rstrip('/') + '/'      # CONFIG GET dir has no trailing slash
    log_dir = _dir_of(_abs_path(cfg.get('logfile', ''), 'logfile', data_dir)) if cfg.get('logfile') else data_dir
    pid_dir = _dir_of(_abs_path(cfg.get('pidfile', ''), 'pidfile', data_dir)) if cfg.get('pidfile') else '/var/run/'
    sock_dir = _dir_of(_abs_path(cfg.get('unixsocket', ''), 'unixsocket', data_dir)) if cfg.get('unixsocket') else '/tmp/'
    binary = _BINARY.fullmatch(info.get('executable', ''))
    if not binary:
        raise RecoverError(f'The binary path {info.get("executable")!r} does not look like <base>/redis-X.Y.Z/src/redis-server.')
    binary_dir = _abs_path(binary.group('dir'), 'binary directory')
    version = sec.valid_version(info['redis_version'])
    if os.path.basename(binary_dir.rstrip('/')) != 'redis-' + version:
        raise RecoverError(f'The binary directory {binary_dir} is not named redis-{version}.')
    binary_base = _dir_of(binary_dir.rstrip('/'))

    project = project or (re.fullmatch(r'/data/[^/]+/projects/([^/]+)/', data_dir) or [None, None])[1] \
        or os.path.basename(data_dir.rstrip('/')) or 'recovered'
    project = re.sub(r'[^A-Za-z0-9_.-]', '_', project)

    save = cfg.get('save', '').split()
    rdb_value = '\n'.join(f'save {save[i]} {save[i + 1]}' for i in range(0, len(save) - 1, 2))
    memories = [n['config'].get('maxmemory', '0') for n in readable]
    if password and ('"' in password or '\\' in password):
        raise RecoverError('The password contains " or \\ which the generated redis.conf cannot hold; use another one.')
    for name in ('cluster-node-timeout', 'cluster-migration-barrier', 'slowlog-log-slower-than', 'slowlog-max-len',
                 'latency-monitor-threshold'):
        if name in cfg and not _NUMBER.fullmatch(cfg[name]):
            raise RecoverError(f'Unexpected value for {name}.')
    validity = next((n for n in ('cluster-replica-validity-factor', 'cluster-slave-validity-factor') if n in cfg), None)
    cluster_params = []
    if validity:
        cluster_params.append(f'cluster-replica-validity-factor {cfg[validity]}')
    if 'cluster-migration-barrier' in cfg:
        cluster_params.append(f'cluster-migration-barrier {cfg["cluster-migration-barrier"]}')
    extra = ['daemonize yes']
    for name in ('slowlog-log-slower-than', 'latency-monitor-threshold', 'slowlog-max-len'):
        if name in cfg:
            extra.append(f'{name} {cfg[name]}')
    for cmd, new_name in sorted((renames or {}).items()):
        extra.append(rename_line(cmd, new_name))

    return {
        'projectName': project, 'pareOSUser': sec.valid_config_name(ssh_user, 'ssh user'), 'pareWebPort': web_port,
        'redisVersion': version, 'redisTarFile': f'redis-{version}.tar.gz',
        'pareServerIp': manager_ip or local_address_towards(first['host']),
        'redisDataDir': data_dir, 'redisConfigDir': conf_dir, 'redisLogDir': log_dir,
        'redisBinaryDir': binary_dir, 'redisBinaryBase': binary_base,
        'dedicateCore': bool(cpu_cores), 'doCompile': True, 'doStartNodes': True,
        'unixSocketDir': sock_dir, 'pidFileDir': pid_dir,
        'rdb': 'on' if rdb_value else 'off', 'rdbValue': rdb_value,
        'aof': 'on' if cfg.get('appendonly') == 'yes' else 'off',
        'aofValue': f'appendfsync {cfg.get("appendfsync", "everysec")}',
        'redisCluster': 'on' if info.get('cluster_enabled') == '1' else 'off',
        'clusterNodeTimeout': f'cluster-node-timeout {cfg.get("cluster-node-timeout", "5000")}',
        'clusterParameters': '\n'.join(cluster_params),
        'maxMemory': 'on' if any(m != '0' for m in memories) else 'off',
        'redisPwdAuthentication': 'on' if password else 'off', 'redisPwd': password or '',
        'redisParameters': '\n' + '\n'.join(extra) + '\n',
        'pareNodes': node_list(readable, cpu_cores),
    }


def node_list(readable, cpu_cores=None):
    """pareNodes entries in node-number order; a gap in the numbers becomes an inactive placeholder."""
    by_number = {n['number']: n for n in readable}
    entries = []
    for number in range(1, max(by_number) + 1):
        node = by_number.get(number)
        if node is None:
            entries.append([['0.0.0.0'], ['1'], [''], ['0'], False])
            continue
        entries.append([[node['host']], [node['port']], [cpu_cores or ''],
                        [human_memory(node['config'].get('maxmemory', '0'))], True])
    return entries


_HEADER = '''# !/usr/bin/python
from pareNodeList import *

# Generated by pare-recover.py from the running nodes. Review it before use; lines marked REVIEW could not be discovered.
'''


def render_pare_config(settings, default_text=''):
    """pareConfig.py as text. The AI section is taken from pareConfig.py.default when it is given."""
    s = settings
    lines = [_HEADER.rstrip('\n'), '']
    for key in ('projectName', 'pareOSUser', 'pareWebPort', 'redisVersion', 'redisTarFile', 'pareServerIp'):
        note = '  # REVIEW: the manager host' if key == 'pareServerIp' else ''
        lines.append(f'{key} = {s[key]!r}{note}')
    lines += ['', '# discovered from the running nodes']
    for key in ('redisDataDir', 'redisConfigDir', 'redisLogDir', 'redisBinaryDir', 'redisBinaryBase'):
        lines.append(f'{key} = {s[key]!r}')
    lines.append(f"dedicateCore = {s['dedicateCore']!r}   # REVIEW: CPU pinning cannot be read from Redis; see pareNodeList.py")
    lines.append(f"doCompile = {s['doCompile']!r}")
    lines.append(f"doStartNodes = {s['doStartNodes']!r}")
    for key in ('unixSocketDir', 'pidFileDir'):
        lines.append(f'{key} = {s[key]!r}')
    lines += ['writePareLogFile = True', "pareLogFile = '' + projectName + '.log'", "pareTmpDir = 'temparedicma/'"]
    for key in ('rdb', 'rdbValue', 'aof', 'aofValue', 'redisCluster', 'clusterNodeTimeout', 'clusterParameters',
                'maxMemory', 'redisPwdAuthentication', 'redisPwd'):
        lines.append(f'{key} = {s[key]!r}')
    lines.append(f"redisParameters = {s['redisParameters']!r}   # REVIEW: rename-command lines cannot be read from Redis")
    marker = '# ─── AI Configuration'
    if marker in default_text:
        lines += ['', default_text[default_text.index(marker):].rstrip('\n').replace('\r', '')]
    return '\n'.join(lines) + '\n'


def render_node_list(entries):
    out = ['#!/usr/bin/python', '#  -*- coding: utf-8 -*-',
           "# pareNodes=[['node_ip'],['node_port'],['node_cpucore_id(s):semicoma-separate'],['max-memory'],[isActive]]",
           '# Generated by pare-recover.py (cpu cores are empty: they cannot be read from Redis)', 'pareNodes = []']
    for ip, port, cpu, mem, active in entries:
        out.append(f'pareNodes.append([{ip!r}, {port!r}, {cpu!r}, {mem!r}, {active!r}])')
    return '\n'.join(out) + '\n'


# ───────────────────────────────── files ────────────────────────────────────

def write_private(path, text):
    """Write a file readable only by the owner (it may hold the Redis password)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(text)
    os.chmod(path, 0o600)


def save_discovery(discovery, directory):
    os.makedirs(directory, mode=0o700, exist_ok=True)
    path = os.path.join(directory, 'discovery.json')
    write_private(path, json.dumps(discovery, indent=2) + '\n')
    return path


def load_discovery(directory):
    try:
        with open(os.path.join(directory, 'discovery.json')) as f:
            return json.load(f)
    except (OSError, ValueError):
        raise RecoverError(f'No usable {directory}/discovery.json: run "discover" first.')


# ───────────────────────────── running commands on a host ─────────────────────────────

class Runner:
    """
    Runs a shell script on a node's server: locally for this machine, over ssh for any other. The script is one
    string for the (remote or local) shell, so every value in it must be quoted with shlex.quote().
    """

    def __init__(self, ssh_user, local_hosts=()):
        self.ssh_user = sec.valid_config_name(ssh_user, 'ssh user')
        self.local_hosts = {'127.0.0.1', 'localhost', '::1'} | set(local_hosts)
        try:
            self.local_hosts |= set(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass

    def is_local(self, host):
        return host in self.local_hosts

    def argv(self, host, script):
        if self.is_local(host):
            return ['sh', '-c', script]
        # BatchMode: never ask for a password; accept-new: trust a host on first contact, refuse a changed key
        return ['ssh', '-o', 'LogLevel=ERROR', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'StrictHostKeyChecking=accept-new',
                f'{self.ssh_user}@{sec.valid_host(host)}', script]

    def run(self, host, script, input_text=None, timeout=60):
        try:
            # without input the command gets an empty stdin: ssh would otherwise read (and swallow) the terminal
            done = subprocess.run(self.argv(host, script), input=input_text,
                                  stdin=None if input_text is not None else subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, 'timed out'
        except OSError as e:
            return 127, f'could not start: {e.strerror}'
        out = done.stdout or ''
        return done.returncode, out[:-1] if out.endswith('\n') else out


# ───────────────────────────────── check (pre-flight) ─────────────────────────────────

_NAME = re.compile(r'[A-Za-z0-9._-]{1,200}')
_STATES = ('ok', 'warn', 'fail')


def node_paths(node):
    """The paths one node's recovery touches, as a dict. Raises RecoverError on anything unsafe or incomplete."""
    cfg, info = node['config'], node['info']
    cluster_file = _CLUSTER_FILE.fullmatch(cfg.get('cluster-config-file', ''))
    layout = cluster_file or _CONFIG_FILE.fullmatch(info.get('config_file', ''))
    if not layout or node.get('number') is None:
        raise RecoverError(f'{node["host"]}:{node["port"]}: not the standard layout.')
    data_dir = _abs_path(cfg['dir'], 'dir')
    names = {}
    for key in ('dbfilename', 'appendfilename', 'appenddirname'):
        value = cfg.get(key, '')
        if value and not _NAME.fullmatch(value):
            raise RecoverError(f'{node["host"]}:{node["port"]}: {key} is not a plain file name: {value!r}')
        names[key] = value
    paths = {
        'data': data_dir,
        'conf': layout.group('confdir') + f'node{node["number"]}',
        'log': _abs_path(os.path.dirname(_abs_path(cfg.get('logfile') or data_dir + '/x', 'logfile', data_dir)), 'log dir'),
        'pid': _abs_path(os.path.dirname(_abs_path(cfg.get('pidfile') or '/var/run/x', 'pidfile', data_dir)), 'pid dir'),
        'sock': _abs_path(os.path.dirname(_abs_path(cfg.get('unixsocket') or '/tmp/x', 'unixsocket', data_dir)), 'socket dir'),
        'binary': _abs_path(info['executable'], 'binary'),
        'confile': layout.group('confdir') + f'node{node["number"]}/redisN{node["number"]}_P{node["port"]}.conf',
        'clusterfile': _abs_path(cfg['cluster-config-file'], 'cluster-config-file', data_dir)
        if cfg.get('cluster-config-file') else '',
        'rdb': data_dir.rstrip('/') + '/' + names['dbfilename'] if names['dbfilename'] and cfg.get('save') else '',
        'aofdir': data_dir.rstrip('/') + '/' + (names['appenddirname'] or 'appendonlydir')
        if cfg.get('appendonly') == 'yes' else '',
        'manifest': '',
    }
    if paths['aofdir'] and names['appendfilename']:
        paths['manifest'] = paths['aofdir'] + '/' + names['appendfilename'] + '.manifest'
    return paths


_PREFIX = 'chk() { printf "%s|%s|%s\\n" "$1" "$2" "$3"; }\n'


def _dir_script(label, path, must_exist, bad='fail'):
    """bad is the state when the directory cannot be used: 'fail', 'warn', or 'ok' for a directory Redis does not need
    to run (the pid file and socket directories: Redis only logs a warning and runs without them)."""
    q = shlex.quote
    note = ' (harmless: Redis runs without it)' if bad == 'ok' else ''
    missing = 'chk %s %s "missing: $p%s"' % (q(label), bad, note) if must_exist else (
        'if [ -w "$par" ]; then chk %s ok "missing, will be created: $p"; else chk %s %s "missing and $par is not writable: $p%s"; fi'
        % (q(label), q(label), bad, note))
    return (f'p={q(path)}\nif [ -d "$p" ]; then if [ -w "$p" ]; then chk {q(label)} ok "$p"; '
            f'else chk {q(label)} {bad} "not writable: $p{note}"; fi\n'
            f'else par=$(dirname "$p"); while [ ! -d "$par" ] && [ "$par" != / ]; do par=$(dirname "$par"); done\n{missing}; fi\n')


def check_script(paths, pid):
    """The pre-flight shell script for one node. It only reads: it changes nothing."""
    q = shlex.quote
    s = _PREFIX
    s += 'chk ssh ok "logged in as $(id -un)"\n'
    if _NUMBER.fullmatch(str(pid or '')):
        s += (f'owner=$(ps -o uid= -p {pid} 2>/dev/null | tr -d " ")\n'
              f'if [ -z "$owner" ]; then chk process fail "process {pid} not found on this server"\n'
              f'elif [ "$owner" = "$(id -u)" ]; then chk process ok "pid {pid} runs as the ssh user"\n'
              f'else chk process fail "pid {pid} runs as uid $owner, the ssh user is uid $(id -u)"; fi\n')
    else:
        s += 'chk process fail "no process id"\n'
    s += _dir_script('dir.data', paths['data'], True)
    s += _dir_script('dir.conf', paths['conf'], False)
    s += _dir_script('dir.log', paths['log'], False)
    s += _dir_script('dir.pid', paths['pid'], False, bad='ok')
    s += _dir_script('dir.sock', paths['sock'], False, bad='ok')
    s += f'[ -x {q(paths["binary"])} ] && chk binary ok {q(paths["binary"])} || chk binary fail "not executable: {paths["binary"]}"\n'
    s += (f'c={q(paths["confile"])}\nif [ -e "$c" ]; then chk config ok "exists (left alone when identical, else backed up): $c"; '
          f'else chk config ok "missing, will be restored: $c"; fi\n')
    if paths['rdb']:
        s += (f'f={q(paths["rdb"])}\nif [ -r "$f" ] && [ -w "$f" ]; then chk data.rdb ok "$f ($(wc -c < "$f" | tr -d " ") bytes)"; '
              f'elif [ -e "$f" ]; then chk data.rdb fail "not readable/writable: $f"; '
              f'else chk data.rdb warn "not found (never saved?): $f"; fi\n')
    if paths['aofdir']:
        s += (f'a={q(paths["aofdir"])}\nif [ -d "$a" ] && [ -w "$a" ]; then chk data.aof ok "$a"; '
              f'elif [ -d "$a" ]; then chk data.aof fail "not writable: $a"; else chk data.aof fail "not found: $a"; fi\n')
        if paths['manifest']:
            s += (f'm={q(paths["manifest"])}\nif [ -r "$m" ]; then chk data.manifest ok "$m"; '
                  f'else chk data.manifest fail "not found: $m"; fi\n')
    used = ' '.join(q(p) for p in (paths['rdb'], paths['aofdir']) if p)
    # free space where the data really is: rdb/aof may be symlinks to another disk (the only way to move them,
    # Redis takes one dir); the smallest free space of all the places counts
    where = ' '.join(q(p) for p in (paths['data'], paths['rdb'], paths['aofdir']) if p)
    s += ('avail=""\nfor w in ' + where + '; do\n'
          '  real=$(readlink -f "$w" 2>/dev/null || echo "$w"); [ -d "$real" ] || real=$(dirname "$real")\n'
          '  a=$(df -Pk "$real" 2>/dev/null | tail -1 | awk \'{print $4}\')\n'
          '  if [ -n "$a" ] && { [ -z "$avail" ] || [ "$a" -lt "$avail" ]; }; then avail=$a; fi\n'
          'done\n'
          f'used=$(du -skL {used or "/dev/null"} 2>/dev/null | awk \'{{s+=$1}} END {{print s+0}}\')\n'
          'if [ -z "$avail" ]; then chk disk warn "cannot read free space"\n'
          'elif [ "$avail" -lt "$used" ]; then chk disk fail "free ${avail}KB < data ${used}KB"\n'
          'elif [ "$avail" -lt $((used * 2 + 102400)) ]; then chk disk warn "free ${avail}KB, data ${used}KB"\n'
          'else chk disk ok "free ${avail}KB, data ${used}KB"; fi\n')
    return s


def parse_check_output(output):
    """'name|state|detail' lines -> [(name, state, detail)]; anything else is ignored (ssh banners)."""
    results = []
    for line in output.splitlines():
        parts = line.split('|', 2)
        if len(parts) == 3 and parts[1] in _STATES:
            results.append(tuple(parts))
    return results


def check_node(node, runner):
    """Pre-flight for one node: [(name, state, detail)]. A server that cannot be reached is one failed 'ssh' check."""
    paths = node_paths(node)
    status, output = runner.run(node['host'], check_script(paths, node['info'].get('process_id')))
    results = parse_check_output(output)
    if not any(name == 'ssh' for name, _, _ in results):
        return [('ssh', 'fail', (output.splitlines() or ['no answer'])[0] if status else 'no answer')]
    return results


def refresh_process_ids(discovery, password, redis_cli='redis-cli'):
    """
    discovery.json is a snapshot: a node restarted since then has a new process id. Read the current one from each
    node (INFO server); a node that does not answer keeps the saved value and fails the check on its own.
    """
    def refresh(node):
        if node.get('error'):
            return
        status, out = redis_query(node['host'], node['port'], ['INFO', 'server'], password, redis_cli)
        pid = parse_info(out).get('process_id', '') if status == 0 else ''
        if _NUMBER.fullmatch(pid):
            node['info']['process_id'] = pid
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(discovery['nodes'])))) as pool:
        list(pool.map(refresh, discovery['nodes']))


def check_all(discovery, runner):
    """Pre-flight for every node, one server at a time in parallel. Returns {'host:port': [(name, state, detail)]}."""
    nodes = [n for n in discovery['nodes'] if not n.get('error')]
    problems, _ = analyse(discovery)
    if problems:
        raise RecoverError('Cannot check yet:\n  - ' + '\n  - '.join(problems))
    # One probe per server first: a wrong ssh user or a down server must not turn into one failed login per node
    # (that looks like an attack to fail2ban and similar tools, and can lock the manager out).
    hosts = sorted({n['host'] for n in nodes})
    with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as pool:
        probes = dict(zip(hosts, pool.map(lambda h: runner.run(h, 'echo ready', timeout=20), hosts)))
    down = {h: (out.splitlines() or ['no answer'])[0] for h, (status, out) in probes.items()
            if status != 0 or 'ready' not in out}
    live = [n for n in nodes if n['host'] not in down]
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(live)))) as pool:
        results = dict(zip([id(n) for n in live], pool.map(lambda n: check_node(n, runner), live)))
    report = {f'{n["host"]}:{n["port"]}': results.get(id(n)) or [('ssh', 'fail', down[n['host']])] for n in nodes}
    for node in live:                                           # persistence health recorded by Redis itself
        key, info = f'{node["host"]}:{node["port"]}', node['info']
        for field, label in (('rdb_last_bgsave_status', 'rdb'), ('aof_last_write_status', 'aof'),
                             ('aof_last_bgrewrite_status', 'aof rewrite')):
            if info.get(field) not in (None, '', 'ok'):
                report[key].append((f'health.{label}', 'warn', f'Redis reports {field}={info[field]}'))
    return report


def check_failed(report):
    return any(state == 'fail' for results in report.values() for _, state, _ in results)


# ───────────────────────────── plan: regenerated config against the live node ─────────────────────────────

# directive -> what CONFIG GET calls it
COMPARED = ('bind', 'port', 'dir', 'unixsocket', 'pidfile', 'logfile', 'dbfilename', 'appendonly', 'appendfilename',
            'appendfsync', 'cluster-enabled', 'cluster-config-file', 'cluster-node-timeout',
            'cluster-replica-validity-factor', 'cluster-migration-barrier', 'maxmemory', 'slowlog-log-slower-than',
            'slowlog-max-len', 'latency-monitor-threshold', 'save', 'requirepass', 'masterauth')
SECRETS = ('requirepass', 'masterauth')
_SIZE = re.compile(r'([0-9]+)(kb|mb|gb|k|m|g)?', re.I)
_UNITS = {None: 1, 'k': 1000, 'kb': 1024, 'm': 1000 ** 2, 'mb': 1024 ** 2, 'g': 1000 ** 3, 'gb': 1024 ** 3}


def parse_conf(text):
    """
    redis.conf text -> ({directive: value}, [rename-command lines]). 'save' lines are joined the way CONFIG GET shows
    them ('3600 1000 1800 10000'); quotes are removed. Comments and blank lines are skipped.
    """
    values, renames, saves = {}, [], []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        try:
            words = shlex.split(line)
        except ValueError:
            continue
        key, args = words[0].lower(), words[1:]
        if key == 'save':
            saves.append(' '.join(args))
        elif key == 'rename-command':
            renames.append(line)
        else:
            values[key] = ' '.join(args)
    if saves:
        values['save'] = ' '.join(saves)
    return values, renames


def _bytes(value):
    match = _SIZE.fullmatch(str(value).strip())
    return int(match.group(1)) * _UNITS[(match.group(2) or '').lower() or None] if match else None


def _same(key, rendered, live):
    if key == 'maxmemory':
        return _bytes(rendered) is not None and _bytes(rendered) == _bytes(live)
    if key == 'bind':
        return set(rendered.split()) == set(live.split())
    if key == 'dir':
        return rendered.rstrip('/') == live.rstrip('/')
    if key in ('save',):
        return rendered.split() == live.split()
    return rendered == live


# Settings that decide WHICH data files a node loads. When the regenerated config does not write one, Redis uses its
# default, so the live value must be that default (a node with appenddirname "aofdata" and a config that does not
# say so starts with an empty AOF). A setting a live node does not have at all (an older Redis) is skipped.
DATA_DEFAULTS = {'dbfilename': 'dump.rdb', 'appendfilename': 'appendonly.aof', 'appenddirname': 'appendonlydir',
                 'appendonly': 'no'}


def compare_with_live(text, live):
    """
    The settings in a regenerated config that differ from what the node runs now:
    [(directive, regenerated, live)]. Passwords are compared but never shown. A data-file setting the config does
    not write counts as Redis' default and is shown as "(not set: default X)".
    """
    wanted, _ = parse_conf(text)
    diffs = []
    for key in COMPARED:
        if key not in wanted:
            continue
        have = live.get(key, '')
        if not _same(key, wanted[key], have):
            hide = key in SECRETS
            diffs.append((key, '(hidden)' if hide else wanted[key], '(hidden)' if hide else have))
    for key, default in DATA_DEFAULTS.items():
        if key not in wanted and key in live and live[key] != default:
            diffs.append((key, f'(not set: default {default})', live[key]))
    return diffs


def expected_nodes(app_nodes, discovery):
    """
    Match the node list of the (recovered) pareNodeList.py with the discovered nodes.
    app_nodes: [(ip, port, maxmemory, active)] in node-number order. Returns ([(number, node, maxmemory)], problems).
    """
    problems, matched = [], []
    by_endpoint = {(n['host'], n['port']): n for n in discovery['nodes'] if not n.get('error')}
    for number, (ip, port, mem, active) in enumerate(app_nodes, 1):
        if not active:
            continue
        node = by_endpoint.pop((ip, port), None)
        if node is None:
            problems.append(f'pareNodeList.py has {ip}:{port} (node {number}) but the cluster does not.')
        elif node['number'] != number:
            problems.append(f'{ip}:{port} is node {node["number"]} in the cluster but number {number} in pareNodeList.py.')
        else:
            matched.append((number, node, mem))
    for ip, port in by_endpoint:
        problems.append(f'The cluster has {ip}:{port} but pareNodeList.py does not.')
    return matched, problems


def _forgive_symlinked_dir(diffs, host, resolve_dir):
    """
    Redis reports dir with symlinks resolved (a linked /data shows as its target), so the dir in pareConfig.py may
    differ in spelling from the live one and still be the same directory. Ask the server to resolve it; a dir
    difference is dropped only when both are the same real directory.
    """
    if not resolve_dir:
        return diffs
    kept = []
    for key, mine, live in diffs:
        if key == 'dir':
            real = resolve_dir(host, mine)
            if real and real.rstrip('/') == str(live).rstrip('/'):
                continue
        kept.append((key, mine, live))
    return kept


def plan(app_nodes, discovery, render, password, redis_cli='redis-cli', resolve_dir=None):
    """
    Regenerate every node's config with render(ip, number, port, maxmemory) and compare it with the live node.
    Returns a list of dicts: number, node, text, diffs, renames. Raises RecoverError for a list that does not match.
    """
    matched, problems = expected_nodes(app_nodes, discovery)
    if problems:
        raise RecoverError('pareNodeList.py does not match the cluster:\n  - ' + '\n  - '.join(problems))
    items = []
    for number, node, mem in matched:
        host, port = node['host'], node['port']
        live = parse_config_get(_checked(*redis_query(host, port, ['CONFIG', 'GET', '*'], password, redis_cli),
                                         f'{host}:{port} CONFIG GET'))
        text = render(host, str(number), port, mem)
        wanted = parse_renames(parse_conf(text)[1])
        rows = classify_renames(wanted, probe_node(node, password, redis_cli),
                                lambda cmd, name, h=host, p=port: name_works(h, p, cmd, name, password, redis_cli))
        diffs = _forgive_symlinked_dir(compare_with_live(text, live), host, resolve_dir)
        items.append({'number': number, 'node': node, 'text': text, 'diffs': diffs, 'renames': rows})
    return items


# ───────────────────────────────────────── apply ─────────────────────────────────────────

def write_script(conf_path, stamp, expected_sha=None, nodes_conf=None):
    """
    Shell script that installs one node's config from stdin: creates the directory, leaves the file alone when it
    already has the expected checksum (only the mode is made 600), otherwise backs it up, writes a temporary file
    (mode 600) and moves it into place. Prints SHA, MODE, UNCHANGED (when it was identical) and NODESCONF yes/no.
    """
    q = shlex.quote
    if not re.fullmatch(r'[0-9]{14}', str(stamp)):
        raise RecoverError('Invalid backup timestamp.')
    if expected_sha is not None and not re.fullmatch(r'[0-9a-f]{64}', str(expected_sha)):
        raise RecoverError('Invalid checksum.')
    f = q(_abs_path(conf_path, 'config path'))
    tail = ('echo "SHA $(sha "$f")"\n'
            'echo "MODE $(stat -c %a "$f" 2>/dev/null || stat -f %Lp "$f")"\n')
    if nodes_conf:
        tail += f'if [ -e {q(_abs_path(nodes_conf, "cluster-config-file"))} ]; then echo "NODESCONF yes"; else echo "NODESCONF no"; fi\n'
    script = (f'f={f}; d=$(dirname "$f")\n'
              'sha() { { sha256sum "$1" 2>/dev/null || shasum -a 256 "$1"; } | cut -d" " -f1; }\n'
              'mkdir -p "$d" || { echo "ERROR cannot create $d"; exit 1; }\n')
    if expected_sha:
        script += (f'if [ -e "$f" ] && [ "$(sha "$f")" = {expected_sha} ]; then chmod 600 "$f"; echo "UNCHANGED yes"\n'
                   f'{tail}exit 0; fi\n')
    script += (f'if [ -e "$f" ]; then cp -p "$f" "$f.bak.{stamp}" || {{ echo "ERROR backup failed"; exit 1; }}; '
               f'echo "BACKUP $f.bak.{stamp}"; fi\n'
               'umask 077\n'
               'cat > "$f.tmp" || { echo "ERROR cannot write $f.tmp"; exit 1; }\n'
               'chmod 600 "$f.tmp" && mv "$f.tmp" "$f" || { echo "ERROR cannot install $f"; exit 1; }\n' + tail)
    return script


def apply_node(item, runner, password, redis_cli, stamp):
    """
    Install one node's regenerated config and make sure nodes.conf exists. A config that is already correct is left
    alone. Returns [(step, state, detail)]. It never restarts the node.
    """
    node, text = item['node'], item['text']
    paths = node_paths(node)
    results = []
    payload = text + '\n'                  # the same bytes the app's own writer (fileClearWrite) produces
    expected = hashlib.sha256(payload.encode()).hexdigest()
    status, out = runner.run(node['host'], write_script(paths['confile'], stamp, expected, paths['clusterfile'] or None),
                             input_text=payload)
    lines = dict(line.split(' ', 1) for line in out.splitlines() if ' ' in line)
    if status != 0 or 'SHA' not in lines:
        return [('config', 'fail', lines.get('ERROR') or (out.splitlines() or ['no answer'])[0])]
    unchanged = 'UNCHANGED' in lines
    if 'BACKUP' in lines:
        results.append(('backup', 'ok', lines['BACKUP']))
    same = lines['SHA'] == expected
    results.append(('config', 'ok' if same else 'fail',
                    ('already correct' if unchanged else f'{paths["confile"]} written') if same
                    else 'the written file differs from the plan'))
    results.append(('mode', 'ok' if lines.get('MODE') == '600' else 'fail', f'mode {lines.get("MODE")}'))
    if unchanged and lines.get('NODESCONF') == 'yes':
        results.append(('nodes.conf', 'ok', 'already present'))
        return results
    st, out = redis_query(node['host'], node['port'], ['CLUSTER', 'SAVECONFIG'], password, redis_cli)
    results.append(('nodes.conf', 'ok' if st == 0 and out.strip() == 'OK' else 'fail',
                    'recreated (CLUSTER SAVECONFIG)' if out.strip() == 'OK' else out.splitlines()[0] if out else 'no answer'))
    return results


def timestamp():
    return time.strftime('%Y%m%d%H%M%S')


# ───────────────────────────────── renamed commands ─────────────────────────────────
# rename-command cannot be read from Redis, but it can be observed: COMMAND INFO <name> answers for a command's
# standard name only while that name works, and for a candidate name only when it really is that command. Nothing is
# executed. A renamed command can be given a new name in the config files; that name takes effect when a node restarts.

PROBED = ('CONFIG', 'FLUSHALL', 'FLUSHDB', 'DEBUG', 'KEYS', 'SHUTDOWN', 'CLUSTER', 'REPLICAOF', 'BGREWRITEAOF', 'MONITOR')
# Written to the AOF and sent to replicas under the name used. A node whose config names such a command differently
# cannot load an AOF that holds the old name, and cannot follow its master (verified on Redis 8.4.8).
PROPAGATED = ('FLUSHALL', 'FLUSHDB')
_CMD = re.compile(r'[A-Z][A-Z0-9-]{0,31}')
# A command's new name may hold any printable ASCII character except space, " and \\ (they would end or escape the
# quoted value in redis.conf): real names use symbols, the shipped example is "aO**3p**qw". The name is only ever
# passed as an argument (no shell) or written inside quotes, so those characters are safe.
_NEW_NAME = re.compile(r'[\x21\x23-\x5b\x5d-\x7e]{0,64}')


def valid_rename(cmd, name):
    """(COMMAND, new name) validated; the name may be empty (the command is disabled)."""
    cmd = str(cmd).strip().upper()
    if not _CMD.fullmatch(cmd) or not _NEW_NAME.fullmatch(str(name)):
        raise RecoverError(f'Invalid rename {cmd}=...: a name may use printable ASCII characters except space, " and \\ '
                           '(up to 64).')
    return cmd, str(name)


def rename_line(cmd, name):
    cmd, name = valid_rename(cmd, name)
    return f'rename-command {cmd} "{name}"'


def parse_rename_args(items):
    """['CONFIG=cfgx', ...] -> {'CONFIG': 'cfgx'}"""
    result = {}
    for item in items or ():
        cmd, sep, name = str(item).partition('=')
        if not sep:
            raise RecoverError(f'--rename expects COMMAND=name, got {item!r}')
        cmd, name = valid_rename(cmd, name)
        result[cmd] = name
    return result


def parse_renames(lines):
    """['rename-command FLUSHALL "x"', ...] -> {'FLUSHALL': 'x'}"""
    result = {}
    for line in lines:
        try:
            words = shlex.split(line)
        except ValueError:
            continue
        if len(words) == 3:
            result[words[1].upper()] = words[2]
    return result


def _first_line(out):
    return (out.splitlines() or [''])[0].strip()


def command_available(host, port, cmd, password, redis_cli='redis-cli'):
    """True when the standard name works, False when it is renamed or disabled, None when that cannot be told."""
    status, out = redis_query(host, port, ['COMMAND', 'INFO', cmd], password, redis_cli)
    first = _first_line(out)
    if any(word in first for word in ('WRONGPASS', 'NOAUTH', 'AUTH failed')):
        raise RecoverError(f'{host}:{port}: authentication failed (wrong or missing Redis password).')
    if status != 0 or first.startswith(('ERR', '(error)')) or 'Could not connect' in first:
        return None
    return first.lower() == cmd.lower()


def name_works(host, port, cmd, name, password, redis_cli='redis-cli'):
    """True when `name` is a working name of the command cmd on this node (verified, nothing is executed)."""
    if not name:
        return False
    status, out = redis_query(host, port, ['COMMAND', 'INFO', name], password, redis_cli)
    return status == 0 and _first_line(out).lower() == cmd.lower()


def probe_node(node, password, redis_cli='redis-cli'):
    """{command: True|False|None} for the commands in PROBED, on one node."""
    return {cmd: command_available(node['host'], node['port'], cmd, password, redis_cli) for cmd in PROBED}


def detect_renames(discovery, password, redis_cli='redis-cli'):
    """
    {command: {'missing': [nodes], 'present': [nodes]}} over all nodes. A command that is missing on some nodes and
    present on others means the nodes disagree (a rolling change that stopped half way).
    """
    nodes = [n for n in discovery['nodes'] if not n.get('error')]
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(nodes)))) as pool:
        probes = list(pool.map(lambda n: probe_node(n, password, redis_cli), nodes))
    found = {cmd: {'missing': [], 'present': []} for cmd in PROBED}
    for node, probe in zip(nodes, probes):
        for cmd, available in probe.items():
            if available is not None:
                found[cmd]['present' if available else 'missing'].append(f'{node["host"]}:{node["port"]}')
    return found


def verify_supplied(discovery, supplied, password, redis_cli='redis-cli'):
    """Check names the user supplied on every node. Returns the list of 'CMD=name on host:port' that do not work."""
    bad = []
    for node in (n for n in discovery['nodes'] if not n.get('error')):
        for cmd, name in supplied.items():
            works = (not command_available(node['host'], node['port'], cmd, password, redis_cli)) if name == '' \
                else name_works(node['host'], node['port'], cmd, name, password, redis_cli)
            if not works:
                bad.append(f'{cmd}={name} on {node["host"]}:{node["port"]}')
    return bad


_RENAME_IN_TEXT = re.compile(r'rename-command\s+([A-Za-z][A-Za-z0-9-]{0,31})\s+"([^"\\]*)"')


def candidate_renames(sources):
    """
    Names the cluster might use, read from the rename-command lines of config files' text (a pareConfig.py in either
    layout: a multi-line redisParameters or the one-line form with \\n). sources: [(label, text)] most trusted first.
    Returns {COMMAND: [(name, label)]} without duplicates. These are only candidates: each one is verified on the
    nodes before it is used.
    """
    found = {}
    for label, text in sources:
        for cmd, name in _RENAME_IN_TEXT.findall(text):
            try:
                cmd, name = valid_rename(cmd, name)
            except RecoverError:
                continue
            names = found.setdefault(cmd, [])
            if all(name != known for known, _ in names):
                names.append((name, label))
    return found


def suggest_renames(detection, known):
    """New names for commands that are renamed or disabled on every node and for which no name is known."""
    import secrets
    return {cmd: 'x' + secrets.token_hex(8) for cmd, seen in detection.items()
            if seen['missing'] and not seen['present'] and cmd not in known}


def classify_renames(wanted, available, works):
    """
    Compare the rename-command lines of a regenerated config with a live node.
      wanted     {command: name} from the config        available {command: True|False|None} from the node
      works      works(command, name) -> bool           (the name already answers on the node)
    Rows: verified (the live node already behaves as the config says), change (the config names a command differently
    from the live node: it takes effect at the next restart), reenable (renamed/disabled live but the config does not
    rename it: a restart makes it available under its standard name), unchecked (a command that is not probed).
    """
    rows = []
    for cmd in PROBED:
        avail = available.get(cmd)
        if avail is None:
            continue
        if cmd in wanted:
            name = wanted[cmd]
            ok = (not avail) if name == '' else (not avail and works(cmd, name))
            rows.append({'cmd': cmd, 'name': name, 'status': 'verified' if ok else 'change'})
        elif not avail:
            rows.append({'cmd': cmd, 'name': None, 'status': 'reenable'})
    for cmd, name in sorted(wanted.items()):
        if cmd not in PROBED:
            rows.append({'cmd': cmd, 'name': name, 'status': 'unchecked'})
    for row in rows:
        row['blocking'] = row['status'] in ('change', 'reenable') and row['cmd'] in PROPAGATED
    return rows


def resolver(runner):
    """resolve_dir(host, path) for plan(): the real path of a directory on that server, or None."""
    def resolve(host, path):
        status, out = runner.run(host, f'cd {shlex.quote(_abs_path(path, "directory"))} 2>/dev/null && pwd -P', timeout=30)
        return out.strip() if status == 0 and out.strip().startswith('/') else None
    return resolve


def save_renames(commands, directory):
    """commands: {CMD: {'name': str, 'live': bool}} -> recovery/renames.json (the names are mode 600, like a password)."""
    os.makedirs(directory, mode=0o700, exist_ok=True)
    write_private(os.path.join(directory, 'renames.json'), json.dumps({'commands': commands}, indent=2) + '\n')


def load_renames(directory):
    """{CMD: {'name', 'live'}} from recovery/renames.json, or {} when there is none."""
    try:
        with open(os.path.join(directory, 'renames.json')) as f:
            data = json.load(f)['commands']
    except (OSError, ValueError, KeyError):
        return {}
    return {valid_rename(cmd, entry['name'])[0]: {'name': entry['name'], 'live': bool(entry.get('live'))}
            for cmd, entry in data.items()}


def use_live_names(commands):
    """Make redis_query use the names that really work on the cluster now."""
    COMMAND_NAMES.clear()
    COMMAND_NAMES.update({cmd: e['name'] for cmd, e in commands.items() if e['live'] and e['name']})


def group_check_results(report):
    """
    Compact view of check_all(): [(state, check, detail, [nodes])] for everything that is not a plain pass, with the
    same message on several nodes shown once, worst first.
    """
    groups = {}
    for node, results in report.items():
        for name, state, detail in results:
            if state != 'ok':
                groups.setdefault((state, name, detail), []).append(node)
    order = {'fail': 0, 'warn': 1}
    return [(state, name, detail, nodes) for (state, name, detail), nodes in
            sorted(groups.items(), key=lambda kv: (order[kv[0][0]], kv[0][1], kv[0][2]))]
