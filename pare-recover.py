#!/usr/bin/env python3
"""
pare-recover.py - bring a running standalone Redis cluster back under Paredicma after the configuration was lost.

  discover   read-only: ask the cluster what it is (nodes, versions, paths, limits) -> recovery/discovery.json
  generate   write recovery/pareConfig.py and recovery/pareNodeList.py from that, for you to review and copy
  check      read-only pre-flight on every node's server (ssh): owner, directories, permissions, data files, disk
  plan       regenerate each node's config with Paredicma's template and compare it with the live node (read-only)
  apply      check + plan, then install the configs (backup, mode 600) and recreate nodes.conf. Never restarts a node.

plan and apply run from the Paredicma directory, with the reviewed pareConfig.py and pareNodeList.py in place.

The Redis password is read from the PARE_REDIS_PASSWORD environment variable, or asked for. It is never an argument
(arguments are visible in the process list) and never written to discovery.json.
"""
import argparse
import getpass
import os
import sys

import pareRecover as rec

STAGING = 'recovery'


def get_password():
    password = os.environ.get('PARE_REDIS_PASSWORD')
    if password is None:
        password = getpass.getpass('Redis password (empty if none): ')
    return password


def cmd_discover(args):
    host, _, port = args.seed.rpartition(':')
    discovery = rec.discover(host, port, get_password(), args.redis_cli)
    path = rec.save_discovery(discovery, args.dir)
    problems, warnings = rec.analyse(discovery)
    print(f'{len(discovery["nodes"])} nodes found through {args.seed}:')
    for node in sorted(discovery['nodes'], key=lambda n: (n['number'] or 10 ** 9, n['host'], int(n['port']))):
        if node.get('error'):
            print(f'  {node["host"]}:{node["port"]:<6} UNREADABLE  {node["error"]}')
            continue
        role = 'master' if 'master' in node['flags'] else 'replica'
        mem = rec.human_memory(node['config'].get('maxmemory', '0'))
        number = node['number'] if node['number'] is not None else '?'
        print(f'  #{number:<3} {node["host"]}:{node["port"]:<6} {role:<8} redis {node["info"]["redis_version"]:<8} '
              f'maxmemory {mem}')
    for text in warnings:
        print('WARNING:', text)
    for text in problems:
        print('PROBLEM:', text)
    print('Saved', path)
    return 1 if problems else 0


def cmd_generate(args):
    discovery = rec.load_discovery(args.dir)
    password = get_password()
    settings = rec.derive_settings(discovery, args.ssh_user, password, project=args.project,
                                   manager_ip=args.manager_ip, web_port=args.web_port, cpu_cores=args.cpu_cores)
    default_text = ''
    default_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pareConfig.py.default')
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
    print('Not discoverable, please review: CPU pinning (pareNodeList.py), rename-command lines (redisParameters),')
    print('and pareServerIp (the manager host). Then copy both files into the Paredicma directory.')
    return 0


def load_app():
    """Paredicma's own template and node list. They need pareConfig.py and pareNodeList.py next to this script."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import pareFunc
    except ImportError as e:
        raise rec.RecoverError(f'Cannot load the Paredicma modules ({e}). Copy the reviewed recovery/pareConfig.py and '
                               'recovery/pareNodeList.py into the Paredicma directory and run this from there.')
    nodes = [(n[0][0], n[1][0], n[3][0], bool(n[4])) for n in pareFunc.pareNodes]
    return pareFunc.redisConfText, nodes


def build_plan(args, password):
    render, app_nodes = load_app()
    discovery = rec.load_discovery(args.dir)
    items = rec.plan(app_nodes, discovery, render, password, args.redis_cli)
    return discovery, items


def print_plan(items):
    clean = True
    for item in items:
        node = item['node']
        print(f'#{item["number"]} {node["host"]}:{node["port"]}', end=' ')
        if not item['diffs']:
            print('matches the running node')
        else:
            clean = False
            print('DIFFERS from the running node:')
            for key, regenerated, live in item['diffs']:
                print(f'    {key:<32} regenerated: {regenerated!r:<34} live: {live!r}')
                if str(regenerated).startswith('(not set'):
                    print(f'      -> the template does not write {key}; add the line "{key} {live}" to redisParameters '
                          'in pareConfig.py, otherwise a restart would load the wrong data files')
        for line in item['renames']:
            print('    NOTE: cannot verify against Redis:', line.split(' ')[0], line.split(' ')[1])
    return clean


def cmd_plan(args):
    _, items = build_plan(args, get_password())
    clean = print_plan(items)
    print('Plan:', 'every regenerated config matches its node.' if clean else
          'fix pareConfig.py (or the node) until nothing differs, then run apply.')
    return 0 if clean else 1


def cmd_apply(args):
    from concurrent.futures import ThreadPoolExecutor
    password = get_password()
    discovery, items = build_plan(args, password)
    if not print_plan(items):                     # needs no ssh, so it goes first
        print('The regenerated configs differ from the running nodes. Nothing was changed.')
        return 1
    runner = rec.Runner(args.ssh_user, local_hosts=[args.manager_ip] if args.manager_ip else [])
    rec.refresh_process_ids(discovery, password, args.redis_cli)
    report = rec.check_all(discovery, runner)
    if rec.check_failed(report):
        for node, results in report.items():
            for name, state, detail in results:
                if state == 'fail':
                    print(f'  FAIL  {node} {name}: {detail}')
        print('Pre-flight failed. Nothing was changed.')
        return 1
    if not args.yes and input(f'Install {len(items)} configs and recreate nodes.conf? [y/N] ').strip().lower() != 'y':
        print('Cancelled. Nothing was changed.')
        return 1
    stamp = rec.timestamp()
    by_host = {}
    for item in items:
        by_host.setdefault(item['node']['host'], []).append(item)

    def per_host(host_items):                     # one server at a time, so ssh logins stay few and ordered
        return [(i, rec.apply_node(i, runner, password, args.redis_cli, stamp)) for i in host_items]

    failed = False
    with ThreadPoolExecutor(max_workers=min(4, len(by_host))) as pool:
        for host_results in pool.map(per_host, by_host.values()):
            for item, results in host_results:
                print(f'#{item["number"]} {item["node"]["host"]}:{item["node"]["port"]}')
                for step, state, detail in results:
                    print(f'  {MARKS[state]}  {step:<11} {detail}')
                    failed = failed or state == 'fail'
    print('Done. No node was restarted.' if not failed else 'Some steps failed, see above.')
    return 1 if failed else 0


MARKS = {'ok': 'PASS', 'warn': 'WARN', 'fail': 'FAIL'}


def cmd_check(args):
    discovery = rec.load_discovery(args.dir)
    rec.refresh_process_ids(discovery, get_password(), args.redis_cli)      # the saved ids may be stale
    runner = rec.Runner(args.ssh_user, local_hosts=[args.manager_ip] if args.manager_ip else [])
    report = rec.check_all(discovery, runner)
    for node, results in sorted(report.items(), key=lambda kv: (kv[0].rpartition(':')[0], int(kv[0].rpartition(':')[2]))):
        print(node)
        for name, state, detail in results:
            print(f'  {MARKS[state]}  {name:<14} {detail}')
    failed = rec.check_failed(report)
    counts = {s: sum(1 for r in report.values() for _, st, _ in r if st == s) for s in rec._STATES}
    print(f'{counts["ok"]} passed, {counts["warn"]} warnings, {counts["fail"]} failed.',
          'Fix the failures before going on.' if failed else 'Ready for the next phase.')
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dir', default=STAGING, help='staging directory (default: %(default)s)')
    parser.add_argument('--redis-cli', default='redis-cli', help='redis-cli binary (default: from PATH)')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('discover', help='read the cluster (read-only)')
    p.add_argument('--seed', required=True, help='any node, host:port')
    p.set_defaults(func=cmd_discover)
    p = sub.add_parser('generate', help='write pareConfig.py and pareNodeList.py into the staging directory')
    p.add_argument('--ssh-user', required=True, help='the OS user Paredicma uses over ssh (pareOSUser)')
    p.add_argument('--project', help='project name (default: derived from the data directory)')
    p.add_argument('--manager-ip', help='address of this manager host (default: detected)')
    p.add_argument('--web-port', type=int, default=8000)
    p.add_argument('--cpu-cores', help='CPU cores to pin every node to, e.g. 1,2 (default: no pinning)')
    p.set_defaults(func=cmd_generate)
    p = sub.add_parser('check', help='permission and data-file pre-flight on every server (read-only)')
    p.add_argument('--ssh-user', required=True, help='the OS user Paredicma uses over ssh (pareOSUser)')
    p.add_argument('--manager-ip', help='address of this manager host, so it is not reached over ssh')
    p.set_defaults(func=cmd_check)
    p = sub.add_parser('plan', help='regenerate the configs and compare them with the live nodes (read-only)')
    p.set_defaults(func=cmd_plan)
    p = sub.add_parser('apply', help='install the configs and recreate nodes.conf (no restart)')
    p.add_argument('--ssh-user', required=True)
    p.add_argument('--manager-ip')
    p.add_argument('--yes', action='store_true', help='do not ask for confirmation')
    p.set_defaults(func=cmd_apply)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (rec.RecoverError, rec.sec.InputError) as e:
        print('ERROR:', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
