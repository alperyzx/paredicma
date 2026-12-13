#!/usr/bin/env python3
"""
pare-recover.py - bring a running standalone Redis cluster back under Paredicma after configuration was lost.

Some node config files are missing, but your Paredicma directory (pareConfig.py, pareNodeList.py) is fine:

  restore    ONE command: read the cluster, compare it with your files, check permissions, then put back what is
             missing (files that are already correct are left alone). Never restarts a node.

The Paredicma directory is lost too (rebuild it from the running nodes, one step at a time):

  discover   read-only: ask the cluster what it is (nodes, versions, paths, limits) -> recovery/discovery.json
  renames    find commands that are renamed or disabled, verify names you know, propose new ones (read-only)
  generate   write recovery/pareConfig.py and recovery/pareNodeList.py from that, for you to review and copy
  check      read-only pre-flight on every node's server (ssh): owner, directories, permissions, data files, disk
  plan       compare the configs your files would write with the live nodes (read-only)
  apply      plan + check, then install the configs (mode 600) and make sure nodes.conf exists

Run it from the Paredicma directory. It finds redis-cli, the ssh user (pareOSUser) and the nodes by itself from your
pareConfig.py and pareNodeList.py when they exist; every one of them can be given explicitly.

The Redis password is read from the PARE_REDIS_PASSWORD environment variable, or asked for. It is never an argument
(arguments are visible in the process list) and never written to discovery.json.
"""
import argparse
import getpass
import os
import shutil
import sys

import pareRecover as rec

STAGING = 'recovery'
# commands that log in to the servers: they need an ssh user (plan only uses it to resolve a symlinked directory)
SSH_USER_NEEDED = ('generate', 'check', 'apply', 'restore')
# where Paredicma itself puts the Redis binaries: <base>/.reBin/redis-X.Y.Z/src/redis-cli
STANDARD_REDIS_CLI = ('/data/*/.reBin/redis-*/src/redis-cli', '~/.reBin/redis-*/src/redis-cli')
MARKS = {'ok': 'PASS', 'warn': 'WARN', 'fail': 'FAIL'}


def get_password():
    password = os.environ.get('PARE_REDIS_PASSWORD')
    if password is None:
        try:
            password = getpass.getpass('Redis password (empty if none): ')
        except (EOFError, KeyboardInterrupt):
            raise rec.RecoverError('No Redis password: set PARE_REDIS_PASSWORD (or run in a terminal to be asked).')
    return password


# ───────────────────────── what an existing Paredicma directory already knows ─────────────────────────

def here():
    return os.path.dirname(os.path.abspath(__file__))


def app_defaults():
    """pareOSUser, the binary directory and the active nodes from an existing pareConfig.py, or {} when there is none."""
    if here() not in sys.path:
        sys.path.insert(0, here())
    try:
        import pareConfig
        nodes = [f'{n[0][0]}:{n[1][0]}' for n in getattr(pareConfig, 'pareNodes', []) if n[4]]
        return {'pareOSUser': getattr(pareConfig, 'pareOSUser', None),
                'redisBinaryDir': getattr(pareConfig, 'redisBinaryDir', None), 'nodes': nodes}
    except Exception:                                     # no config yet, or one that does not load: nothing to default
        return {}


def resolve_redis_cli(given, defaults, directory):
    """The redis-cli to use: the one given, else PATH, else the one in the configured binary directory, else the one
    next to the binary the nodes run (saved by discover)."""
    if given:
        return given
    found = shutil.which('redis-cli')
    if found:
        return found
    tried = ['PATH']
    candidates = []
    if defaults.get('redisBinaryDir'):
        candidates.append(os.path.join(defaults['redisBinaryDir'], 'src', 'redis-cli'))
    try:
        for node in rec.load_discovery(directory)['nodes']:
            exe = node.get('info', {}).get('executable')
            if exe:
                candidates.append(os.path.join(os.path.dirname(exe), 'redis-cli'))
                break
    except rec.RecoverError:
        pass
    for candidate in candidates:
        tried.append(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    standard = find_standard_redis_cli()
    if standard:
        return standard[0]
    tried.append("Paredicma's standard directories (" + ', '.join(STANDARD_REDIS_CLI) + ')')
    raise rec.RecoverError('redis-cli was not found (looked in ' + ', '.join(tried) + '). '
                           'Pass --redis-cli /path/to/redis-cli or put its directory in PATH.')


def find_standard_redis_cli(patterns=None):
    """redis-cli in Paredicma's standard binary directories, newest version first. Only a file that belongs to the
    current user is used (nobody else's binary is ever run)."""
    import glob
    import re
    found = []
    for pattern in patterns or STANDARD_REDIS_CLI:
        for path in glob.glob(os.path.expanduser(pattern)):
            try:
                if os.path.isfile(path) and os.access(path, os.X_OK) and os.stat(path).st_uid == os.getuid():
                    found.append(path)
            except OSError:
                pass

    def version(path):
        match = re.search(r'redis-([0-9]+(?:\.[0-9]+)*)', path)
        return tuple(int(part) for part in match.group(1).split('.')) if match else ()
    return sorted(found, key=version, reverse=True)


def resolve_ssh_user(args, defaults):
    """--ssh-user, else pareOSUser from pareConfig.py. Only the commands that log in to a server insist on one."""
    user = getattr(args, 'ssh_user', None) or defaults.get('pareOSUser')
    if not user and args.command in SSH_USER_NEEDED:
        raise rec.RecoverError('No ssh user: pass --ssh-user (the OS user that owns the Redis processes).')
    return user


def discover_any(seeds, password, redis_cli):
    """Discover through the first seed that answers. A wrong password stops at once (no retries against other nodes)."""
    errors = []
    for seed in seeds[:4]:
        host, _, port = seed.rpartition(':')
        try:
            return seed, rec.discover(host, port, password, redis_cli)
        except rec.RecoverError as e:
            if 'Could not connect' not in str(e) and 'timed out' not in str(e):
                raise
            errors.append(str(e))
    raise rec.RecoverError('No node answered: ' + '; '.join(errors))


def print_discovery(discovery, seed):
    print(f'{len(discovery["nodes"])} nodes found through {seed}:')
    for node in sorted(discovery['nodes'], key=lambda n: (n['number'] or 10 ** 9, n['host'], int(n['port']))):
        if node.get('error'):
            print(f'  {node["host"]}:{node["port"]:<6} UNREADABLE  {node["error"]}')
            continue
        role = 'master' if 'master' in node['flags'] else 'replica'
        mem = rec.human_memory(node['config'].get('maxmemory', '0'))
        number = node['number'] if node['number'] is not None else '?'
        print(f'  #{number:<3} {node["host"]}:{node["port"]:<6} {role:<8} redis {node["info"]["redis_version"]:<8} '
              f'maxmemory {mem}')


def start_names(args):
    """Names of renamed commands that work now (from --rename and from an earlier run); CONFIG is the usual one."""
    known = rec.load_renames(args.dir)
    given = rec.parse_rename_args(args.rename)
    known.update({cmd: {'name': name, 'live': True} for cmd, name in given.items()})
    rec.use_live_names(known)
    return known, bool(given)


# ───────────────────────────────────────────── discover / generate ─────────────────────────────────────────────

def cmd_discover(args):
    seeds = [args.seed] if args.seed else app_defaults().get('nodes', [])
    if not seeds:
        raise rec.RecoverError('No node to start from: pass --seed host:port.')
    known, given = start_names(args)
    seed, discovery = discover_any(seeds, get_password(), args.redis_cli)
    if given:                                           # discovery worked with them, so they are the live names
        rec.save_renames(known, args.dir)
    path = rec.save_discovery(discovery, args.dir)
    problems, warnings = rec.analyse(discovery)
    print_discovery(discovery, seed)
    for text in warnings:
        print('WARNING:', text)
    for text in problems:
        print('PROBLEM:', text)
    print('Saved', path)
    return 1 if problems else 0


def cmd_generate(args):
    discovery = rec.load_discovery(args.dir)
    password = get_password()
    renames = {cmd: e['name'] for cmd, e in rec.load_renames(args.dir).items()}
    settings = rec.derive_settings(discovery, args.ssh_user, password, project=args.project,
                                   manager_ip=args.manager_ip, web_port=args.web_port, cpu_cores=args.cpu_cores,
                                   renames=renames)
    default_text = ''
    default_path = os.path.join(here(), 'pareConfig.py.default')
    if os.path.exists(default_path):
        with open(default_path, encoding='utf-8') as f:
            default_text = f.read()
    config_path = os.path.join(args.dir, 'pareConfig.py')
    nodes_path = os.path.join(args.dir, 'pareNodeList.py')
    rec.write_private(config_path, rec.render_pare_config(settings, default_text))     # it holds the password
    rec.write_private(nodes_path, rec.render_node_list(settings['pareNodes']))
    _, warnings = rec.analyse(discovery)
    print('Written (mode 600):', config_path, nodes_path)
    print(f'  project {settings["projectName"]}, redis {settings["redisVersion"]}, {len(settings["pareNodes"])} nodes')
    for text in warnings:
        print('WARNING:', text)
    if renames:
        print(f'  rename-command lines written from {os.path.join(args.dir, "renames.json")}: {", ".join(sorted(renames))}')
    else:
        print('  no rename-command lines: if any command is renamed or disabled, run the "renames" step first.')
    print('Not discoverable, please review: CPU pinning (pareNodeList.py) and pareServerIp (the manager host).')
    if os.path.exists(os.path.join(here(), 'pareConfig.py')):
        print('NOTE: this directory already has its own pareConfig.py and pareNodeList.py. Do NOT copy these files over '
              'them unless yours are lost (copying replaces your settings, including CPU pinning and the AI settings).\n'
              '      If only node config files are missing, you do not need them: run  ./pare-recover.py restore')
    else:
        print('Then copy both files into the Paredicma directory.')
    return 0


# ─────────────────────────────────────────────────── plan ───────────────────────────────────────────────────

def load_app():
    """Paredicma's own template and node list. They need pareConfig.py and pareNodeList.py next to this script."""
    if here() not in sys.path:
        sys.path.insert(0, here())
    try:
        import pareFunc
    except ImportError as e:
        raise rec.RecoverError(f'Cannot load the Paredicma modules ({e}). Copy the reviewed recovery/pareConfig.py and '
                               'recovery/pareNodeList.py into the Paredicma directory and run this from there.')
    nodes = [(n[0][0], n[1][0], n[3][0], bool(n[4])) for n in pareFunc.pareNodes]
    return pareFunc.redisConfText, nodes


def build_plan(args, password, discovery=None):
    render, app_nodes = load_app()
    discovery = discovery or rec.load_discovery(args.dir)
    rec.use_live_names(rec.load_renames(args.dir))
    # when a dir is spelled differently from what Redis reports, the server resolves it (symlinks) before it counts
    resolve = rec.resolver(rec.Runner(args.ssh_user, local_hosts=[args.manager_ip] if args.manager_ip else [])) \
        if getattr(args, 'ssh_user', None) else None
    return discovery, rec.plan(app_nodes, discovery, render, password, args.redis_cli, resolve)


RENAME_TEXT = {
    'change': 'is named differently in your pareConfig.py than on the nodes',
    'reenable': 'is renamed or disabled on the nodes, but your pareConfig.py has no rename-command line for it',
    'unchecked': 'cannot be verified against the nodes',
}
RENAME_FIX = {
    'change': """    Not meant to rename it? Then your pareConfig.py has the wrong name (a generated recovery/pareConfig.py has
    RANDOM names). Put the names the nodes use now into redisParameters and check them:
        ./pare-recover.py renames --rename {cmd}='<the name the nodes use>'
    Really want a new name? A restart makes it live, and {cmd} is stored in the AOF and sent to replicas under the name
    used: stop writes, run BGREWRITEAOF on every node, wait until it finishes, restart ALL nodes together, then rerun
    with --accept-renames.""",
    'reenable': """    Add  rename-command {cmd} "<the name the nodes use>"  (or  rename-command {cmd} ""  to keep it disabled) to
    redisParameters in pareConfig.py. Without it a restart makes {cmd} available under its standard name again; as it is
    stored in the AOF, do this before any restart. To accept that on purpose, rerun with --accept-renames.""",
}


def show_value(key, value):
    """A setting value the way a person reads it (maxmemory in bytes becomes 60mb)."""
    if key == 'maxmemory' and str(value).isdigit():
        return rec.human_memory(value)
    return value


def hint_for(key, mine, live):
    mine, live = show_value(key, mine), show_value(key, live)
    if str(mine).startswith('(not set'):
        return (f'your template does not write {key}; add the line "{key} {live}" to redisParameters in pareConfig.py, '
                'otherwise a restart would load the wrong data files')
    if key == 'maxmemory':
        return (f'if {live} is right, change this node to {live} in pareNodeList.py; if {mine} is right, run '
                f'CONFIG SET maxmemory {mine} on the node')
    if key in rec.SECRETS:
        return 'your pareConfig.py has a different Redis password than the node: use the password the node really has'
    return f"change {key} in pareConfig.py to the node's value, or change the node"


def print_plan(items, accept_renames=False):
    """Print what differs (nothing when everything matches). Returns True when the plan is clean."""
    clean = True
    groups = {}                                   # (command, status, blocking) -> nodes: said once, not once per node
    for item in items:
        node = item['node']
        label = f'#{item["number"]} {node["host"]}:{node["port"]}'
        for row in item['renames']:
            if row['status'] != 'verified':
                groups.setdefault((row['cmd'], row['status'], row['blocking']), []).append(label)
        if not item['diffs']:
            continue
        clean = False
        print(f'{label} does NOT match your pareConfig.py / pareNodeList.py:')
        for key, mine, live in item['diffs']:
            print(f'    {key:<28} your files: {show_value(key, mine)!s:<24} the node runs: {show_value(key, live)}')
            print(f'      -> {hint_for(key, mine, live)}')
    shown = set()
    for (cmd, status, blocking), nodes in sorted(groups.items()):
        blocked = blocking and not accept_renames
        clean = clean and not blocked
        where = f'all {len(items)} nodes' if len(nodes) == len(items) else ', '.join(nodes)
        print(f'{"BLOCKED" if blocked else "NOTE   "} {cmd} {RENAME_TEXT[status]} ({where})')
        if blocked and status in RENAME_FIX and (status, cmd) not in shown:
            shown.add((status, cmd))
            print(RENAME_FIX[status].format(cmd=cmd))
    if clean:
        print(f'Compared with the running nodes: all {len(items)} configs match.')
    return clean


def cmd_plan(args):
    _, items = build_plan(args, get_password())
    clean = print_plan(items, args.accept_renames)
    if not clean:
        print('Nothing was changed. Fix the differences above, then run the same command again.')
    return 0 if clean else 1


# ─────────────────────────────────────────────── check ───────────────────────────────────────────────────────

def print_check(report, verbose):
    """Print the server check (problems only, unless verbose). Returns True when something failed."""
    if verbose:
        for node, results in sorted(report.items(), key=lambda kv: (kv[0].rpartition(':')[0], int(kv[0].rpartition(':')[2]))):
            print(node)
            for name, state, detail in results:
                print(f'  {MARKS[state]}  {name:<14} {detail}')
    else:
        total = len(report)
        for state, name, detail, nodes in rec.group_check_results(report):
            where = f'all {total} nodes' if len(nodes) == total else ', '.join(sorted(nodes))
            print(f'  {MARKS[state]}  {name:<12} {detail}  ({where})')
    failed = rec.check_failed(report)
    bad = {n for n, r in report.items() if any(s == 'fail' for _, s, _ in r)}
    print(f'Server check: {len(report) - len(bad)} of {len(report)} nodes ready'
          + ('. Fix the FAIL lines above before going on.' if failed else '.'))
    return failed


def cmd_check(args):
    discovery = rec.load_discovery(args.dir)
    rec.refresh_process_ids(discovery, get_password(), args.redis_cli)      # the saved ids may be stale
    runner = rec.Runner(args.ssh_user, local_hosts=[args.manager_ip] if args.manager_ip else [])
    return 1 if print_check(rec.check_all(discovery, runner), args.verbose) else 0


# ───────────────────────────────────────────── apply / restore ───────────────────────────────────────────────

def install(args, discovery, items, password):
    """Server check, confirmation, then install. The plan has already been shown and was clean."""
    from concurrent.futures import ThreadPoolExecutor
    runner = rec.Runner(args.ssh_user, local_hosts=[args.manager_ip] if args.manager_ip else [])
    rec.refresh_process_ids(discovery, password, args.redis_cli)
    if print_check(rec.check_all(discovery, runner), False):
        print('Nothing was changed.')
        return 1
    if not args.yes and input(f'Put the configs back on {len(items)} nodes (files that are already correct are left '
                              'alone)? [y/N] ').strip().lower() != 'y':
        print('Cancelled. Nothing was changed.')
        return 1
    stamp = rec.timestamp()
    by_host = {}
    for item in items:
        by_host.setdefault(item['node']['host'], []).append(item)

    def per_host(host_items):                     # one server at a time, so ssh logins stay few and ordered
        return [(i, rec.apply_node(i, runner, password, args.redis_cli, stamp)) for i in host_items]

    counts = {'restored': 0, 'updated': 0, 'unchanged': 0, 'failed': 0}
    with ThreadPoolExecutor(max_workers=min(4, len(by_host))) as pool:
        for host_results in pool.map(per_host, by_host.values()):
            for item, results in host_results:
                label = f'#{item["number"]} {item["node"]["host"]}:{item["node"]["port"]}'
                bad = [r for r in results if r[1] == 'fail']
                if bad:
                    counts['failed'] += 1
                    print(f'  FAIL  {label}  {bad[0][0]}: {bad[0][2]}')
                    continue
                steps = {name: detail for name, _, detail in results}
                if steps.get('config') == 'already correct':
                    counts['unchanged'] += 1
                    print(f'  OK    {label}  already correct, left alone')
                elif 'backup' in steps:
                    counts['updated'] += 1
                    print(f'  OK    {label}  updated (the old file was kept as {steps["backup"].rsplit("/", 1)[-1]})')
                else:
                    counts['restored'] += 1
                    print(f'  OK    {label}  restored (config written, nodes.conf ready)')
    print(f'Done: {counts["restored"]} restored, {counts["updated"]} updated, {counts["unchanged"]} already correct, '
          f'{counts["failed"]} failed. No node was restarted.')
    return 1 if counts['failed'] else 0


def cmd_apply(args):
    password = get_password()
    discovery, items = build_plan(args, password)
    if not print_plan(items, args.accept_renames):          # needs no ssh, so it goes first
        print('Nothing was changed. Fix the differences above, then run the same command again.')
        return 1
    return install(args, discovery, items, password)


def cmd_restore(args):
    """discover + plan + check + install in one go, for a Paredicma directory that is intact."""
    password = get_password()
    seeds = [args.seed] if args.seed else app_defaults().get('nodes', [])
    if not seeds:
        raise rec.RecoverError('No node to start from: pass --seed host:port, or run this in the Paredicma directory.')
    known, given = start_names(args)
    seed, discovery = discover_any(seeds, password, args.redis_cli)
    if given:
        rec.save_renames(known, args.dir)
    rec.save_discovery(discovery, args.dir)
    problems, warnings = rec.analyse(discovery)
    print(f'Found {len(discovery["nodes"])} nodes through {seed}.')
    for text in warnings:
        print('WARNING:', text)
    if problems:
        for text in problems:
            print('PROBLEM:', text)
        print('Nothing was changed.')
        return 1
    _, items = build_plan(args, password, discovery)
    if not print_plan(items, args.accept_renames):
        print('Nothing was changed. Fix the differences above, then run the same command again.')
        return 1
    return install(args, discovery, items, password)


# ─────────────────────────────────────────────────── renames ─────────────────────────────────────────────────

def config_sources():
    """[(label, text)] of the files that may still hold the names the cluster uses: your pareConfig.py, any backup of
    it (pareConfig.py.bak, ...), and the shipped pareConfig.py.default (whose example names many clusters kept)."""
    names = ['pareConfig.py'] + sorted(n for n in os.listdir(here())
                                       if n.startswith('pareConfig.py.') and n != 'pareConfig.py.default')
    names.append('pareConfig.py.default')
    sources = []
    for name in names:
        try:
            with open(os.path.join(here(), name), encoding='utf-8', errors='replace') as f:
                sources.append((name, f.read()))
        except OSError:
            pass
    return sources


def cmd_renames(args):
    discovery = rec.load_discovery(args.dir)
    password = get_password()
    known = rec.load_renames(args.dir)
    supplied = rec.parse_rename_args(args.rename)
    detection = rec.detect_renames(discovery, password, args.redis_cli)
    bad = rec.verify_supplied(discovery, supplied, password, args.redis_cli)
    if bad:
        print('These names do not work on the cluster (nothing was saved):')
        for item in bad:
            print('  -', item.split('=')[0], 'on', item.rsplit(' on ', 1)[1])
        return 1
    commands = {cmd: e for cmd, e in known.items() if cmd in detection and detection[cmd]['missing']}
    commands.update({cmd: {'name': name, 'live': True} for cmd, name in supplied.items()})
    # Before proposing anything new, try the names we can find: the cluster very likely uses the ones in your
    # pareConfig.py, a backup of it, or the shipped example. A name counts only when every node answers to it.
    auto = {}
    unknown = [cmd for cmd, seen in detection.items()
               if seen['missing'] and not seen['present'] and not commands.get(cmd, {}).get('live')]
    if unknown:
        candidates = rec.candidate_renames(config_sources())
        for cmd in unknown:
            for name, label in candidates.get(cmd, []):
                if not rec.verify_supplied(discovery, {cmd: name}, password, args.redis_cli):
                    commands[cmd] = {'name': name, 'live': True}
                    auto[cmd] = label
                    break
    proposed = rec.suggest_renames(detection, set(commands))
    commands.update({cmd: {'name': name, 'live': False} for cmd, name in proposed.items()})
    rec.save_renames(commands, args.dir)
    total = len(discovery['nodes'])
    print('Commands that are renamed or disabled (the standard name does not answer):')
    found = False
    for cmd, seen in detection.items():
        if not seen['missing']:
            continue
        found = True
        if seen['present']:
            print(f'  {cmd:<14} missing on {len(seen["missing"])} of {total} nodes: THE NODES DISAGREE '
                  f'(missing: {", ".join(seen["missing"])}). A rename that stopped half way?')
        entry = commands.get(cmd)
        what = (f'found in {auto[cmd]} and verified on every node: in use' if cmd in auto else
                'in use under a name you supplied (verified)' if entry and entry['live'] else
                'unknown name: a NEW name was proposed' if entry else 'unknown name')
        in_use = cmd in auto or bool(entry and entry['live'])
        print(f'  {cmd:<14} {what}{" - propagated command, see below" if cmd in rec.PROPAGATED and not in_use else ""}')
    if not found:
        print('  none. Every probed command answers to its standard name.')
    print(f'Saved {os.path.join(args.dir, "renames.json")} (mode 600; the names are secrets like a password).')
    if proposed:
        print("""
Proposed names are NEW: they are written into the generated pareConfig.py (run "generate" again) and take effect only
when a node restarts from the config, which "apply" never does. The old names cannot be read from Redis. Rolling out:
  - CONFIG, DEBUG, KEYS, SHUTDOWN ... are not stored anywhere: restart the nodes one by one, then tell the clients.
  - FLUSHALL and FLUSHDB are stored in the AOF and sent to replicas under the name used. A node with another name
    cannot load that AOF and cannot follow its master. Stop writes, run BGREWRITEAOF on every node and wait until
    aof_rewrite_in_progress is 0, then restart ALL nodes together.
  If you know the old names (client code, a secrets vault, your old pareConfig.py), run
  renames --rename FLUSHALL=<name>  instead: the name is verified on every node and nothing has to change. A command
  that must stay DISABLED (rename-command X "") is supplied empty:  renames --rename DEBUG=   (a proposed name would
  switch it back on under a secret name). If your pareConfig.py is intact you do not need this step at all.""")
    return 0


# ─────────────────────────────────────────────── command line ────────────────────────────────────────────────

def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dir', default=STAGING, help='working directory for the saved results (default: %(default)s)')
    parser.add_argument('--redis-cli', default=None, help='redis-cli binary (default: found by itself)')
    # The same two options are accepted after the step name too ("plan --redis-cli /x/redis-cli"). SUPPRESS keeps a
    # value given before the step name from being overwritten by a default.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--dir', default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument('--redis-cli', default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest='command', required=True)

    def add(name, help_text, func):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(func=func)
        return p

    ssh = {'help': 'the OS user Paredicma uses over ssh (default: pareOSUser from pareConfig.py)'}
    seed = {'help': 'any node, host:port (default: the nodes in pareNodeList.py)'}
    yes = {'action': 'store_true', 'help': 'do not ask for confirmation'}
    accept = {'action': 'store_true', 'help': 'FLUSHALL/FLUSHDB differ from the nodes and you follow the rollout procedure'}
    manager = {'help': 'address of this manager host, so it is not reached over ssh'}
    rename_now = 'a renamed command the cluster answers to now, e.g. CONFIG=cfgx (repeatable)'

    p = add('restore', 'ONE command: compare, check and put back missing node configs (Paredicma directory intact)',
            cmd_restore)
    p.add_argument('--ssh-user', **ssh)
    p.add_argument('--seed', **seed)
    p.add_argument('--manager-ip', **manager)
    p.add_argument('--rename', action='append', metavar='COMMAND=name', help=rename_now)
    p.add_argument('--yes', **yes)
    p.add_argument('--accept-renames', **accept)
    p = add('discover', 'read the cluster (read-only)', cmd_discover)
    p.add_argument('--seed', **seed)
    p.add_argument('--rename', action='append', metavar='COMMAND=name', help=rename_now)
    p = add('renames', 'find renamed or disabled commands, verify names, propose new ones (read-only)', cmd_renames)
    p.add_argument('--rename', action='append', metavar='COMMAND=name',
                   help='a name you know and the cluster uses now; verified on every node (repeatable)')
    p = add('generate', 'write pareConfig.py and pareNodeList.py into the working directory', cmd_generate)
    p.add_argument('--ssh-user', **ssh)
    p.add_argument('--project', help='project name (default: derived from the data directory)')
    p.add_argument('--manager-ip', help='address of this manager host (default: detected)')
    p.add_argument('--web-port', type=int, default=8000)
    p.add_argument('--cpu-cores', help='CPU cores to pin every node to, e.g. 1,2 (default: no pinning)')
    p = add('check', 'permission and data-file pre-flight on every server (read-only)', cmd_check)
    p.add_argument('--ssh-user', **ssh)
    p.add_argument('--manager-ip', **manager)
    p.add_argument('-v', '--verbose', action='store_true', help='list every check of every node')
    p = add('plan', 'compare what your files would write with the live nodes (read-only)', cmd_plan)
    p.add_argument('--ssh-user', **ssh)
    p.add_argument('--manager-ip', **manager)
    p.add_argument('--accept-renames', **accept)
    p = add('apply', 'install the configs from a saved discovery (no restart)', cmd_apply)
    p.add_argument('--ssh-user', **ssh)
    p.add_argument('--manager-ip', **manager)
    p.add_argument('--yes', **yes)
    p.add_argument('--accept-renames', **accept)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        defaults = app_defaults()
        args.redis_cli = resolve_redis_cli(args.redis_cli, defaults, args.dir)
        if hasattr(args, 'ssh_user'):
            args.ssh_user = resolve_ssh_user(args, defaults)
        return args.func(args)
    except (rec.RecoverError, rec.sec.InputError) as e:
        print('ERROR:', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
