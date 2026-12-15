# !/usr/bin/python
#paredicma webview v1.0
#date: 27.02.2024
#author: alperyz

import os
import re
import shlex
import shutil
import subprocess
import urllib.error
import urllib.request
import traceback

import pareSecurity as sec
from pareNodeList import *
from pareConfig import *
from pareFunc import *

import socket
from subprocess import getstatusoutput
from time import sleep
import sys


# download.redis.io refuses Python's default User-Agent, so the download names itself
DOWNLOAD_HEADERS = {'User-Agent': 'paredicma'}

version_control_restart_in_progress = False
version_control_restart_node = None


def set_version_control_restart_state(in_progress, node_address=None):
    global version_control_restart_in_progress, version_control_restart_node
    version_control_restart_in_progress = in_progress
    version_control_restart_node = node_address if in_progress else None


def get_version_control_restart_state():
    return version_control_restart_in_progress, version_control_restart_node


def is_local_server(serverIP):
    """
    Comprehensive check if a server IP refers to the local machine.
    
    This function checks multiple conditions to determine if an IP address
    refers to the local server where the application is running:
    1. Direct match with configured pareServerIp
    2. Localhost addresses (127.0.0.1, localhost)
    3. Match with any local network interface IP addresses
    
    Args:
        serverIP: The IP address or hostname to check
        
    Returns:
        True if the IP refers to the local server, False otherwise
    """
    # Check if it matches the configured server IP
    if serverIP == pareServerIp:
        return True
    
    # Check for localhost addresses
    if serverIP in ['127.0.0.1', 'localhost', '::1']:
        return True
    
    # Get all local IP addresses from network interfaces
    try:
        # Get the hostname
        hostname = socket.gethostname()
        
        # Get all IP addresses associated with the hostname
        local_ips = socket.gethostbyname_ex(hostname)[2]
        
        # Also add the result of gethostbyname for the hostname
        local_ips.append(socket.gethostbyname(hostname))
        
        # Check if serverIP matches any local IP
        if serverIP in local_ips:
            return True
            
        # Additional check: try to resolve the serverIP and compare
        try:
            # If serverIP is a hostname, resolve it
            resolved_ip = socket.gethostbyname(serverIP)
            if resolved_ip in local_ips or resolved_ip == pareServerIp:
                return True
        except socket.gaierror:
            # If we can't resolve, continue with other checks
            pass
            
    except Exception as e:
        # If we can't determine local IPs, fall back to pareServerIp check only
        print(f"Warning: Could not determine local IPs: {e}")
        pass
    
    return False


MONITOR_BASE_CSS = """
<style>
.node-list, .section-toolbar { --nl-card:#fff; --nl-border:#d9d9d9; --nl-chip:#f4f6f8; --nl-chip-border:#e0e0e0; --nl-text:#2b2b2b;
             --nl-muted:#5a5a5a; --nl-bar:#e3f2fd; --nl-head1:#2196F3; --nl-head2:#1976D2; --nl-down-bg:#ffebee;
             --nl-down-border:#ffcdd2; --nl-down-text:#c62828; --nl-unk-bg:#f5f5f5; --nl-unk-border:#e0e0e0; }
@media (prefers-color-scheme: dark) {
  html:not([data-theme="light"]) .node-list, html:not([data-theme="light"]) .section-toolbar { --nl-card:#1e1e1e; --nl-border:#444; --nl-chip:#2a2a2a; --nl-chip-border:#444;
             --nl-text:#e8e8e8; --nl-muted:#aaa; --nl-bar:#1a3a5c; --nl-head1:#1565C0; --nl-head2:#0D47A1;
             --nl-down-bg:#2d1a1a; --nl-down-border:#5c2828; --nl-down-text:#ef9a9a; --nl-unk-bg:#252525; --nl-unk-border:#444; }
}
html[data-theme="dark"] .node-list, html[data-theme="dark"] .section-toolbar { --nl-card:#1e1e1e; --nl-border:#444; --nl-chip:#2a2a2a; --nl-chip-border:#444;
             --nl-text:#e8e8e8; --nl-muted:#aaa; --nl-bar:#1a3a5c; --nl-head1:#1565C0; --nl-head2:#0D47A1;
             --nl-down-bg:#2d1a1a; --nl-down-border:#5c2828; --nl-down-text:#ef9a9a; --nl-unk-bg:#252525; --nl-unk-border:#444; }
.node-list { font-size: 0.9em; color: var(--nl-text); }
.nl-summary { display:flex; gap:18px; padding:6px 12px; background:var(--nl-bar); border-radius:6px; margin-bottom:8px; flex-wrap:wrap; }
.nl-summary b { font-size:1.15em; margin-right:4px; }
.section-toolbar .nl-summary { margin-bottom:0; flex:1; }   /* the bar sits in the toolbar next to the refresh button */
.nl-chip { display:inline-flex; align-items:center; gap:6px; padding:2px 8px; border:1px solid var(--nl-chip-border);
           border-left:3px solid #4CAF50; border-radius:4px; background:var(--nl-chip); color:var(--nl-text); }
.nl-chip small { font-family:monospace; color:var(--nl-muted); }
.nl-none { color:var(--nl-muted); font-style:italic; padding:1px 2px; }
.nl-copy { cursor:pointer; }
.nl-copy:hover { text-decoration:underline; }
.nl-table { width:100%; border-collapse:collapse; margin:0; }
.nl-table th { text-align:left; padding:3px 8px; border-bottom:1px solid var(--nl-border); font-size:.85em; color:var(--nl-muted); }
.nl-table td { padding:3px 8px; border-bottom:1px solid var(--nl-chip-border); vertical-align:middle; }
.nl-table tr:hover td { background:var(--nl-chip); }
.nl-table .num { text-align:right; white-space:nowrap; }
.nl-table td.num { font-family:monospace; font-size:.9em; }   /* the numbers, not the column headers */
.nl-table code, .nl-table .mono, .nl-table .nl-chip { font-family:monospace; font-size:.9em; }   /* same font for every address in a table */
.nl-table .nl-chip { padding:1px 6px; }
.nl-role { font-size:.8em; font-weight:bold; padding:1px 6px; border-radius:3px; color:#fff; }
.nl-role.m { background:#2196F3; } .nl-role.s { background:#4CAF50; } .nl-role.x { background:#9e9e9e; }
.nl-meter { display:inline-block; vertical-align:middle; width:70px; height:8px; background:var(--nl-chip-border); border-radius:4px; overflow:hidden; margin-right:6px; }
.nl-meter span { display:block; height:100%; }
.nl-status { display:flex; flex-wrap:wrap; gap:6px; margin:6px 0; }
.nl-status .ok { border-left-color:#4CAF50; } .nl-status .bad { border-left-color:#f44336; }
.nl-raw { margin-top:8px; } .nl-raw summary { cursor:pointer; color:var(--nl-muted); }
.nl-raw pre { font-size:11px; max-height:300px; overflow:auto; background:var(--nl-chip); padding:6px 8px; border-radius:4px; margin:4px 0 0; }
</style>
"""

NODE_LIST_CSS = MONITOR_BASE_CSS + """
<style>
.nl-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(330px, 1fr)); gap:8px; }
.nl-card { border:1px solid var(--nl-border); border-radius:6px; background:var(--nl-card); overflow:hidden; }
.nl-head { display:flex; align-items:center; gap:8px; padding:4px 10px; color:#fff;
           background:linear-gradient(135deg, var(--nl-head1) 0%, var(--nl-head2) 100%); }
.nl-addr { font-weight:bold; text-shadow:0 1px 1px rgba(0,0,0,.25); }
.nl-id { font-family:monospace; font-size:.85em; opacity:.92; }
.nl-slots { margin-left:auto; font-size:.82em; background:rgba(255,255,255,.22); padding:1px 7px; border-radius:4px; white-space:nowrap; }
.nl-replicas { display:flex; flex-wrap:wrap; gap:5px; padding:5px 8px; }
.nl-problem { margin-top:8px; padding:6px 10px; border-radius:6px; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
.nl-down { background:var(--nl-down-bg); border:1px solid var(--nl-down-border); }
.nl-down b { color:var(--nl-down-text); }
.nl-down .nl-chip { border-left-color:#f44336; }
.nl-unknown { background:var(--nl-unk-bg); border:1px solid var(--nl-unk-border); }
.nl-unknown .nl-chip { border-left-color:#9e9e9e; }
</style>
"""

PING_CSS = MONITOR_BASE_CSS + """
<style>
.ping-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(300px, 1fr)); gap:6px; }
.pn-server { display:flex; align-items:center; gap:8px; flex-wrap:wrap; padding:4px 10px; border:1px solid var(--nl-border);
             border-radius:6px; background:var(--nl-card); }
.pn-server.pn-bad { border-color:var(--nl-down-border); background:var(--nl-down-bg); }
.pn-ip { font-weight:bold; min-width:8.5em; }
.pn-ports { display:flex; flex-wrap:wrap; gap:5px; }
.pn-ok { border-left-color:#4CAF50; }
.pn-ok .pn-mark { color:#4CAF50; }
.pn-fail { border-left-color:#f44336; }
.pn-fail .pn-mark { color:#f44336; font-weight:bold; }
.pn-gray { border-left-color:#9e9e9e; }
.pn-gray .pn-mark { color:#9e9e9e; font-weight:bold; }
</style>
"""


# ---------------------------------------------------------------------------
# Monitor sections 6 and 7 and 5: data collection (concurrent) and compact HTML
# ---------------------------------------------------------------------------
def human_bytes(number):
    """1536 -> '1.5 KB'"""
    value = float(number)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024 or unit == 'TB':
            return f'{value:.0f} {unit}' if unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024


def _each_active_node(nodes, work):
    """Run work(ip, port) for every active node at the same time. Returns the results in node list order."""
    from concurrent.futures import ThreadPoolExecutor
    active = [(node[0][0], node[1][0]) for node in nodes if node[4]]
    if not active:
        return []
    with ThreadPoolExecutor(max_workers=min(16, len(active))) as pool:
        return list(pool.map(lambda address: work(address[0], address[1]), active))


def cluster_states_wv(nodes, ping=None, query=None):
    """[(ip, port, state)] with state 'ok', 'fail', another cluster_state text, or 'unreachable'."""
    ping = ping or pingredisNode
    query = query or redisCliQuery

    def work(ip, port):
        if not ping(ip, port):
            return ip, port, 'unreachable'
        status, output = query(ip, port, ['cluster', 'info'], grep=['cluster_state'])
        match = re.search(r'cluster_state:(\S+)', output or '')
        return ip, port, (match.group(1) if match else 'unreachable')
    return _each_active_node(nodes, work)


def cluster_state_html_wv(results):
    """Compact HTML for Monitor "Cluster State Info": counts bar plus a check or cross per node, grouped by server."""
    ok = sum(1 for _, _, s in results if s == 'ok')
    unreachable = sum(1 for _, _, s in results if s == 'unreachable')
    bad = len(results) - ok - unreachable
    servers = {}
    for ip, port, state in results:
        servers.setdefault(str(ip), []).append((str(port), state))
    html = PING_CSS + '<div class="node-list">'
    html += (f'<div class="nl-summary"><span><b style="color:#4CAF50">{ok}</b>ok</span>'
             f'<span><b style="color:#f44336">{bad}</b>not ok</span>'
             f'<span><b style="color:#9e9e9e">{unreachable}</b>unreachable</span></div>')
    html += '<div class="ping-grid">'
    for ip, ports in sorted(servers.items(), key=lambda item: (all(s == 'ok' for _, s in item[1]), item[0])):
        chips = ''
        for port, state in sorted(ports, key=lambda p: (len(p[0]), p[0])):
            if state == 'ok':
                css, mark, title = 'pn-ok', '✓', 'cluster_state:ok'
            elif state == 'unreachable':
                css, mark, title = 'pn-gray', '?', 'unreachable'
            else:
                css, mark, title = 'pn-fail', '✕', f'cluster_state:{state}'
            chips += (f'<span class="nl-chip {css}" title="{sec.esc(title)}"><span class="pn-mark">{mark}</span>{sec.esc(port)}'
                      + (f'<small>{sec.esc(state)}</small>' if state not in ('ok', 'unreachable') else '') + '</span>')
        has_problem = any(s != 'ok' for _, s in ports)
        html += (f'<div class="pn-server{" pn-bad" if has_problem else ""}"><span class="pn-ip">{sec.esc(ip)}</span>'
                 f'<span class="pn-ports">{chips}</span></div>')
    if not servers:
        html += '<span class="nl-none">No active nodes in the node list.</span>'
    return html + '</div></div>'


def memory_rows_wv(nodes, ping=None, query=None):
    """[{'address', 'role' ('master'/'slave'/'unknown'/'down'), 'used', 'max'}] for the active nodes (bytes; max 0 = no limit)."""
    ping = ping or pingredisNode
    query = query or redisCliQuery

    def number(pattern, text):
        match = re.search(pattern, text or '', re.M)
        return int(match.group(1)) if match else None

    def work(ip, port):
        row = {'address': f'{ip}:{port}', 'role': 'down', 'used': None, 'max': None}
        if not ping(ip, port):
            return row
        status, memory = query(ip, port, ['info', 'memory'])
        used, limit = number(r'^used_memory:(\d+)', memory), number(r'^maxmemory:(\d+)', memory)
        _, replication = query(ip, port, ['info', 'replication'])
        role = re.search(r'^role:(\w+)', replication or '', re.M)
        row.update(role={'master': 'master', 'slave': 'slave'}.get(role.group(1) if role else '', 'unknown'),
                   used=used, max=limit)
        return row
    return _each_active_node(nodes, work)


def memory_usage_html_wv(rows):
    """Compact HTML for Monitor "Memory Usage": one table (masters, replicas, down) and a bar with the master totals."""
    def usage(row):
        return (row['used'] / row['max'] * 100) if row['used'] is not None and row['max'] else None

    def colour(percent):
        return '#4CAF50' if percent < 70 else '#FFC107' if percent < 85 else '#F44336'

    order = {'master': 0, 'slave': 1, 'unknown': 2, 'down': 3}
    rows = sorted(rows, key=lambda r: (order.get(r['role'], 2), r['address']))
    masters = [r for r in rows if r['role'] == 'master' and r['used'] is not None]
    used = sum(r['used'] for r in masters)
    limit = sum(r['max'] or 0 for r in masters)
    percent = (used / limit * 100) if limit else None
    down = sum(1 for r in rows if r['role'] == 'down')

    html = NODE_LIST_CSS + '<div class="node-list">'
    html += '<div class="nl-summary">'
    if percent is not None:
        html += (f'<span><b style="color:{colour(percent)}">{percent:.0f}%</b>of master memory '
                 f'({human_bytes(used)} / {human_bytes(limit)})</span>')
    else:
        html += f'<span><b>{human_bytes(used)}</b>used by masters (no limit set)</span>'
    html += f'<span><b>{len(rows)}</b>nodes</span><span><b style="color:#f44336">{down}</b>down</span></div>'
    html += '<table class="nl-table"><tr><th>Node</th><th>Role</th><th class="num">Used</th><th class="num">Max</th><th>Usage</th></tr>'
    for row in rows:
        role_class = {'master': 'm', 'slave': 's'}.get(row['role'], 'x')
        role_text = {'master': 'master', 'slave': 'replica', 'down': 'down'}.get(row['role'], '?')
        if row['role'] == 'down' or row['used'] is None:
            html += (f'<tr><td class="mono">{sec.esc(row["address"])}</td><td><span class="nl-role x">{role_text}</span></td>'
                     f'<td colspan="3" class="nl-none">{"not responding" if row["role"] == "down" else "no memory information"}</td></tr>')
            continue
        p = usage(row)
        meter = (f'<span class="nl-meter"><span style="width:{min(p, 100):.0f}%;background:{colour(p)}"></span></span>'
                 f'<span class="mono" style="color:{colour(p)}">{p:.0f}%</span>') if p is not None else '<span class="nl-none">no limit</span>'
        html += (f'<tr><td class="mono">{sec.esc(row["address"])}</td><td><span class="nl-role {role_class}">{role_text}</span></td>'
                 f'<td class="num">{human_bytes(row["used"])}</td>'
                 f'<td class="num">{human_bytes(row["max"]) if row["max"] else "–"}</td><td>{meter}</td></tr>')
    return html + '</table></div>'


def slot_info_html_wv(cluster_nodes_output, check_output):
    """
    Compact HTML for Monitor "Slot Info", from CLUSTER NODES and `redis-cli --cluster check`:
    status chips, one table row per master (slot range, slots, keys, replicas) and the raw check output folded away.
    """
    strip = lambda text: re.sub(r'\x1b\[[0-9;]*m', '', str(text or ''))
    check = strip(check_output)
    masters, replicas = {}, []
    for parts in (l.split() for l in str(cluster_nodes_output).strip().split('\n')):
        if len(parts) < 8 or 'fail' in parts[2] or 'disconnected' in parts[7]:
            continue
        if 'master' in parts[2]:
            masters[parts[0]] = {'id': parts[0], 'address': parts[1].split('@')[0],
                                 'ranges': ' '.join(p for p in parts[8:] if '-' in p or p.isdigit()), 'keys': None, 'slots': None, 'replicas': []}
        elif 'slave' in parts[2]:
            replicas.append((parts[0], parts[1].split('@')[0], parts[3]))
    for rid, address, master_id in replicas:
        if master_id in masters:
            masters[master_id]['replicas'].append((rid, address))
    for address, short_id, keys, slots in re.findall(r'^(\S+) \((\w+)\.\.\.\) -> (\d+) keys \| (\d+) slots', check, re.M):
        for master in masters.values():
            if master['address'] == address:
                master['keys'], master['slots'] = int(keys), int(slots)

    ok_lines = re.findall(r'^\[OK\] (.+)$', check, re.M)
    err_lines = re.findall(r'^\[(?:ERR|WARNING)\] (.+)$', check, re.M)
    total_keys = sum(m['keys'] or 0 for m in masters.values())
    total_slots = sum(m['slots'] or 0 for m in masters.values())

    def first_slot(master):
        match = re.match(r'(\d+)', master['ranges'])
        return int(match.group(1)) if match else 10 ** 6

    html = NODE_LIST_CSS + '<div class="node-list">'
    html += (f'<div class="nl-summary"><span><b style="color:#2196F3">{len(masters)}</b>masters</span>'
             f'<span><b style="color:#4CAF50">{len(replicas)}</b>replicas</span>'
             f'<span><b>{total_slots}</b>slots</span><span><b>{total_keys}</b>keys</span></div>')
    chips = ''.join(f'<span class="nl-chip ok"><span class="pn-mark" style="color:#4CAF50">✓</span>{sec.esc(t)}</span>' for t in ok_lines
                    if not re.match(r'\d+ keys in', t))
    chips += ''.join(f'<span class="nl-chip bad"><span class="pn-mark" style="color:#f44336">✕</span>{sec.esc(t)}</span>' for t in err_lines)
    if chips:
        html += f'<div class="nl-status">{chips}</div>'
    html += '<table class="nl-table"><tr><th>Master</th><th>Slot range</th><th class="num">Slots</th><th class="num">Keys</th><th>Replicas</th><th>ID</th></tr>'
    for master in sorted(masters.values(), key=lambda m: (first_slot(m), m['address'])):
        reps = ''.join(f'<span class="nl-chip nl-copy" data-id="{sec.esc(rid)}" title="{sec.esc(rid)} (click to copy)">{sec.esc(addr)}</span> '
                       for rid, addr in sorted(master['replicas'], key=lambda r: r[1])) or '<span class="nl-none">none</span>'
        html += (f'<tr><td class="mono">{sec.esc(master["address"])}</td><td class="mono">{sec.esc(master["ranges"]) or "–"}</td>'
                 f'<td class="num">{"–" if master["slots"] is None else master["slots"]}</td>'
                 f'<td class="num">{"–" if master["keys"] is None else master["keys"]}</td><td>{reps}</td>'
                 f'<td><span class="mono nl-copy" data-id="{sec.esc(master["id"])}" title="{sec.esc(master["id"])} (click to copy)">{sec.esc(master["id"][:8])}…</span></td></tr>')
    html += '</table>'
    if check.strip():
        html += f'<details class="nl-raw"><summary>redis-cli cluster check output</summary><pre>{sec.esc(check.strip())}</pre></details>'
    return html + '</div>'



def ping_active_nodes_wv(nodes, ping=None):
    """
    Ping the active nodes of a node list at the same time (a node that does not answer costs a few seconds,
    not a few seconds each). Returns [(ip, port, answered)] in node list order.
    """
    from concurrent.futures import ThreadPoolExecutor
    ping = ping or pingredisNode
    active = [(node[0][0], node[1][0]) for node in nodes if node[4]]
    if not active:
        return []
    with ThreadPoolExecutor(max_workers=min(16, len(active))) as pool:
        answers = list(pool.map(lambda address: bool(ping(address[0], address[1])), active))
    return [(ip, port, ok) for (ip, port), ok in zip(active, answers)]


def ping_nodes_html_wv(ping_results):
    """
    Compact HTML for the Monitor "Ping Nodes" section. ping_results is a list of (ip, port, ok).
    One small card per server with its ports as chips (a check or a cross, not only a colour);
    servers with a problem come first.
    """
    servers = {}
    for ip, port, ok in ping_results:
        servers.setdefault(str(ip), []).append((str(port), bool(ok)))
    ok_count = sum(1 for _, _, ok in ping_results if ok)
    bad_count = len(ping_results) - ok_count

    html = PING_CSS + '<div class="node-list">'
    html += (f'<div class="nl-summary"><span><b style="color:#4CAF50">{ok_count}</b>OK</span>'
             f'<span><b style="color:#f44336">{bad_count}</b>not OK</span>'
             f'<span><b>{len(servers)}</b>servers</span></div>')
    html += '<div class="ping-grid">'
    for ip, ports in sorted(servers.items(), key=lambda item: (all(ok for _, ok in item[1]), item[0])):
        bad = any(not ok for _, ok in ports)
        chips = ''.join(
            f'<span class="nl-chip {"pn-ok" if ok else "pn-fail"}" title="{"OK" if ok else "NOT OK"}">'
            f'<span class="pn-mark">{"✓" if ok else "✕"}</span>{sec.esc(port)}</span>'
            for port, ok in sorted(ports, key=lambda p: (len(p[0]), p[0])))
        html += (f'<div class="pn-server{" pn-bad" if bad else ""}"><span class="pn-ip">{sec.esc(ip)}</span>'
                 f'<span class="pn-ports">{chips}</span></div>')
    if not servers:
        html += '<span class="nl-none">No active nodes in the node list.</span>'
    return html + '</div></div>'


def node_list_html_wv(cluster_nodes_output):
    """
    Compact HTML for the Monitor "List Nodes" section, built from the CLUSTER NODES output:
    one two-line card per master (address and slot range, replicas as inline chips), and one-line lists for
    down and unknown nodes. Node IDs are shortened; the full ID is in the tooltip and is copied on click.
    """
    masters, down_nodes, unknown_nodes = {}, [], []
    lines = [l.split() for l in str(cluster_nodes_output).strip().split('\n')]
    lines = [p for p in lines if len(p) >= 8]

    def failed(parts):
        return 'fail' in parts[2] or 'disconnected' in parts[7]

    for parts in lines:                      # masters first
        if 'master' in parts[2] and not failed(parts):
            slots = ' '.join(p for p in parts[8:] if '-' in p or p.isdigit())
            masters[parts[0]] = {'address': parts[1].split('@')[0], 'node_id': parts[0], 'slots': slots, 'replicas': []}

    for parts in lines:                      # then replicas, down and unknown nodes
        node_id, address, role = parts[0], parts[1].split('@')[0], parts[2]
        is_master, is_slave = 'master' in role, 'slave' in role
        if failed(parts):
            master_id = parts[3] if is_slave and parts[3] != '-' else None
            down_nodes.append({'address': address, 'node_id': node_id, 'master_id': master_id,
                               'role': 'slave' if is_slave else 'master' if is_master else 'unknown'})
        elif is_slave:
            if parts[3] in masters:
                masters[parts[3]]['replicas'].append({'address': address, 'node_id': node_id})
        elif not is_master:
            unknown_nodes.append({'address': address, 'node_id': node_id})

    def short(node_id):
        return sec.esc(node_id[:8]) + '…'

    def first_slot(master):
        match = re.match(r'(\d+)', master['slots'])
        return int(match.group(1)) if match else 10 ** 6

    html = NODE_LIST_CSS + '<div class="node-list">'
    html += (f'<div class="nl-summary"><span><b style="color:#2196F3">{len(masters)}</b>masters</span>'
             f'<span><b style="color:#4CAF50">{sum(len(m["replicas"]) for m in masters.values())}</b>replicas</span>'
             f'<span><b style="color:#f44336">{len(down_nodes)}</b>down</span></div>')
    html += '<div class="nl-grid">'
    for master in sorted(masters.values(), key=lambda m: (first_slot(m), m['address'])):
        chips = ''.join(
            f'<span class="nl-chip nl-copy" data-id="{sec.esc(r["node_id"])}" title="{sec.esc(r["node_id"])} (click to copy)">'
            f'↳ {sec.esc(r["address"])}<small>{short(r["node_id"])}</small></span>'
            for r in sorted(master['replicas'], key=lambda r: r['address'])
        ) or '<span class="nl-none">no replicas</span>'
        html += (f'<div class="nl-card"><div class="nl-head">'
                 f'<span class="nl-addr">🔷 {sec.esc(master["address"])}</span>'
                 f'<span class="nl-id nl-copy" data-id="{sec.esc(master["node_id"])}" title="{sec.esc(master["node_id"])} (click to copy)">{short(master["node_id"])}</span>'
                 f'<span class="nl-slots">{sec.esc(master["slots"]) if master["slots"] else "No slots"}</span></div>'
                 f'<div class="nl-replicas">{chips}</div></div>')
    html += '</div>'

    if down_nodes:
        chips = ''
        for node in down_nodes:
            note = (f' (was replica of {short(node["master_id"])})' if node['role'] == 'slave' and node['master_id']
                    else ' (was master)' if node['role'] == 'master' else '')
            chips += (f'<span class="nl-chip nl-copy" data-id="{sec.esc(node["node_id"])}" title="{sec.esc(node["node_id"])} (click to copy)">'
                      f'{sec.esc(node["address"])}<small>{short(node["node_id"])}{note}</small></span>')
        html += f'<div class="nl-problem nl-down"><b>❌ Down ({len(down_nodes)})</b>{chips}</div>'
    if unknown_nodes:
        chips = ''.join(
            f'<span class="nl-chip nl-copy" data-id="{sec.esc(n["node_id"])}" title="{sec.esc(n["node_id"])} (click to copy)">'
            f'{sec.esc(n["address"])}<small>{short(n["node_id"])}</small></span>' for n in unknown_nodes)
        html += f'<div class="nl-problem nl-unknown"><b>❓ Unknown ({len(unknown_nodes)})</b>{chips}</div>'
    return html + '</div>'



def nodeInfo_wv(redisNode, cmd):
    nodeIP, nodePort = sec.split_node(redisNode)
    cmd = sec.valid_choice(cmd, sec.INFO_SECTIONS, 'info section', lower=True)
    retVal = 'Unknown'

    if pingServer(nodeIP):
        listStatus, listResponse = runArgs(redisCliArgs(nodeIP, nodePort, ['info', cmd]))
        if listStatus == 0:
            response_lines = [sec.esc(line) for line in listResponse.split('\n')]
            html_response = "<br>".join(response_lines)  # Convert each line to HTML format
            retVal = html_response
        else:
            retVal = f"<span style='color: red;'>!!! No Information or Connection Problem !!!</span>"
    else:
        retVal = f"<span style='color: orange;'>!!! Server Unreachable !!!</span>"

    return retVal


def serverInfo_wv(serverIP):
    # Ping the server to check if it's reachable
    if pingServer(serverIP):
        try:
            server_name = socket.gethostbyaddr(serverIP)[0]
        except socket.herror:
            server_name = "Unknown"  # Handle the case where hostname lookup fails

        # Check if it's local server or SSH is available
        if is_local_server(serverIP):
            html_content = f"""
            <style>
                .server-info-panel {{
                    background: #f9f9f9;
                    border: 1px solid #ddd;
                    border-radius: 6px;
                    padding: 12px 14px;
                }}
                .server-info-panel h2,
                .server-info-panel h3 {{
                    color: inherit;
                }}
                .server-info-line {{
                    margin: 0.25rem 0;
                    color: #4a4a4a;
                }}
                .server-info-master {{ color: #3d6fb4; }}
                .server-info-slave {{ color: #5b6f8a; }}
                .server-info-down {{ color: #b35a5a; }}
                .server-info-unknown {{ color: #9a7b39; }}
                @media (prefers-color-scheme: dark) {{
                    .server-info-panel {{
                        background: #1e1e1e;
                        border-color: #444;
                    }}
                    .server-info-line {{ color: #c8c8c8; }}
                    .server-info-master {{ color: #7aa7d8; }}
                    .server-info-slave {{ color: #93a4b8; }}
                    .server-info-down {{ color: #d08a8a; }}
                    .server-info-unknown {{ color: #c9af6a; }}
                }}
                html[data-theme="dark"] .server-info-panel {{
                    background: #1e1e1e;
                    border-color: #444;
                }}
                html[data-theme="dark"] .server-info-line {{ color: #c8c8c8; }}
                html[data-theme="dark"] .server-info-master {{ color: #7aa7d8; }}
                html[data-theme="dark"] .server-info-slave {{ color: #93a4b8; }}
                html[data-theme="dark"] .server-info-down {{ color: #d08a8a; }}
                html[data-theme="dark"] .server-info-unknown {{ color: #c9af6a; }}
                html[data-theme="light"] .server-info-panel {{
                    background: #f9f9f9;
                    border-color: #ddd;
                }}
                html[data-theme="light"] .server-info-line {{ color: #4a4a4a; }}
                html[data-theme="light"] .server-info-master {{ color: #3d6fb4; }}
                html[data-theme="light"] .server-info-slave {{ color: #5b6f8a; }}
                html[data-theme="light"] .server-info-down {{ color: #b35a5a; }}
                html[data-theme="light"] .server-info-unknown {{ color: #9a7b39; }}
            </style>
            <h2>Server Information ({sec.esc(serverIP)} - {server_name})</h2>
            <h3>CPU Cores</h3>
            <pre>{getcmdOutput_wv(serverIP, "numactl --hardware")}</pre>
            <h3>Memory Usage</h3>
            <pre>{getcmdOutput_wv(serverIP, "free -g")}</pre>
            <h3>Disk Usage</h3>
            <pre>{getcmdOutput_wv(serverIP, "df -h")}</pre>
            <h3>Redis Nodes</h3>
            {getredisnodeInfo_wv(serverIP)}
            """
        elif is_ssh_available(serverIP):
            html_content = f"""
            <style>
                .server-info-panel {{
                    background: #f9f9f9;
                    border: 1px solid #ddd;
                    border-radius: 6px;
                    padding: 12px 14px;
                }}
                .server-info-panel h2,
                .server-info-panel h3 {{
                    color: inherit;
                }}
                .server-info-line {{
                    margin: 0.25rem 0;
                    color: #4a4a4a;
                }}
                .server-info-master {{ color: #3d6fb4; }}
                .server-info-slave {{ color: #5b6f8a; }}
                .server-info-down {{ color: #b35a5a; }}
                .server-info-unknown {{ color: #9a7b39; }}
                @media (prefers-color-scheme: dark) {{
                    .server-info-panel {{
                        background: #1e1e1e;
                        border-color: #444;
                    }}
                    .server-info-line {{ color: #c8c8c8; }}
                    .server-info-master {{ color: #7aa7d8; }}
                    .server-info-slave {{ color: #93a4b8; }}
                    .server-info-down {{ color: #d08a8a; }}
                    .server-info-unknown {{ color: #c9af6a; }}
                }}
                html[data-theme="dark"] .server-info-panel {{
                    background: #1e1e1e;
                    border-color: #444;
                }}
                html[data-theme="dark"] .server-info-line {{ color: #c8c8c8; }}
                html[data-theme="dark"] .server-info-master {{ color: #7aa7d8; }}
                html[data-theme="dark"] .server-info-slave {{ color: #93a4b8; }}
                html[data-theme="dark"] .server-info-down {{ color: #d08a8a; }}
                html[data-theme="dark"] .server-info-unknown {{ color: #c9af6a; }}
                html[data-theme="light"] .server-info-panel {{
                    background: #f9f9f9;
                    border-color: #ddd;
                }}
                html[data-theme="light"] .server-info-line {{ color: #4a4a4a; }}
                html[data-theme="light"] .server-info-master {{ color: #3d6fb4; }}
                html[data-theme="light"] .server-info-slave {{ color: #5b6f8a; }}
                html[data-theme="light"] .server-info-down {{ color: #b35a5a; }}
                html[data-theme="light"] .server-info-unknown {{ color: #9a7b39; }}
            </style>
            <h2>Server Information ({sec.esc(serverIP)} - {server_name})</h2>
            <h3>CPU Cores</h3>
            <pre>{getcmdOutput_wv(serverIP, "numactl --hardware")}</pre>
            <h3>Memory Usage</h3>
            <pre>{getcmdOutput_wv(serverIP, "free -g")}</pre>
            <h3>Disk Usage</h3>
            <pre>{getcmdOutput_wv(serverIP, "df -h")}</pre>
            <h3>Redis Nodes</h3>
            {getredisnodeInfo_wv(serverIP)}
            """
        else:
            html_content = f"<p> {sec.esc(serverIP)} SSH connection not working!</p>"
    else:
        html_content = f"<p> Server: {sec.esc(serverIP)} Unreachable !!!!</p>"

    return html_content


def getcmdOutput_wv(serverIP, command):
    """
    Execute a command on a server (local or remote).
    Uses direct execution for local server, SSH for remote servers.
    """
    if is_local_server(serverIP):
        status, output = subprocess.getstatusoutput(command)
    else:
        status, output = runArgs(sshArgs(serverIP, command))
    return output if status == 0 else f"Error executing command: {command}"


def getredisnodeInfo_wv(serverIP):
    redisnodeInfo = ""
    nodenumbers = getnodeNumbers(serverIP)

    for pareNode in pareNodes:
        if pareNode[0][0] == serverIP:
            portNumber = pareNode[1][0]
            if pareNode[4]:
                if pingServer(serverIP):
                    returnVal = slaveORMasterNode(serverIP, portNumber)
                    nodenumber = nodenumbers.pop(0)
                    if returnVal == 'M':
                        redisnodeInfo += f"<p class='server-info-line server-info-master'> Server IP: {sec.esc(serverIP)} | Node Number: {nodenumber} | Port: {sec.esc(portNumber)} | Status: UP</p>"
                    elif returnVal == 'S':
                        redisnodeInfo += f"<p class='server-info-line server-info-slave'> Server IP: {sec.esc(serverIP)} | Node Number: {nodenumber} | Port: {sec.esc(portNumber)} | Status: UP</p>"
                    else:
                        redisnodeInfo += f"<p class='server-info-line server-info-down'> Server IP: {sec.esc(serverIP)} | Node Number: {nodenumber} | Port: {sec.esc(portNumber)} | Status: DOWN</p>"
                else:
                    redisnodeInfo += f"<p class='server-info-line server-info-unknown'> Server IP: {sec.esc(serverIP)} | Node Number: {nodenumbers.pop(0)} | Port: {sec.esc(portNumber)} | Status: Unknown</p>"
    return redisnodeInfo


def slotInfo_wv(nodeIP, portNumber):
    try:
        html_content = f"""
        <h2 class="section-title">Cluster Information from RedisNode: {sec.esc(nodeIP)}:{sec.esc(portNumber)}</h2>
        """
        
        # Collect master nodes information and slot information
        try:
            master_nodes_output = redisCliOutput(nodeIP, portNumber, ['CLUSTER', 'NODES'], grep=['master'])

            # Get cluster check information for slots, keys and replicas
            check_output = subprocess.check_output(redisClusterArgs('check', f'{nodeIP}:{portNumber}')).decode()

            # Extract the summary information from the check output
            node_stats = {}  # Dictionary to store node stats keyed by node ID

            # Parse the cluster check output for stats
            for line in check_output.split('\n'):
                if '->' in line:
                    parts = line.split('->')
                    if len(parts) >= 2:
                        endpoint_part = parts[0].strip()
                        stats_part = parts[1].strip()

                        # Extract node ID (short form)
                        node_id_short = endpoint_part.split('(')[1].split('...')[0] if '(' in endpoint_part else ""

                        # Extract stats
                        keys = stats_part.split('|')[0].strip()
                        slots = stats_part.split('|')[1].strip()
                        slaves = stats_part.split('|')[2].strip() if len(stats_part.split('|')) > 2 else ""

                        # Store in dictionary with short node ID as key
                        node_stats[node_id_short] = {
                            'keys': keys,
                            'slots': slots,
                            'slaves': slaves
                        }

            # Now create the consolidated table
            html_content += '<h3 class="section-title" style="margin-top: 5px; margin-bottom: 2px;">Summary of Cluster</h3>'
            html_content += '<table class="cluster-info-table"><thead><tr><th>Node ID</th><th>Endpoint</th><th>Slot Range</th><th>Slots</th><th>Keys</th><th>Replicas</th></tr></thead><tbody>'

            # Process and merge information from both sources
            for line in master_nodes_output.strip().split('\n'):
                parts = line.split()
                if len(parts) >= 8:
                    node_id = parts[0]
                    endpoint = parts[1].split('@')[0]
                    slot_range = ' '.join([part for part in parts[8:] if '-' in part or part.isdigit()])

                    # Get stats from the node_stats dictionary using the node_id prefix
                    node_id_short = node_id[:8]  # Using first 8 chars as the shortened ID
                    stats = node_stats.get(node_id_short, {'keys': 'N/A', 'slots': 'N/A', 'slaves': 'N/A'})

                    # Truncate node_id to first 12 chars for compact display
                    node_id_display = node_id[:12] + '...' if len(node_id) > 12 else node_id
                    html_content += f'<tr><td><span class="node-id master-node" title="{sec.esc(node_id)}">{node_id_display}</span></td><td>{endpoint}</td><td>{slot_range}</td><td>{stats["slots"]}</td><td>{stats["keys"]}</td><td>{stats["slaves"]}</td></tr>'

            html_content += '</tbody></table>'
            
            # Format the status lines
            status_lines = []
            for line in check_output.split('\n'):
                if '[OK]' in line:
                    # Strip ANSI codes from status lines
                    clean_line = re.sub(r'\x1b\[[0-9;]*m', '', line)
                    status_lines.append(clean_line)

            if status_lines:
                html_content += "<div class='cluster-check'>"
                for line in status_lines:
                    html_content += f'<div class="status-ok">{line}</div>'
                html_content += "</div>"

            # Format the detailed information - keep the detailed node information section
            html_content += '<h3 class="section-title" style="margin-top: 20px; margin-bottom: 2px;">Detailed Cluster Status</h3>'
            html_content += '<div class="cluster-check" style="padding: 3px 5px;">'
            
            # Extract detailed node information from the check output
            detailed_info = []
            in_detail_section = False

            for line in check_output.split('\n'):
                # Strip ANSI escape codes for detection but keep original line
                clean_line = re.sub(r'\x1b\[[0-9;]*m', '', line)
                if '>>>' in clean_line:
                    in_detail_section = True
                if in_detail_section:
                    detailed_info.append(line)

            # Master and slave tables
            master_nodes = []
            slave_nodes = []
            
            current_node = {}
            for i, line in enumerate(detailed_info):
                # Strip ANSI codes and whitespace for pattern matching
                clean_line = re.sub(r'\x1b\[[0-9;]*m', '', line)
                stripped_line = clean_line.strip()
                # Check for master or slave node lines (they may be indented)
                if stripped_line.startswith('M:') or stripped_line.startswith('S:'):
                    if current_node:  # Save previous node if any
                        if current_node['type'] == 'M':
                            master_nodes.append(current_node)
                        else:
                            slave_nodes.append(current_node)
                    
                    # Start new node
                    node_type = 'M' if stripped_line.startswith('M:') else 'S'
                    parts = stripped_line[2:].strip().split()
                    if len(parts) >= 2:
                        node_id = parts[0]
                        endpoint = parts[1]
                        current_node = {'type': node_type, 'id': node_id, 'endpoint': endpoint, 'slots': '', 'replicas': '', 'replicates': ''}
                
                elif 'slots:' in stripped_line and current_node:
                    current_node['slots'] = stripped_line
                
                elif 'additional replica' in stripped_line and current_node:
                    current_node['replicas'] = stripped_line
                
                elif 'replicates' in stripped_line and current_node:
                    current_node['replicates'] = stripped_line
            
            # Add the last node
            if current_node:
                if current_node['type'] == 'M':
                    master_nodes.append(current_node)
                else:
                    slave_nodes.append(current_node)
            
            # Format master nodes
            html_content += '<h4 style="margin: 0 0 2px 0; font-size: 14px;">Master Nodes</h4>'
            html_content += '<table class="cluster-info-table"><thead><tr><th>Node ID</th><th>Endpoint</th><th>Slots</th><th>Replicas</th></tr></thead><tbody>'
            
            for node in master_nodes:
                slots_display = node['slots'].replace('slots:', '').strip()
                replicas_display = node['replicas'].replace('additional ', '').strip()
                # Truncate node_id to first 12 chars for compact display
                node_id_display = node['id'][:12] + '...' if len(node['id']) > 12 else node['id']
                html_content += f'<tr><td><span class="node-id master-node" title="{node["id"]}">{node_id_display}</span></td><td>{node["endpoint"]}</td><td>{slots_display}</td><td>{replicas_display}</td></tr>'
            
            html_content += '</tbody></table>'
            
            # Format slave nodes
            html_content += '<h4 style="margin: 8px 0 2px 0; font-size: 14px;">Replica Nodes</h4>'
            html_content += '<table class="cluster-info-table"><thead><tr><th>Node ID</th><th>Endpoint</th><th>Slots</th><th>Replicates</th></tr></thead><tbody>'
            
            for node in slave_nodes:
                slots_display = node['slots'].replace('slots:', '').strip()
                replicates_display = node['replicates'].replace('replicates', '').strip()
                # Truncate node_ids to first 12 chars for compact display
                node_id_display = node['id'][:12] + '...' if len(node['id']) > 12 else node['id']
                replicates_id_display = replicates_display[:12] + '...' if len(replicates_display) > 12 else replicates_display
                html_content += f'<tr><td><span class="node-id slave-node" title="{node["id"]}">{node_id_display}</span></td><td>{node["endpoint"]}</td><td>{slots_display}</td><td><span class="node-id" title="{replicates_display}">{replicates_id_display}</span></td></tr>'
            
            html_content += '</tbody></table>'
            
            # Format the closing checks and status - with proper colors
            html_content += '<div style="font-family: monospace; font-size: 12px; line-height: 1.4; margin-top: 15px;">'
            
            for line in detailed_info:
                # Strip ANSI codes for display
                clean_line = re.sub(r'\x1b\[[0-9;]*m', '', line)
                
                if not clean_line.strip():
                    continue
                    
                # Color-code based on content
                if '[OK]' in clean_line:
                    html_content += f'<div style="color: #2dce89; font-weight: bold;">{clean_line}</div>'
                elif '[ERR]' in clean_line:
                    html_content += f'<div style="color: red; font-weight: bold;">{clean_line}</div>'
                elif '>>>' in clean_line:
                    html_content += f'<div style="color: #6c757d; font-weight: bold; margin-top: 5px;">{clean_line}</div>'
                elif clean_line.strip().startswith('M:'):
                    html_content += f'<div style="color: #007bff; font-weight: bold;">{clean_line}</div>'
                elif clean_line.strip().startswith('S:'):
                    html_content += f'<div style="color: #28a745;">{clean_line}</div>'
                elif 'slots:' in clean_line or 'master' in clean_line or 'slave' in clean_line:
                    html_content += f'<div style="color: #6c757d; margin-left: 15px;">{clean_line}</div>'
                elif 'replica' in clean_line or 'replicates' in clean_line:
                    html_content += f'<div style="color: #6c757d; margin-left: 15px;">{clean_line}</div>'
                else:
                    html_content += f'<div style="color: #6c757d;">{clean_line}</div>'
            
            html_content += '</div>'
            
            html_content += '</div>'
            
        except subprocess.CalledProcessError as e:
            html_content += f"<p style='color: red;'>Error retrieving cluster status: {sec.safe_error(e)}</p>"
        
        return html_content
        
    except Exception as e:
        return f"""
        <div class="error-message">
            <h3>Error Retrieving Cluster Information</h3>
            <p>An error occurred: {sec.safe_error(e)}</p>
        </div>
        """


def clusterStateInfo_wv(nodeIP, portNumber):
    # Check server availability before attempting to execute the command
    if pingServer(nodeIP):
        try:
            # Execute the command to retrieve cluster information
            cluster_info = redisCliOutput(nodeIP, portNumber, ['CLUSTER', 'INFO'], grep=['cluster_state'])

        except subprocess.CalledProcessError as e:
            # Handle errors gracefully
            cluster_info = f"<p>Error retrieving cluster information for Node IP: {sec.esc(nodeIP)}, Port: {sec.esc(portNumber)}</p>"
    else:
        cluster_info = f"<p>Server Unreachable!: {sec.esc(nodeIP)}</p>"

    return cluster_info


def check_if_master(nodeIP, portNumber):
    """
    Check if the node is a master node and if it has slaves
    Returns: (is_master, has_slave)
    """
    is_master = False
    has_slave = False

    try:
        # Use slaveORMasterNode directly for consistent role identification across code
        is_master = slaveORMasterNode(nodeIP, portNumber) == 'M'

        if is_master:
            # Check if it has slaves
            pingStatus, pingResponse = redisCliQuery(nodeIP, portNumber, ['info', 'replication'], grep=['connected_slaves'])
            if pingStatus == 0 and pingResponse.find(':0') == -1:
                has_slave = True
    except Exception as e:
        print(f"Error checking master status: {e}")

    return (is_master, has_slave)


def reload_pare_nodes():
    """
    Reloads the pareNodes configuration from the pareNodeList.py file.
    This allows updating the node list without restarting the application.
    """
    global pareNodes
    try:
        # Reload the pareNodeList module to get the updated configuration
        import importlib
        importlib.reload(sys.modules['pareNodeList'])
        from pareNodeList import pareNodes as fresh_pareNodes

        # Update the global pareNodes variable
        globals()['pareNodes'] = fresh_pareNodes
        pareNodes = fresh_pareNodes

        return True, f"Node configuration reloaded successfully. {len([node for node in pareNodes if node[4]])} active nodes."
    except Exception as e:
        return False, f"Error reloading node configuration: {sec.safe_error(e)}"


def node_action_wv(redisNode, action, confirmed=False):
    """
    Performs start, stop, or restart action on a given Redis node via web request.
    If stopping a master node, asks for confirmation unless confirmed=True is passed.
    """
    # Declare logWrite as global at the beginning of the function
    global logWrite

    try:
        action_lower = action.lower()
        restart_busy, restart_busy_node = get_version_control_restart_state()
        if action_lower == 'restart' and restart_busy:
            return (
                "<div class='response-container'>"
                "<p style='color: orange;'><strong>Notice:</strong> Another node restart is already in progress.</p>"
                "<p>Please wait for the current restart to finish and reload the version control section before starting a new one.</p>"
                "</div>"
            )

        if not redisNode or ':' not in redisNode:
            return (
                "<div class='response-container'>"
                "<p style='color: orange;'><strong>Notice:</strong> No node action is needed right now.</p>"
                "<p>All eligible nodes are already running, so there is nothing to start, stop, or restart.</p>"
                "</div>"
            )

        if action_lower == 'restart':
            set_version_control_restart_state(True, redisNode)

        nodeIP, portNumber = sec.split_node(redisNode)
        node_details = None
        node_index = -1

        # Find the node details in pareNodes
        for i, node in enumerate(pareNodes):
            if node[0][0] == nodeIP and node[1][0] == portNumber and node[4]:  # Check if active
                node_details = node
                node_index = i + 1  # Node number is index + 1
                break

        if not node_details:
            return f"<p style='color: red;'>Error: Node {sec.esc(redisNode)} not found or is inactive in configuration.</p>"

        dedicateCpuCores = node_details[2][0]
        node_num_str = str(node_index)

        # Check if the node is already running when trying to start it
        if action_lower == 'start':
            if pingredisNode(nodeIP, portNumber):
                return f"""
                <div class="response-container">
                    <p style='color: orange;'><strong>Notice:</strong> Node {sec.esc(redisNode)} is already running.</p>
                    <p>No action was taken as the node is already in the desired state.</p>
                </div>
                """

        # For stop or restart action, check if the node is master and if confirmation is required
        if action_lower == 'stop' or action_lower == 'restart':
            is_master, has_slave = check_if_master(nodeIP, portNumber)

            if is_master and not confirmed:
                # Return a special message that requires confirmation
                if has_slave:
                    return f"""
                    <div class="confirmation-needed" id="confirmation-dialog">
                        <p style='color: red; font-weight: bold;'>Warning: This node ({sec.esc(redisNode)}) is a MASTER node with slaves!</p>
                        <p>{"Stopping" if action_lower == 'stop' else "Restarting"} this node will trigger master/slave failover.</p>
                        <p>Do you want to continue?</p>
                        <button class="confirm-btn" data-node="{sec.esc(redisNode)}" data-action="{sec.esc(action_lower)}">Yes, {sec.esc(action.capitalize())} the Node</button>
                        <button class="cancel-btn">Cancel</button>
                    </div>
                    """
                else:
                    return f"""
                    <div class="confirmation-needed" id="confirmation-dialog">
                        <p style='color: red; font-weight: bold;'>Warning: This node ({sec.esc(redisNode)}) is a MASTER node with NO slaves!</p>
                        <p style='color: red;'>{"Stopping" if action_lower == 'stop' else "Restarting"} this node will cause Redis cluster to FAIL!</p>
                        <p>Do you want to continue?</p>
                        <button class="confirm-btn" data-node="{sec.esc(redisNode)}" data-action="{sec.esc(action_lower)}">Yes, {sec.esc(action.capitalize())} the Node</button>
                        <button class="cancel-btn">Cancel</button>
                    </div>
                    """

        # Check if trying to stop a node that's already stopped
        if action_lower == 'stop' and not pingredisNode(nodeIP, portNumber):
            return f"""
            <div class="response-container">
                <p style='color: orange;'><strong>Notice:</strong> Node {sec.esc(redisNode)} is already stopped.</p>
                <p>No action was taken as the node is already in the desired state.</p>
            </div>
            """

        action_func = None
        action_gerund = ""  # For user feedback

        if action_lower == 'start':
            action_func = startNode
            action_gerund = "starting"
        elif action_lower == 'stop':
            action_func = stopNode
            action_gerund = "stopping"
        elif action_lower == 'restart':
            action_func = restartNode
            action_gerund = "restarting"
        else:
            return f"<p style='color: red;'>Error: Invalid action '{sec.esc(action)}'. Allowed actions are start, stop, restart.</p>"

        log_messages = []
        original_logWrite = logWrite  # Store original logWrite function

        # Temporarily redirect logWrite to capture messages
        def capture_log(*args):
            log_text_str = str(args[1]) if len(args) > 1 else ""
            log_messages.append(log_text_str)  # args[1] is the logText
            original_logWrite(*args)  # Call original logWrite as well

        # Replace the global logWrite function temporarily
        logWrite = capture_log

        try:
            # For stop and restart actions with confirmation, handle it differently
            if (action_lower == 'stop' or action_lower == 'restart') and confirmed:
                # First check if node is master and has slaves
                is_master, has_slave = check_if_master(nodeIP, portNumber)
                if is_master and has_slave:
                    log_messages.append(f"Master/slave switch process is starting for {nodeIP}:{portNumber}... This might take some time, be patient!")
                    # Perform master/slave failover before stopping
                    switchMasterSlave(nodeIP, node_index, portNumber)

                # Now perform the action
                if action_lower == 'stop':
                    log_messages.append(f"Stopping Redis node {nodeIP}:{portNumber}")
                    stopNode(nodeIP, node_num_str, portNumber, non_interactive=True)
                elif action_lower == 'restart':
                    log_messages.append(f"Restarting Redis node {nodeIP}:{portNumber}")
                    # Call stopNode with non_interactive flag first, then startNode
                    stopResult = stopNode(nodeIP, node_num_str, portNumber, non_interactive=True)
                    if not stopResult:
                        return (f"<p style='color: orange;'><strong>Warning:</strong> The restart of redis node "
                                + sec.esc(redisNode) + " was canceled: the old process did not stop in time.</p>"
                                "<p>Stop the old process manually and run the restart again.</p>")
                    startNode(nodeIP, node_num_str, portNumber, dedicateCpuCores)
            else:
                # Normal action execution for non-stop actions or non-master nodes
                if action_lower in ['start', 'restart']:
                    action_func(nodeIP, node_num_str, portNumber, dedicateCpuCores)
                else:  # stopNode only needs nodeIP, node_num_str, portNumber
                    action_func(nodeIP, node_num_str, portNumber)

            # Restore original logWrite
            logWrite = original_logWrite

            # Check ping status after action
            sleep(5)  # Give node time to start/stop
            final_ping_status = pingredisNode(nodeIP, portNumber)

            result_message = f"Action '{sec.esc(action)}' completed for node {sec.esc(redisNode)}."
            # Create the status span separately
            status_span = ""
            if action_lower == 'start' or action_lower == 'restart':
                status_span = "<span style='color: green;'>Running</span>" if final_ping_status else "<span style='color: red;'>Not Running</span>"
            elif action_lower == 'stop':
                status_span = "<span style='color: gray;'>Stopped</span>" if not final_ping_status else "<span style='color: red;'>Still Running?</span>"

            # Add the status span to the result message
            if status_span:
                result_message += f" Final status: {status_span}."

            # Format captured logs - only show if there are actual logs
            log_output = sec.esc("\n".join(log_messages)).replace("\n", "<br>")  # Ensure newlines are breaks
            
            # Only include logs section if there's actual content
            logs_section = ""
            if log_output.strip():
                logs_section = f"""
                <h4>Logs:</h4>
                <pre style='padding: 10px; border: 1px solid #ccc;'>{log_output}</pre>
                """

            return f"""
                <p>{result_message}</p>
                {logs_section}
                """

        except Exception as e:
            # Restore original logWrite in case of error
            logWrite = original_logWrite
            # Format captured logs even in case of error
            log_output_error = sec.esc("\n".join(log_messages)).replace("\n", "<br>")
            return f"<p style='color: red;'>Error {action_gerund} node {sec.esc(redisNode)}: {sec.safe_error(e)}</p><pre>{log_output_error}</pre>"

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"

    finally:
        if 'action_lower' in locals() and action_lower == 'restart':
            restart_busy, restart_busy_node = get_version_control_restart_state()
            if restart_busy and restart_busy_node == redisNode:
                set_version_control_restart_state(False)


def switch_master_slave_wv(redisNode):
    """
    Switches roles between a master node and one of its slaves via web request.
    The node specified should be a master node with at least one slave.
    """
    global logWrite

    try:
        nodeIP, portNumber = sec.split_node(redisNode)
        node_details = None
        node_index = -1

        # Find the node details in pareNodes
        for i, node in enumerate(pareNodes):
            if node[0][0] == nodeIP and node[1][0] == portNumber and node[4]:  # Check if active
                node_details = node
                node_index = i + 1  # Node number is index + 1
                break

        if not node_details:
            return f"<p style='color: red;'>Error: Node {sec.esc(redisNode)} not found or is inactive in configuration.</p>"

        # Check if the node is a master
        is_master = slaveORMasterNode(nodeIP, portNumber) == 'M'
        if not is_master:
            return f"<p style='color: red;'>Error: Node {sec.esc(redisNode)} is not a master node. Only master nodes can be switched with slaves.</p>"

        # Check if the master has slaves
        has_slave = False
        slave_info = None

        processStatus, processResponse = redisCliQuery(nodeIP, portNumber, ['info', 'replication'], grep=['slave0'])

        if processStatus == 0 and processResponse and 'online' in processResponse:
            has_slave = True
            slave_info = processResponse
        else:
            return f"<p style='color: red;'>Error: Master node {sec.esc(redisNode)} has no slaves available for failover. Cannot perform master/slave switch.</p>"

        if not has_slave:
            return f"<p style='color: red;'>Error: Master node {sec.esc(redisNode)} has no slaves. Cannot perform master/slave switch.</p>"

        # Extract slave information for display
        cutCursor1 = slave_info.find('ip=')
        temp_response = slave_info[cutCursor1 + 3:]
        cutCursor2 = temp_response.find(',')
        slaveIP = temp_response[:cutCursor2]

        temp_response = temp_response[cutCursor2:]
        cutCursor3 = temp_response.find('port=')
        temp_response = temp_response[cutCursor3 + 5:]
        cutCursor4 = temp_response.find(',')
        slavePort = temp_response[:cutCursor4]

        # Capture log messages
        log_messages = []
        original_logWrite = logWrite  # Store original logWrite function

        # Temporarily redirect logWrite to capture messages
        def capture_log(*args):
            log_text_str = str(args[1]) if len(args) > 1 else ""
            log_messages.append(log_text_str)  # args[1] is the logText
            original_logWrite(*args)  # Call original logWrite as well

        # Replace the global logWrite function temporarily
        logWrite = capture_log

        try:
            # Perform the master/slave switch
            log_messages.append(f"Beginning master/slave switch for {redisNode}...")
            log_messages.append(f"Master/slave switch process is starting... This might take some time, be patient!")

            # Call the existing switchMasterSlave function
            success = switchMasterSlave(nodeIP, node_index, portNumber)

            # Restore original logWrite
            logWrite = original_logWrite

            # Check the new status after switch
            sleep(5)  # Give some time for the switch to complete
            new_master_role = slaveORMasterNode(slaveIP, slavePort)
            new_slave_role = slaveORMasterNode(nodeIP, portNumber)

            switch_successful = new_master_role == 'M' and new_slave_role == 'S'

            if switch_successful:
                # Format captured logs
                log_output = sec.esc("\n".join(log_messages)).replace("\n", "<br>")

                return f"""
                <div style="margin-bottom: 20px;">
                    <p style='color: green; font-weight: bold;'>Master/slave switch completed successfully!</p>
                    <ul>
                        <li>Previous Master: {sec.esc(nodeIP)}:{sec.esc(portNumber)} (now Slave)</li>
                        <li>New Master: {sec.esc(slaveIP)}:{sec.esc(slavePort)}</li>
                    </ul>
                    <h4>Logs:</h4>
                    <pre style='padding: 10px; border: 1px solid #ccc;'>{log_output}</pre>
                </div>
                """
            else:
                log_output = sec.esc("\n".join(log_messages)).replace("\n", "<br>")
                return f"""
                <p style='color: red; font-weight: bold;'>Failed to switch master/slave roles.</p>
                <p>Current roles: {sec.esc(nodeIP)}:{sec.esc(portNumber)} is {new_slave_role}, {sec.esc(slaveIP)}:{sec.esc(slavePort)} is {new_master_role}</p>
                <h4>Logs:</h4>
                <pre style='padding: 10px; border: 1px solid #ccc;'>{log_output}</pre>
                """

        except Exception as e:
            # Restore original logWrite in case of error
            logWrite = original_logWrite
            # Format captured logs even in case of error
            log_output_error = sec.esc("\n".join(log_messages)).replace("\n", "<br>")
            return f"<p style='color: red;'>Error during master/slave switch: {sec.safe_error(e)}</p><pre>{log_output_error}</pre>"

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"


def change_config_wv(redisNode, parameter, value, persist=False):
    """
    Changes a Redis configuration parameter for a given node.

    Args:
        redisNode: The Redis node in format IP:Port
        parameter: The Redis configuration parameter to change
        value: The new value for the parameter
        persist: If True, persist the changes to redis.conf file

    Returns:
        HTML-formatted result of the operation
    """
    try:
        nodeIP, portNumber = sec.split_node(redisNode)
        node_details = None
        node_index = -1

        # Find the node details in pareNodes
        for i, node in enumerate(pareNodes):
            if node[0][0] == nodeIP and node[1][0] == portNumber and node[4]:  # Check if active
                node_details = node
                node_index = i + 1  # Node number is index + 1
                break

        if not node_details:
            return f"<p style='color: red;'>Error: Node {sec.esc(redisNode)} not found or is inactive in configuration.</p>"

        # Validation for parameter and value
        if not parameter or not value:
            return f"<p style='color: red;'>Error: Parameter and value must be specified.</p>"
        parameter = sec.valid_config_name(parameter)
        value = sec.free_text(value, 'configuration value')

        # Check if node is reachable
        if not pingredisNode(nodeIP, portNumber):
            return f"<p style='color: red;'>Error: Cannot connect to node {sec.esc(redisNode)}.</p>"

        # Execute the CONFIG SET command
        cmd_status, cmd_response = runArgs(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'SET', parameter, value]))

        if cmd_status != 0 or 'OK' not in cmd_response:
            return f"""
            <div>
                <p style='color: red;'>Failed to set configuration parameter '{sec.esc(parameter)}' to '{sec.esc(value)}'</p>
                <p>Response: {sec.esc(cmd_response)}</p>
            </div>
            """

        # If persist is True, save the configuration to the config file
        conf_saved = False
        if persist:
            # Send CONFIG REWRITE command to make the change persistent
            rewrite_status, rewrite_response = runArgs(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'REWRITE']))

            conf_saved = (rewrite_status == 0 and 'OK' in rewrite_response)

        # Get current value to confirm the change
        get_status, get_response = runArgs(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'GET', parameter]))

        if get_status == 0 and parameter in get_response:
            current_value = get_response.split('\n')[1] if '\n' in get_response else get_response.split(' ')[1]

            result = f"""
            <div>
                <p style='color: green;'>Successfully changed configuration parameter</p>
                <ul>
                    <li><strong>Node:</strong> {sec.esc(redisNode)}</li>
                    <li><strong>Parameter:</strong> {sec.esc(parameter)}</li>
                    <li><strong>New Value:</strong> {sec.esc(current_value)}</li>
                    <li><strong>Persisted to config file:</strong> {'Yes' if conf_saved else 'No'}</li>
                </ul>
                <p><strong>Note:</strong> Some configuration parameters require a restart to take effect.</p>
            </div>
            """
        else:
            result = f"""
            <div>
                <p style='color: orange;'>Configuration changed but couldn't verify current value.</p>
                <ul>
                    <li><strong>Node:</strong> {sec.esc(redisNode)}</li>
                    <li><strong>Parameter:</strong> {sec.esc(parameter)}</li>
                    <li><strong>Set Value:</strong> {sec.esc(value)}</li>
                    <li><strong>Persisted to config file:</strong> {'Yes' if conf_saved else 'No'}</li>
                </ul>
            </div>
            """

        return result

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"


def get_config_wv(redisNode, parameter="*"):
    """
    Gets Redis configuration parameters for a given node.

    Args:
        redisNode: The Redis node in format IP:Port
        parameter: The Redis configuration parameter to get, defaults to "*" for all parameters

    Returns:
        HTML-formatted display of current configuration
    """
    try:
        nodeIP, portNumber = sec.split_node(redisNode)
        parameter = sec.free_text(parameter or '*', 'configuration parameter', max_len=64)

        # Check if node is reachable
        if not pingredisNode(nodeIP, portNumber):
            return f"<p style='color: red;'>Error: Cannot connect to node {sec.esc(redisNode)}.</p>"

        # Execute the CONFIG GET command (the pattern is quoted, so '*' reaches Redis instead of the shell)
        cmd_status, cmd_response = runArgs(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'GET', parameter]))

        if cmd_status != 0:
            return f"""
            <div>
                <p style='color: red;'>Failed to get configuration parameter(s)</p>
                <p>Response: {sec.esc(cmd_response)}</p>
            </div>
            """

        # Parse the response into key-value pairs
        lines = cmd_response.strip().split('\n')
        config_items = []

        # Redis returns config in alternating key-value format
        for i in range(0, len(lines), 2):
            if i + 1 < len(lines):
                config_items.append((lines[i], lines[i+1]))

        # Format the configuration items as an HTML table
        result = f"""
        <div>
            <h3>Configuration for {sec.esc(redisNode)}</h3>
            <table class="config-table" border="1">
                <thead>
                    <tr>
                        <th>Parameter</th>
                        <th>Value</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join([f"<tr><td>{sec.esc(item[0])}</td><td>{sec.esc(item[1])}</td></tr>" for item in config_items])}
                </tbody>
            </table>
        </div>
        """

        return result

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"


def save_config_wv(redisNode):
    """
    Saves Redis configuration to redis.conf file for a given node or all nodes.

    Args:
        redisNode: The Redis node in format IP:Port or "all" for all nodes

    Returns:
        HTML-formatted result of the operation
    """
    results = []

    try:
        if redisNode == "all":
            # For all nodes, iterate through active nodes
            for node in pareNodes:
                if node[4]:  # Check if node is active
                    nodeIP = node[0][0]
                    portNumber = node[1][0]
                    results.append(save_single_node_config(nodeIP, portNumber))
        else:
            # For single node
            nodeIP, portNumber = sec.split_node(redisNode)
            results.append(save_single_node_config(nodeIP, portNumber))

        # Format results in HTML
        result_html = "<div class='results'>"
        success_count = sum(1 for result in results if "success" in result.lower())
        error_count = len(results) - success_count

        result_html += f"<p>Summary: {success_count} successful, {error_count} failed</p>"

        for result in results:
            result_html += f"<div class='result-item'>{result}</div>"

        result_html += "</div>"
        return result_html

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"

def save_single_node_config(nodeIP, portNumber):
    """
    Helper function to save configuration for a single node.
    """
    try:
        # Check if node is reachable
        if not pingredisNode(nodeIP, portNumber):
            return f"<p style='color: red;'>Error: Cannot connect to node {sec.esc(nodeIP)}:{sec.esc(portNumber)}.</p>"

        # Execute the CONFIG REWRITE command
        cmd_status, cmd_response = runArgs(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'REWRITE']))

        if cmd_status == 0 and 'OK' in cmd_response:
            return f"<p style='color: green;'>Successfully saved configuration for {sec.esc(nodeIP)}:{sec.esc(portNumber)} to redis.conf</p>"
        else:
            return f"<p style='color: red;'>Failed to save configuration for {sec.esc(nodeIP)}:{sec.esc(portNumber)}: {sec.esc(cmd_response)}</p>"

    except Exception as e:
        return f"<p style='color: red;'>Error saving configuration for {sec.esc(nodeIP)}:{sec.esc(portNumber)}: {sec.safe_error(e)}</p>"


def rolling_restart_wv(wait_minutes=0, restart_masters=True):
    """
    Performs a rolling restart of Redis cluster nodes, first slaves then masters.

    Args:
        wait_minutes: Wait time in minutes between node restarts
        restart_masters: Whether to restart master nodes after slaves

    Returns:
        HTML-formatted result of the operation
    """
    results = []
    restarted_nodes = []
    wait_seconds = int(wait_minutes) * 60

    try:
        # First restart all slave nodes
        results.append("<h3>Restarting Slave Nodes</h3>")
        for node_index, pareNode in enumerate(pareNodes, start=1):
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            dedicateCpuCores = pareNode[2][0]

            if pareNode[4]:  # Check if node is active
                # Check if node is reachable
                if pingredisNode(nodeIP, portNumber):
                    # Is this a slave node?
                    if slaveORMasterNode(nodeIP, portNumber) == 'S':
                        # Perform restart
                        results.append(f"<p>Restarting slave node {sec.esc(nodeIP)}:{sec.esc(portNumber)} (Node #{node_index})...</p>")

                        try:
                            # Store original logWrite function
                            original_logWrite = logWrite

                            # Temporarily redirect logWrite
                            log_messages = []
                            def capture_log(*args):
                                if len(args) > 1:
                                    log_text = str(args[1])
                                    log_messages.append(log_text)

                            # Replace logWrite temporarily
                            globals()['logWrite'] = capture_log

                            # Perform restart
                            restartNode(nodeIP, str(node_index), portNumber, dedicateCpuCores)

                            # Restore original logWrite
                            globals()['logWrite'] = original_logWrite

                            # Add node to restarted list
                            restarted_nodes.append(f"Node#{node_index} ({nodeIP}:{portNumber})")

                            # Format log messages
                            log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])
                            results.append(f"<div style='margin-left: 20px; padding: 10px;'>{log_output}</div>")

                            # Add status check
                            if pingredisNode(nodeIP, portNumber):
                                results.append(f"<p style='color: green;'>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} restarted successfully.</p>")
                            else:
                                results.append(f"<p style='color: red;'>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} failed to restart!</p>")

                            # Wait between restarts if specified
                            if wait_seconds > 0 and node_index < len(pareNodes):
                                results.append(f"<p>Waiting {sec.esc(wait_minutes)} minute(s) before next restart...</p>")
                                sleep(wait_seconds)  # Actually wait the specified time

                        except Exception as e:
                            # Restore original logWrite in case of error
                            globals()['logWrite'] = original_logWrite
                            results.append(f"<p style='color: red;'>Error restarting node {sec.esc(nodeIP)}:{sec.esc(portNumber)}: {sec.safe_error(e)}</p>")

        # Then restart master nodes if requested
        if restart_masters:
            results.append("<h3>Restarting Master Nodes</h3>")
            for node_index, pareNode in enumerate(pareNodes, start=1):
                nodeIP = pareNode[0][0]
                portNumber = pareNode[1][0]
                dedicateCpuCores = pareNode[2][0]

                if pareNode[4]:  # Check if node is active
                    # Check if node is reachable
                    if pingredisNode(nodeIP, portNumber):
                        # Is this a master node?
                        if slaveORMasterNode(nodeIP, portNumber) == 'M':
                            # Check if we've already restarted this node (might have been promoted from slave)
                            node_key = f"Node#{node_index} ({nodeIP}:{portNumber})"
                            if node_key in restarted_nodes:
                                results.append(f"<p>Skipping master node {sec.esc(nodeIP)}:{sec.esc(portNumber)} (Node #{node_index}) - already restarted.</p>")
                                continue

                            # Perform restart
                            results.append(f"<p>Restarting master node {sec.esc(nodeIP)}:{sec.esc(portNumber)} (Node #{node_index})...</p>")

                            try:
                                # Store original logWrite function
                                original_logWrite = logWrite

                                # Temporarily redirect logWrite
                                log_messages = []
                                def capture_log(*args):
                                    if len(args) > 1:
                                        log_text = str(args[1])
                                        log_messages.append(log_text)

                                # Replace logWrite temporarily
                                globals()['logWrite'] = capture_log

                                # First check if the master has slaves
                                has_slaves = isNodeHasSlave(nodeIP, node_index, portNumber)
                                if has_slaves:
                                    results.append(f"<p>Master node has slaves - will attempt failover before restart.</p>")
                                    # Trigger failover before restarting
                                    if switchMasterSlave(nodeIP, node_index, portNumber):
                                        results.append(f"<p style='color: green;'>Master/Slave failover successful.</p>")
                                    else:
                                        results.append(f"<p style='color: red;'>Master/Slave failover failed! Proceeding with restart.</p>")

                                # Perform restart
                                restartNode(nodeIP, str(node_index), portNumber, dedicateCpuCores)

                                # Restore original logWrite
                                globals()['logWrite'] = original_logWrite

                                # Format log messages
                                log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])
                                results.append(f"<div style='margin-left: 20px; padding: 10px;'>{log_output}</div>")

                                # Add status check
                                if pingredisNode(nodeIP, portNumber):
                                    results.append(f"<p style='color: green;'>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} restarted successfully.</p>")
                                else:
                                    results.append(f"<p style='color: red;'>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} failed to restart!</p>")

                                # Wait between restarts if specified
                                if wait_seconds > 0 and node_index < len(pareNodes):
                                    results.append(f"<p>Waiting {sec.esc(wait_minutes)} minute(s) before next restart...</p>")
                                    sleep(wait_seconds)  # Actually wait the specified time

                            except Exception as e:
                                # Restore original logWrite in case of error
                                globals()['logWrite'] = original_logWrite
                                results.append(f"<p style='color: red;'>Error restarting node {sec.esc(nodeIP)}:{sec.esc(portNumber)}: {sec.safe_error(e)}</p>")

        # Check final cluster state
        results.append("<h3>Final Cluster State</h3>")
        # Find an active node to check cluster state
        for pareNode in pareNodes:
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            if pareNode[4] and pingredisNode(nodeIP, portNumber):
                cluster_state = clusterStateInfo_wv(nodeIP, portNumber)
                results.append(f"<p>Cluster state: {cluster_state}</p>")
                break

        return "".join(results)

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"


def execute_command_wv(command, only_masters=False, wait_seconds=0, cluster_mode=False):
    """
    Executes a Redis command on all nodes or only on master nodes.

    Args:
        command: The Redis command to execute
        only_masters: If True, execute only on master nodes
        wait_seconds: Wait time in seconds between node executions

    Returns:
        HTML-formatted result of the command execution
    """
    if not command:
        return "<p style='color: red;'>Error: No command specified.</p>"

    # Free-form command: split like a shell would, but hand every argument to redis-cli as plain data
    # (no shell interpretation, so pipes, redirects, $(...) and ; are not executed on the manager host).
    try:
        redis_command = sec.redis_args(command)
    except sec.InputError as e:
        return f"<p style='color: red;'>Error: {sec.esc(sec.public_message(e))}</p>"

    if only_masters and cluster_mode:
        return "<p style='color: red;'>Error: choose either master-only mode or cluster mode, not both.</p>"

    results = []
    node_count = 0
    success_count = 0

    try:
        results.append(f"<h3>Executing command: <code>{sec.esc(command)}</code></h3>")
        results.append(f"<p>Cluster Mode: {'Yes' if cluster_mode else 'No'}</p>")

        if cluster_mode:
            target_node = None
            for pareNode in pareNodes:
                if not pareNode[4]:
                    continue

                nodeIP = pareNode[0][0]
                portNumber = pareNode[1][0]

                if pingredisNode(nodeIP, portNumber):
                    target_node = pareNode
                    break

            if target_node is None:
                return "<p style='color: red;'>Error: No reachable active node was found for cluster mode execution.</p>"

            nodeIP = target_node[0][0]
            portNumber = target_node[1][0]
            is_master = slaveORMasterNode(nodeIP, portNumber) == 'M'
            node_type = "Master" if is_master else "Slave"

            try:
                cmd_status, cmd_output = runArgs(redisCliArgs(nodeIP, portNumber, redis_command, cluster_mode))

                output_lines = [sec.esc(line) for line in cmd_output.strip().split('\n')]
                formatted_output = "<br>".join(output_lines)

                if cmd_status == 0:
                    success_count = 1
                    node_count = 1
                    results.append(f"""
                    <div style='margin: 10px 0; padding: 10px; border-left: 4px solid green;'>
                        <h4>Cluster node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Success</h4>
                        <pre style='margin: 5px 0;'>{formatted_output}</pre>
                    </div>
                    """)
                else:
                    node_count = 1
                    results.append(f"""
                    <div style='margin: 10px 0; padding: 10px; border-left: 4px solid orange;'>
                        <h4>Cluster node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Command returned non-zero status</h4>
                        <pre style='margin: 5px 0;'>{formatted_output}</pre>
                    </div>
                    """)

            except Exception as e:
                node_count = 1
                results.append(f"""
                <div style='margin: 10px 0; padding: 10px; border-left: 4px solid red;'>
                    <h4>Cluster node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Error</h4>
                    <p style='color: red;'>Error executing command: {sec.safe_error(e)}</p>
                </div>
                """)

            results.append(f"<h3>Summary</h3>")
            results.append(f"<p>Command executed on {success_count} of {node_count} reachable cluster node.</p>")
            return "".join(results)

        for node_index, pareNode in enumerate(pareNodes, start=1):
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]

            if pareNode[4]:  # Check if node is active
                # Check if we should run on this node (masters only filter)
                if only_masters:
                    is_master = slaveORMasterNode(nodeIP, portNumber) == 'M'
                    if not is_master:
                        continue

                node_count += 1
                is_master = slaveORMasterNode(nodeIP, portNumber) == 'M'
                node_type = "Master" if is_master else "Slave"

                # Check if node is reachable
                if pingredisNode(nodeIP, portNumber):
                    try:
                        # Execute the command
                        cmd_status, cmd_output = runArgs(redisCliArgs(nodeIP, portNumber, redis_command, cluster_mode))

                        # Format output for display
                        output_lines = [sec.esc(line) for line in cmd_output.strip().split('\n')]
                        formatted_output = "<br>".join(output_lines)

                        if cmd_status == 0:
                            success_count += 1
                            results.append(f"""
                            <div style='margin: 10px 0; padding: 10px; border-left: 4px solid green;'>
                                <h4>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Success</h4>
                                <pre style='margin: 5px 0;'>{formatted_output}</pre>
                            </div>
                            """)
                        else:
                            results.append(f"""
                            <div style='margin: 10px 0; padding: 10px; border-left: 4px solid orange;'>
                                <h4>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Command returned non-zero status</h4>
                                <pre style='margin: 5px 0;'>{formatted_output}</pre>
                            </div>
                            """)

                    except Exception as e:
                        results.append(f"""
                        <div style='margin: 10px 0; padding: 10px; border-left: 4px solid red;'>
                            <h4>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Error</h4>
                            <p style='color: red;'>Error executing command: {sec.safe_error(e)}</p>
                        </div>
                        """)
                else:
                    results.append(f"""
                    <div style='margin: 10px 0; padding: 10px; border-left: 4px solid gray;'>
                        <h4>Node {sec.esc(nodeIP)}:{sec.esc(portNumber)} ({node_type}) - Not Reachable</h4>
                        <p>Could not connect to this node.</p>
                    </div>
                    """)

                # Wait between commands if specified
                if wait_seconds > 0 and node_index < len(pareNodes):
                    results.append(f"<p><em>Waiting {sec.esc(wait_seconds)} seconds before next execution...</em></p>")
                    sleep(wait_seconds)

        # Add a summary
        filter_text = "master nodes" if only_masters else "nodes"
        results.append(f"<h3>Summary</h3>")
        results.append(f"<p>Command executed on {success_count} of {node_count} active {filter_text}.</p>")

        return "".join(results)

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"


def show_redis_log_wv(redisNode, line_count=50):
    """
    Shows Redis log file content for a given node using CSS classes for styling.

    Args:
        redisNode: The Redis node in format IP:Port
        line_count: Number of lines to show from the end of the file

    Returns:
        HTML-formatted log content
    """
    try:
        # Validate line count
        try:
            line_count = int(line_count)
            if line_count <= 0:
                return "<p style='color: red;'>Error: Line count must be greater than 0.</p>"
            if line_count > 10000:
                return "<p style='color: red;'>Error: Line count cannot exceed 10000 for performance reasons.</p>"
        except ValueError:
            return "<p style='color: red;'>Error: Invalid line count specified.</p>"

        nodeIP, portNumber = sec.split_node(redisNode)

        # Find the node details in pareNodes
        node_details = None
        node_index = -1

        for i, node in enumerate(pareNodes):
            if node[0][0] == nodeIP and node[1][0] == portNumber and node[4]:  # Check if active
                node_details = node
                node_index = i + 1  # Node number is index + 1
                break

        if not node_details:
            return f"<p style='color: red;'>Error: Node {sec.esc(redisNode)} not found or is inactive in configuration.</p>"

        # Construct the log file path based on node information
        log_file_path = f"{redisLogDir}redisN{node_index}_P{portNumber}.log"

        # Check if server is reachable
        if not pingServer(nodeIP):
            return f"<p style='color: red;'>Error: Server {sec.esc(nodeIP)} is not reachable.</p>"

        # Get the log content
        # Check if node is on local server using the comprehensive detection
        if is_local_server(nodeIP):
            # Local server
            status, output = runArgs(['tail', '-n', str(line_count), log_file_path])
        else:
            # Remote server
            remote_cmd = f"tail -n {line_count} {shq(log_file_path)}"
            status, output = runArgs(sshArgs(nodeIP, remote_cmd))

        if status != 0:
            # Use error-message class for consistency
            return f"""
            <div class="error-message">
                <p>Error retrieving log file: {sec.esc(log_file_path)}</p>
                <p>Error message: {sec.esc(output)}</p>
                <p>Make sure the Redis log file exists and is accessible.</p>
            </div>
            """

        # Format the log content for HTML display using classes
        log_lines = output.splitlines()
        formatted_logs = []

        for raw_line in log_lines:
            line = sec.esc(raw_line)
            # Apply classes for different log levels
            if "warning" in line.lower():
                # Use class, remove inline style
                formatted_line = f"<span class='log-warning'>{line}</span>"
            elif "error" in line.lower() or "fail" in line.lower():
                # Use class, remove inline style
                formatted_line = f"<span class='log-error'>{line}</span>"
            else:
                # No specific class needed for normal lines, but preserve spaces
                # Use a span to ensure consistent styling application if needed later
                formatted_line = f"<span>{line.replace(' ', '&nbsp;')}</span>"

            formatted_logs.append(formatted_line)

        log_content = "<br>".join(formatted_logs)

        return f"""
        <div>
                {log_content if log_content else "<span>No specific log output captured.</span>"}
        </div>
        """

    except Exception as e:
        return f"<p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>"


def add_delete_node_wv(operation, node_info=None):
    """
    Adds or deletes a Redis node from the cluster via web interface.

    Args:
        operation: Either 'add' or 'del'
        node_info: For 'add', a dictionary containing node details
                  For 'del', a string with the node ID to delete

    Returns:
        HTML-formatted result of the operation
    """
    # Declare logWrite as global before any use of it
    global logWrite
    global pareNodes

    try:
        if operation == 'add':
            if not node_info:
                return "<p style='color: red;'>Error: Missing node information</p>"

            serverIP = node_info.get('serverIP', '')
            serverPORT = node_info.get('serverPORT', '')
            maxMemSize = node_info.get('maxMemSize', '')
            cpuCoreIDs = node_info.get('cpuCoreIDs', '')
            nodeType = node_info.get('nodeType', '')
            masterID = node_info.get('masterID', '')

            # Strict validation: these values end up in a shell command and in pareNodeList.py (executable Python)
            try:
                serverIP = sec.valid_host(serverIP, 'server IP')
                serverPORT = sec.valid_port(serverPORT)
                maxMemSize = sec.valid_memory(maxMemSize)
                cpuCoreIDs = sec.valid_cpu_list(cpuCoreIDs)
                nodeType = sec.valid_choice(nodeType, ('master', 'slave-specific'), 'node type')
                masterID = sec.valid_node_id(masterID) if masterID else ''
            except sec.InputError as e:
                return f"<p style='color: red;'>Error: {sec.esc(sec.public_message(e))}</p>"

            # Input validation
            if not validIP(serverIP):
                return "<p style='color: red;'>Error: Invalid server IP</p>"

            if not serverPORT.isdigit():
                return "<p style='color: red;'>Error: Invalid port number</p>"

            # New check: Ensure port is a 4-digit number (1000-9999)
            if len(serverPORT) != 4 or int(serverPORT) < 1000:
                return "<p style='color: red;'>Error: Port number must be a 4-digit number (1000-9999)</p>"

            if not maxMemSize or not (maxMemSize[:-2].isdigit() and maxMemSize[-2:] in ['gb', 'mb']):
                return "<p style='color: red;'>Error: Invalid memory size format. Use format like '1gb' or '500mb'</p>"

            # Validate CPU core IDs
            if not all(id.strip().isdigit() for id in cpuCoreIDs.split(',')):
                return "<p style='color: red;'>Error: Invalid CPU core IDs. Use format like '1' or '3,4'</p>"

            # Additional validation for masterID when adding a slave node
            if nodeType == 'slave-specific' and (not masterID or len(masterID.strip()) == 0):
                return """
                <div>
                    <p style='color: red;'>Error: Master ID is required when adding a slave node</p>
                    <p>Please use the "View Master Nodes" button to select a valid master node ID.</p>
                </div>
                """

            # Check if node is already in use
            if pingredisNode(serverIP, serverPORT):
                return "<p style='color: red;'>Error: This IP:PORT is already used by Redis Cluster</p>"

            # Check if node is in pareNodes config
            isActive = False
            isNewServer = True
            nodeNumber = len(pareNodes) + 1

            for pareNode in pareNodes:
                nodeIP = pareNode[0][0]
                portNumber = pareNode[1][0]
                if pareNode[4]:  # If active
                    if nodeIP == serverIP:
                        isNewServer = False
                        if portNumber == serverPORT:
                            isActive = True

            if isActive:
                return "<p style='color: red;'>Error: This IP:PORT is already configured in pareNodes</p>"

            # Capture the original logWrite function to record output
            original_logWrite = logWrite
            log_messages = []

            def capture_log(*args):
                if len(args) > 1:
                    log_text = str(args[1])
                    log_messages.append(log_text)
                original_logWrite(*args)

            # Set our capturing function
            globals()['logWrite'] = capture_log

            try:
                # Create directories and configuration files
                dirs_created = True
                if isNewServer:
                    dirs_created = redisDirMaker(serverIP, str(nodeNumber))
                    if not dirs_created:
                        # Restore original logWrite
                        globals()['logWrite'] = original_logWrite

                        # Format captured logs
                        log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])

                        return f"""
                        <div>
                            <h3 style='color: red;'>Failed to create directories for Redis node</h3>
                            <p>Could not create required directories on {sec.esc(serverIP)}. Check the following:</p>
                            <ul>
                                <li>SSH access and permissions to the server</li>
                                <li>Disk space availability</li>
                                <li>Network connectivity between servers</li>
                            </ul>
                            <h4>Logs:</h4>
                            <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                            <p>Please fix the issue and try again.</p>
                        </div>
                        """

                    redisBinCopied = redisBinaryCopier(serverIP, redisVersion)
                    if not redisBinCopied:
                        # Restore original logWrite
                        globals()['logWrite'] = original_logWrite

                        # Format captured logs
                        log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])

                        return f"""
                        <div>
                            <h3 style='color: red;'>Failed to copy Redis binaries</h3>
                            <p>Could not copy Redis binaries to {sec.esc(serverIP)}. Check the following:</p>
                            <ul>
                                <li>SSH access and permissions to the server</li>
                                <li>Disk space availability</li>
                                <li>Ensure Redis binaries exist locally</li>
                            </ul>
                            <h4>Logs:</h4>
                            <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                            <p>Please fix the issue and try again.</p>
                        </div>
                        """

                # Create and copy the config file
                conf_created = redisConfMaker(serverIP, str(nodeNumber), serverPORT, maxMemSize)
                if not conf_created:
                    # Restore original logWrite
                    globals()['logWrite'] = original_logWrite

                    # Format captured logs
                    log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])

                    return f"""
                    <div>
                        <h3 style='color: red;'>Failed to create or copy configuration file</h3>
                        <p>Could not create or copy the Redis configuration file to {sec.esc(serverIP)}. Check the following:</p>
                        <ul>
                            <li>SSH access and permissions to the server</li>
                            <li>Disk space availability</li>
                            <li>Ensure the target directory exists and is writable</li>
                        </ul>
                        <h4>Logs:</h4>
                        <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                        <p>Please fix the issue and try again.</p>
                    </div>
                    """

                # Start the node
                startNode(serverIP, str(nodeNumber), serverPORT, cpuCoreIDs)

                # Check if node actually started
                node_started = pingredisNode(serverIP, serverPORT)

                if not node_started:
                    # Restore original logWrite
                    globals()['logWrite'] = original_logWrite

                    # Format captured logs
                    log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])

                    return f"""
                    <div>
                        <h3 style='color: red;'>Failed to start Redis node</h3>
                        <p>The Redis node could not be started. Check the following:</p>
                        <ul>
                            <li>Verify that Redis binary exists at configured path: {redisBinaryDir}src/redis-server</li>
                            <li>Check disk space and permissions</li>
                            <li>Verify that the specified CPU cores ({sec.esc(cpuCoreIDs)}) are valid and available</li>
                            <li>Check if the port {sec.esc(serverPORT)} is available</li>
                            <li>Verify the configuration file was properly created and copied</li>
                        </ul>
                        <h4>Logs:</h4>
                        <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                        <p>Please fix the issue and try again.</p>
                    </div>
                    """

                result = False
                error_message = ""

                # Add to cluster based on type
                if nodeType == 'master':
                    result = addMasterNode(serverIP, serverPORT)
                elif nodeType == 'slave-specific':
                    if masterID:
                        result = addSpecificSlaveNode(serverIP, serverPORT, masterID)
                    else:
                        # This should never happen due to our validation, but just in case
                        return "<p style='color: red;'>Error: Master ID is required for slave nodes</p>"

                # Restore original logWrite
                globals()['logWrite'] = original_logWrite

                if result:
                    # Add node to pareNodes
                    nodeStr = f"pareNodes.append([[{serverIP!r}],[{serverPORT!r}],[{cpuCoreIDs!r}],[{maxMemSize!r}],True])"
                    fileAppendWrite("pareNodeList.py", f'\n#### This node was added by paredicma web UI at {get_datetime()}\n{nodeStr}')

                    # Reload the node configuration
                    reload_success, reload_msg = reload_pare_nodes()

                    # Add node type and master info for better feedback
                    type_info = "master" if nodeType == "master" else f"slave (assigned to master {masterID})"

                    return f"""
                    <div>
                        <p style='color: green;'>Successfully added node to cluster</p>
                        <ul>
                            <li><strong>IP:PORT:</strong> {sec.esc(serverIP)}:{sec.esc(serverPORT)}</li>
                            <li><strong>Type:</strong> {sec.esc(type_info)}</li>
                            <li><strong>Memory:</strong> {sec.esc(maxMemSize)}</li>
                            <li><strong>CPU Cores:</strong> {sec.esc(cpuCoreIDs)}</li>
                        </ul>
                        <p>The node has been added to the Redis cluster and the configuration has been updated.</p>
                    </div>
                    """
                else:
                    # Format captured logs
                    log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])

                    return f"""
                    <div>
                        <p style='color: red;'>Failed to add node to cluster</p>
                        <p>The Redis node was started successfully, but could not be added to the cluster.</p>
                        <h4>Logs:</h4>
                        <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                    </div>
                    """
            finally:
                # Ensure we restore the original logWrite function
                globals()['logWrite'] = original_logWrite

        elif operation == 'del':
            node_id = node_info  # For delete, node_info is the node ID

            if not node_id or not node_id.isdigit():
                return "<p style='color: red;'>Error: Invalid node ID - must be a number</p>"

            node_id_int = int(node_id)

            # Verify node index exists and node is active
            if node_id_int < 1 or node_id_int > len(pareNodes):
                return f"<p style='color: red;'>Error: Node ID {sec.esc(node_id)} doesn't exist. Valid range is 1-{len(pareNodes)}</p>"

            if not pareNodes[node_id_int - 1][4]:
                return f"<p style='color: red;'>Error: Node {sec.esc(node_id)} is already marked as inactive</p>"

            # Get node details before deletion
            try:
                serverIP = pareNodes[node_id_int - 1][0][0]
                serverPORT = pareNodes[node_id_int - 1][1][0]
                cpuCoreIDs = pareNodes[node_id_int - 1][2][0]
                maxMemSize = pareNodes[node_id_int - 1][3][0]
            except (IndexError, KeyError) as e:
                return f"<p style='color: red;'>Error accessing node details for node {sec.esc(node_id)}: {sec.safe_error(e)}</p>"

            # Capture logs during deletion
            original_logWrite = logWrite
            log_messages = []

            def capture_log(*args):
                if len(args) > 1:
                    log_text = str(args[1])
                    log_messages.append(log_text)
                original_logWrite(*args)

            # Set capturing function
            globals()['logWrite'] = capture_log

            try:
                # Check if the node is a master or slave before deletion
                is_master = False
                has_slave = False
                node_role = "unknown"

                # Only check if the node is pingable
                if pingredisNode(serverIP, serverPORT):
                    role_status = slaveORMasterNode(serverIP, serverPORT)
                    is_master = (role_status == 'M')
                    node_role = "master" if is_master else "slave" if role_status == 'S' else "unknown"

                    if is_master:
                        # Check if master has slaves
                        pingStatus, pingResponse = redisCliQuery(serverIP, serverPORT, ['info', 'replication'], grep=['connected_slaves'])
                        has_slave = (pingStatus == 0 and pingResponse.find(':0') == -1)

                log_messages.append(f"Detected node {serverIP}:{serverPORT} as: {node_role}")
                if is_master:
                    log_messages.append(f"Master has slaves: {'Yes' if has_slave else 'No'}")

                # Attempt to delete from cluster
                deletion_successful = delPareNode(node_id)

                # If deletion was successful, stop the Redis process without interactive prompts
                process_stopped = False
                if deletion_successful:
                    log_messages.append(f"Stopping Redis process for node {serverIP}:{serverPORT}...")
                    try:
                        # Call stopNode with non_interactive=True
                        stop_result = stopNode(serverIP, str(node_id_int), serverPORT, non_interactive=True)
                        if stop_result:
                            process_stopped = True
                            log_messages.append(f"Redis process for node {serverIP}:{serverPORT} successfully terminated.")
                        else:
                            process_stopped = False
                            log_messages.append(f"Warning: Could not stop Redis process for node {serverIP}:{serverPORT}: the old process did not stop in time.")
                    except Exception as stop_error:
                        process_stopped = False
                        log_messages.append(f"Warning: Could not stop Redis process: {sec.safe_error(stop_error)}")

                # Restore original logWrite
                globals()['logWrite'] = original_logWrite

                # Format log messages
                log_output = "<br>".join([sec.esc(msg) for msg in log_messages if msg])

                if deletion_successful:
                    # Update pareNodeList.py file
                    try:
                        # Construct old and new values
                        oldVal = f"pareNodes.append([['{serverIP}'],['{serverPORT}'],['{cpuCoreIDs}'],['{maxMemSize}'],True])"
                        newVal = f"pareNodes.append([['{serverIP}'],['{serverPORT}'],['{cpuCoreIDs}'],['{maxMemSize}'],False])"

                        log_messages.append(f"Attempting to update pareNodeList.py...")

                        # Apply the file change with improved error handling
                        file_updated = changePareNodeListFile(oldVal, newVal)

                        if file_updated:
                            log_messages.append("File update operation successful")

                            # Set the node as inactive in memory immediately
                            pareNodes[node_id_int - 1][4] = False

                            # Verification already done in changePareNodeListFile
                            log_messages.append(f"Node marked as inactive in configuration")
                        else:
                            log_messages.append("Warning: Primary file update method failed!")
                            log_messages.append("Attempting secondary update method...")

                            # Improved fallback approach
                            try:
                                # Read current file content
                                current_content = fileReadFull("pareNodeList.py")

                                # Try to find the exact line to replace
                                import re
                                pattern = fr"pareNodes\.append\(\[\['{re.escape(serverIP)}'\],\s*\['{re.escape(serverPORT)}'\],\s*\['{re.escape(cpuCoreIDs)}'\],\s*\['{re.escape(maxMemSize)}'\],\s*True\]\)"

                                # Store original line for logging
                                exact_match = re.search(pattern, current_content)
                                if exact_match:
                                    exact_old_value = exact_match.group(0)
                                    updated_content = current_content.replace(exact_old_value, newVal)
                                else:
                                    # If regex fails, try simple replace as last resort
                                    exact_old_value = oldVal
                                    updated_content = current_content.replace(oldVal, newVal)

                                # Write the updated content with proper old/new value logging
                                with open("pareNodeList.py", "w") as f:
                                    f.write(updated_content + '\n#### Node list File was Changed by paredicma at ' + get_datetime() +
                                           f'\n#### old value:{exact_old_value}' +
                                           f'\n#### new value:{newVal}' +
                                           '\n#### Fallback file edit at ' + get_datetime())
                                    f.flush()
                                    os.fsync(f.fileno())

                                # Set node as inactive in memory
                                pareNodes[node_id_int - 1][4] = False

                                log_messages.append("Fallback file update completed")
                            except Exception as fallback_error:
                                log_messages.append(f"Fallback update failed: {str(fallback_error)}")
                                log_messages.append("Please update pareNodeList.py manually to mark the node as inactive")
                    except Exception as config_error:
                        return f"""
                        <div>
                            <p style='color: orange;'>Node was deleted from cluster, but failed to update config file</p>
                            <p>Error: {sec.safe_error(config_error)}</p>
                            <p>You may need to manually update the pareNodeList.py file.</p>
                            <h4>Deletion Details:</h4>
                            <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                        </div>
                        """

                    # Reload the node configuration to ensure all references are updated
                    reload_success, reload_msg = reload_pare_nodes()

                    # Add node role info to the message
                    node_type = f"<span style='color: {'#001f3f' if node_role == 'slave' else 'green' if node_role == 'master' else 'gray'};'>{node_role.capitalize()}</span>"
                    process_status = "<span style='color: green;'>Redis process successfully terminated</span>" if process_stopped else "<span style='color: orange;'>Redis process may still be running</span>"

                    return f"""
                    <div>
                        <p style='color: green;'>Successfully deleted node from cluster</p>
                        <ul>
                            <li><strong>Node ID:</strong> {sec.esc(node_id)}</li>
                            <li><strong>IP:PORT:</strong> {sec.esc(serverIP)}:{sec.esc(serverPORT)}</li>
                            <li><strong>Node Type:</strong> {node_type}</li>
                            <li><strong>Process Status:</strong> {process_status}</li>
                        </ul>
                        <p>The node has been deleted from the Redis cluster and pareNodeList.py has been updated.</p>
                        <h4>Deletion Details:</h4>
                        <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                    </div>
                    """
                else:
                    return f"""
                    <div>
                        <p style='color: red;'>Failed to delete node from cluster.</p>
                        <p>This could be because the node is a non-empty master node. Try to migrate data away from this node first or use the CLI tool for more options.</p>
                        <h4>Error Details:</h4>
                        <pre style='padding: 10px; overflow-x: auto;'>{log_output}</pre>
                    </div>
                    """
            finally:
                # Ensure we restore the original logWrite function
                globals()['logWrite'] = original_logWrite
        else:
            return "<p style='color: red;'>Error: Invalid operation. Must be 'add' or 'del'.</p>"

    except Exception as e:
        return f"""
        <div>
            <p style='color: red;'>An unexpected error occurred: {sec.safe_error(e)}</p>
            <p>Please report this error to the administrator.</p>
        </div>
            """


def move_slots_wv(nodeNumber, fromNodeID, toNodeID, numberOfSlots):
    """
    Web interface function to move slots between nodes in the Redis cluster.

    Args:
        nodeNumber: The node number to use as a contact point
        fromNodeID: Source node ID to move slots from
        toNodeID: Destination node ID to move slots to
        numberOfSlots: Number of slots to move

    Returns:
        HTML-formatted result of the operation
    """
    global logWrite

    try:
        # Validate the input parameters
        try:
            numberOfSlots_int = int(numberOfSlots)
            fromNodeID_str = str(fromNodeID)
            toNodeID_str = str(toNodeID)
        except ValueError as e:
            return f"""
            <div class="error-message">
                <p>Invalid input parameters: {sec.safe_error(e)}</p>
                <p>Please provide valid node IDs and number of slots.</p>
            </div>
            """

        # Capture logs during the operation
        original_logWrite = logWrite
        log_messages = []

        def capture_log(*args):
            if len(args) > 1:
                log_text = str(args[1])
                log_messages.append(log_text)
            original_logWrite(*args)  # Call the original logWrite as well

        # Replace the global logWrite function
        globals()['logWrite'] = capture_log

        try:
            # Get contact node information
            if nodeNumber <= 0 or nodeNumber > len(pareNodes):
                return f"""
                <div class="error-message">
                    <p>Invalid contact node number: {sec.esc(nodeNumber)}</p>
                    <p>Please ensure there is at least one active node in the cluster.</p>
                </div>
                """

            nodeIP = pareNodes[nodeNumber - 1][0][0]
            portNumber = pareNodes[nodeNumber - 1][1][0]

            # First display current slot information
            log_messages.append(f"Getting slot information from node {nodeIP}:{portNumber}")

            # Verify node IDs exist in the cluster
            try:
                nodes_output = subprocess.check_output(redisClusterArgs('check', f'{nodeIP}:{portNumber}')).decode()
                # Check if fromNodeID and toNodeID are valid
                if fromNodeID_str not in nodes_output:
                    return f"""
                    <div class="error-message">
                        <p>Source node ID '{sec.esc(fromNodeID_str)}' not found in the cluster.</p>
                        <p>Please verify the node ID and try again.</p>
                    </div>
                    """
                if toNodeID_str not in nodes_output:
                    return f"""
                    <div class="error-message">
                        <p>Destination node ID '{sec.esc(toNodeID_str)}' not found in the cluster.</p>
                        <p>Please verify the node ID and try again.</p>
                    </div>
                    """
            except subprocess.CalledProcessError as e:
                return f"""
                <div class="error-message">
                    <p>Error verifying node IDs: {sec.safe_error(e)}</p>
                    <p>Please ensure the cluster is accessible and try again.</p>
                </div>
                """

            # Execute reshardCluster function
            log_messages.append(f"Starting slot migration: Moving {sec.esc(numberOfSlots)} slots from node {sec.esc(fromNodeID_str)} to node {sec.esc(toNodeID_str)}")

            # Call the existing reshardCluster function
            result = reshardCluster(nodeNumber, fromNodeID_str, toNodeID_str, numberOfSlots)

            # Check result and format the response
            if result:
                # Format captured logs
                log_output = "<br>".join([sec.esc(msg).replace("\n", "<br>") for msg in log_messages])

                return f"""
                <div class="response-container">
                    <h3>Slot Migration Complete</h3>
                    <p style="color: green;">Successfully moved {sec.esc(numberOfSlots)} slots from node {sec.esc(fromNodeID_str)} to node {sec.esc(toNodeID_str)}</p>
                    <div class="log-section">
                        <h4>Operation Log:</h4>
                        <pre style="padding: 10px; border-radius: 5px; overflow-x: auto;">{log_output}</pre>
                    </div>
                    <p>Note: You may need to refresh the slot information to see the updated distribution.</p>
                </div>
                """
            else:
                # Format captured logs for error case
                log_output = "<br>".join([sec.esc(msg).replace("\n", "<br>") for msg in log_messages])

                return f"""
                <div class="error-message">
                    <h3>Slot Migration Failed</h3>
                    <p>Failed to move {sec.esc(numberOfSlots)} slots from node {sec.esc(fromNodeID_str)} to node {sec.esc(toNodeID_str)}</p>
                    <div class="log-section">
                        <h4>Error Log:</h4>
                        <pre style="padding: 10px; border-radius: 5px; overflow-x: auto;">{log_output}</pre>
                    </div>
                    <p>Please check the logs for details and try again.</p>
                </div>
                """
        finally:
            # Restore the original logWrite function
            globals()['logWrite'] = original_logWrite

    except Exception as e:
        return f"""
        <div class="error-message">
            <h3>Unexpected Error</h3>
            <p>An error occurred during slot migration: {sec.safe_error(e)}</p>
            <p>Please report this issue to the administrator.</p>
        </div>
        """


def slotInfoSimplified_wv(nodeIP, portNumber):
    """
    Returns a simplified version of the slot information, focused on just the master nodes
    and cluster slot summary - specifically for the maintenance page.
    """
    try:
        html_content = f"""
        <h2 class="section-title">Cluster Information from RedisNode: {sec.esc(nodeIP)}:{sec.esc(portNumber)}</h2>
        """

        # Collect master nodes information and slot information
        try:
            master_nodes_output = redisCliOutput(nodeIP, portNumber, ['CLUSTER', 'NODES'], grep=['master'])

            # Get cluster check information for slots, keys and replicas
            check_output = subprocess.check_output(redisClusterArgs('check', f'{nodeIP}:{portNumber}')).decode()

            # Extract the summary information from the check output
            node_stats = {}  # Dictionary to store node stats keyed by node ID

            # Parse the cluster check output for stats
            for line in check_output.split('\n'):
                if '->' in line:
                    parts = line.split('->')
                    if len(parts) >= 2:
                        endpoint_part = parts[0].strip()
                        stats_part = parts[1].strip()

                        # Extract node ID (short form)
                        node_id_short = endpoint_part.split('(')[1].split('...')[0] if '(' in endpoint_part else ""

                        # Extract stats
                        keys = stats_part.split('|')[0].strip()
                        slots = stats_part.split('|')[1].strip()

                        # Store in dictionary with short node ID as key
                        node_stats[node_id_short] = {
                            'keys': keys,
                            'slots': slots
                        }

            # Now create the merged table
            html_content += """
            <h3 class="section-title">Summary of Cluster</h3>
            <table class="cluster-info-table">
                <thead>
                    <tr>
                        <th>Node ID</th>
                        <th>Endpoint</th>
                        <th>Slot Range</th>
                        <th>Slots</th>
                        <th>Keys</th>
                    </tr>
                </thead>
                <tbody>
            """

            # Process and merge information from both sources
            for line in master_nodes_output.strip().split('\n'):
                parts = line.split()
                if len(parts) >= 8:
                    node_id = parts[0]
                    endpoint = parts[1].split('@')[0]
                    slot_range = ' '.join([part for part in parts[8:] if '-' in part or part.isdigit()])

                    # Get stats from the node_stats dictionary using the node_id prefix
                    node_id_short = node_id[:8]  # Using first 8 chars as the shortened ID
                    stats = node_stats.get(node_id_short, {'keys': 'N/A', 'slots': 'N/A',})

                    html_content += f"""
                    <tr>
                        <td><span class="node-id master-node">{sec.esc(node_id)}</span></td>
                        <td>{endpoint}</td>
                        <td>{slot_range}</td>
                        <td>{stats['slots']}</td>
                        <td>{stats['keys']}</td>
                    </tr>
                    """

            html_content += """
                </tbody>
            </table>
            """

            # Add a note about using node IDs for moving slots
            html_content += """
            <div class="help-info">
                <p><strong>Note:</strong> To move slots between nodes, use the Node IDs shown above.</p>
            </div>
            """

        except subprocess.CalledProcessError as e:
            html_content += f"<p style='color: red;'>Error retrieving cluster information: {sec.safe_error(e)}</p>"

        return html_content

    except Exception as e:
        return f"""
        <div class="error-message">
            <h3>Error Retrieving Cluster Information</h3>
            <p>An error occurred: {sec.safe_error(e)}</p>
        </div>
        """

## upgrade functions
#step1 download direct from redis.io
def download_redis_version_wv(redis_filename: str):
    """
    Downloads a specific Redis version package from the official release site
    to the tarball directory (<redisBinaryBase>/tarballs/), not the working directory.

    Args:
        redis_filename: The filename of the Redis release (e.g., 'redis-7.2.4.tar.gz').

    Returns:
        An HTML string indicating the result of the download attempt.
    """
    try:
        redis_filename = sec.valid_download_name(redis_filename)
    except sec.InputError as e:
        return f"<div class=\"error-message\"><p>{sec.esc(sec.public_message(e))}</p></div>"
    base_url = "https://download.redis.io/releases/"
    download_url = f"{base_url}{redis_filename}"
    # Tarballs are kept under redisBinaryBase, not in the working directory
    download_dir = redisTarballDir().rstrip('/')
    os.makedirs(download_dir, exist_ok=True)
    download_path = sec.safe_join(download_dir, redis_filename)

    # First check if the file already exists (tarball directory, or the working directory for older downloads)
    existing_path = findRedisTarball(redis_filename)
    if existing_path:
        return f"""
        <div class="warning-message" id="file-exists-message">
            <p>File '{sec.esc(redis_filename)}' already exists in '{sec.esc(os.path.dirname(existing_path))}'!</p>
            <p>You can use the existing file for extraction and compilation.</p>
        </div>
        """

    try:
        # Check that the release exists on the release server
        print(f"Checking availability: {download_url}")
        try:
            with urllib.request.urlopen(urllib.request.Request(download_url, method='HEAD', headers=DOWNLOAD_HEADERS), timeout=30):
                pass
        except urllib.error.HTTPError as e:
            error_message = f"File not found at {sec.esc(download_url)} or network error."
            if e.code == 404:
                error_message = f"Error: Release file '{sec.esc(redis_filename)}' not found on redis.io. Please check the version."
            return f"""
            <div class="error-message">
                <p>Download Check Failed:</p>
                <p>{error_message}</p>
                <pre>HTTP {int(e.code)}</pre>
            </div>
            """
        except OSError as e:
            print(f"Download check failed: {e}", file=sys.stderr, flush=True)
            return f"""
            <div class="error-message">
                <p>Download Check Failed:</p>
                <p>File not found at {sec.esc(download_url)} or network error.</p>
            </div>
            """

        # If the check passes, download into a temporary file and move it into place when it is complete
        print(f"Attempting to download: {download_url} to {download_dir}")
        temp_path = download_path + '.part'
        try:
            with urllib.request.urlopen(urllib.request.Request(download_url, headers=DOWNLOAD_HEADERS), timeout=60) as response, open(temp_path, 'wb') as out:
                shutil.copyfileobj(response, out)
            os.replace(temp_path, download_path)
        except OSError as e:
            print(f"Download failed: {e}", file=sys.stderr, flush=True)
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return f"""
            <div class="error-message">
                <p>Error downloading '{sec.esc(redis_filename)}': the transfer failed.</p>
            </div>
            """

        # Verify download
        if os.path.exists(download_path):
            return f"""
            <div class="success-message">
                <p>Successfully downloaded '{sec.esc(redis_filename)}' to '{sec.esc(download_dir)}'.</p>
            </div>
            """
        return f"""
        <div class="error-message">
            <p>Download finished but the file was not found at '{sec.esc(download_path)}'.</p>
        </div>
        """

    except Exception as e:
        return f"""
        <div class="error-message">
            <p>An unexpected error occurred during download:</p>
            <pre>{sec.safe_error(e)}</pre>
        </div>
        """


#upload from local
def upload_redis_version_wv(upload_file, filename):
    """
    Saves an uploaded Redis version package to the tarball directory (<redisBinaryBase>/tarballs/).

    Args:
        upload_file: The uploaded file content
        filename: The name of the uploaded file (must be in format redis-X.Y.Z.tar.gz)

    Returns:
        An HTML string indicating the result of the upload.
    """
    try:
        # Validate filename format
        try:
            filename = sec.valid_tarball(filename)
        except sec.InputError:
            return """
            <div class="error-message">
                <p>Invalid Redis package filename format.</p>
                <p>The filename must be in the format: redis-X.Y.Z.tar.gz (e.g., redis-7.2.4.tar.gz)</p>
            </div>
            """

        # Tarballs are kept under redisBinaryBase, not in the working directory
        download_dir = redisTarballDir().rstrip('/')
        os.makedirs(download_dir, exist_ok=True)
        file_path = sec.safe_join(download_dir, filename)

        # Check if file already exists (tarball directory, or the working directory for older uploads)
        if findRedisTarball(filename):
            return f"""
            <div class="warning-message" id="file-exists-message">
                <p>File {sec.esc(filename)} already exists!</p>
                <p>You can use the existing file for extraction and compilation.</p>
            </div>
            """

        # Save the file
        with open(file_path, "wb") as f:
            f.write(upload_file)

        # Return success message
        return f"""
        <div class="success-message">
            <p>Successfully uploaded {sec.esc(filename)}</p>
            <p>The file is ready for extraction and compilation.</p>
        </div>
        """

    except Exception as e:
        return f"""
        <div class="error-message">
            <p>Error uploading file: {sec.safe_error(e)}</p>
        </div>
        """


#step1 extract & compile
def extract_compile_redis_wv(redis_tarfile, with_modules=False):
    """
    Extract and compile Redis from a previously downloaded tarball for web UI.
    Then copy the compiled binaries to the redisBinaryBase directory.
    with_modules: Redis 8+ only: build with the bundled modules (default: core only).
    Returns HTML content with the operation results.
    """
    try:
        prereq = check_redis_compile_requirements_local()
        if not prereq['ok']:
            return f"""
            <div class="error-message">
                <p style="color: orange; font-weight: bold;">Missing Compile Requirements</p>
                <p>{prereq['message']}</p>
            </div>
            """

        # Extract version number from filename (e.g. redis-7.2.4.tar.gz -> 7.2.4)
        import re
        version_match = re.search(r'redis-([0-9]+\.[0-9]+\.[0-9]+)', redis_tarfile)
        if not version_match:
            return f"""
            <div class="error-message">
                <p style="color: orange; font-weight: bold;">Invalid Redis package filename format.</p>
                <p>The filename must be in the format: redis-X.Y.Z.tar.gz (e.g., redis-7.2.4.tar.gz)</p>
            </div>
            """

        redis_version = version_match.group(1)
        with_modules = resolve_with_modules_wv(redis_version, with_modules)

        # Building with modules: this host must have every dependency (checked before extracting anything)
        if with_modules:
            module_prereq = check_redis_module_requirements()
            if not module_prereq['ok']:
                import html as _html
                return f"""
                <div class="error-message">
                    <h4 style="color: red;">❌ Missing dependencies for building Redis modules</h4>
                    <pre style="white-space: pre-wrap;">{_html.escape(module_prereq['message'])}</pre>
                    <p>Install them and try again, or build without modules. Nothing was changed.</p>
                </div>
                """

        # Find the tarball (tarball directory first, then the working directory)
        tar_path = findRedisTarball(redis_tarfile)
        if not tar_path:
            return f"""
            <div class="error-message">
                <p style="color: orange; font-weight: bold;">File not found!</p>
                <p>The file {sec.esc(redis_tarfile)} was not found in {redisTarballDir()} or in the working directory.</p>
            </div>
            """

        # Extract and compile in a temporary build area, then copy the result to redisBinaryBase.
        # The working directory stays clean.
        import html as _html
        logWrite(pareLogFile, f"Compiling Redis {sec.esc(redis_version)} from {sec.esc(tar_path)} (temporary build area)...")
        result = buildAndPublishRedis(tar_path, redis_version, with_modules)
        target_dir = result['target'].rstrip('/')

        if not result['ok']:
            logWrite(pareLogFile, f"Redis {sec.esc(redis_version)}: {result['message']}")
            details = _html.escape(result['output'][-6000:])
            if result['step'] == 'copy':
                return f"""
                <div class="warning-message">
                    <h4 style="color: orange; font-weight: bold;">Compilation Successful, But Copy Failed</h4>
                    <p>Redis {sec.esc(redis_version)} compiled successfully, but failed to copy to {sec.esc(target_dir)}. Error output:</p>
                    <pre style="padding: 10px; border-left: 4px solid orange;">{details}</pre>
                </div>
                """
            title = 'Extraction Failed!' if result['step'] == 'extract' else 'Compilation Failed!'
            return f"""
            <div class="error-message">
                <p style="color: orange; font-weight: bold;">{title}</p>
                <p>{_html.escape(result['message'])}. Error output:</p>
                <pre style="padding: 10px; border-left: 4px solid orange;">{details}</pre>
            </div>
            """

        logWrite(pareLogFile, f"Redis {sec.esc(redis_version)} compiled successfully and copied to {sec.esc(target_dir)}")
        return f"""
        <div class="success-message">
            <h4 style="color: green; font-weight: bold;">Redis {sec.esc(redis_version)} Compiled Successfully</h4>
            <p style="color: green;">Redis version {sec.esc(redis_version)} has been extracted and compiled successfully.</p>
            <div class="code-output" style="padding: 10px; border-left: 4px solid green;">
                <p>✓ Package: {sec.esc(tar_path)}</p>
                <p>✓ Compiled in a temporary build area (removed afterwards)</p>
                <p>✓ Copied to: {sec.esc(target_dir)}</p>
                <p>✓ Binary location: {sec.esc(target_dir)}/src/</p>
            </div>
        </div>
        """

    except Exception as e:
        return f"""
        <div class="error-message">
            <h4 style="color: orange; font-weight: bold;">Unexpected Error</h4>
            <p>An error occurred while extracting and compiling Redis:</p>
            <p style="color: orange;">{sec.safe_error(e)}</p>
        </div>
        """


def copy_redis_binary_remote_wv(server_ip, redis_version, source_dir):
    """
    Copies an already compiled Redis binary tree to a remote server via rsync.

    Args:
        server_ip: IP address of the remote server
        redis_version: Redis version string (e.g., 7.2.4)
        source_dir: Local directory holding the compiled Redis tree (trailing slash copies its contents)

    Returns:
        dict with success status and message
    """
    dest_dir = sec.path_inside(redisBinaryBase, f'redis-{redis_version}')

    mkdir_status, mkdir_output = runArgs(sshArgs(server_ip, 'mkdir -p ' + shq(dest_dir), options=(), compress=False))
    if mkdir_status != 0:
        return {
            'success': False,
            'message': f'Failed to create directory on {server_ip}: {mkdir_output}'
        }

    copy_status, copy_output = runArgs(
        ['rsync', '-a', '--delete', source_dir, f'{pareOSUser}@{server_ip}:{dest_dir}/']
    )
    if copy_status != 0:
        return {
            'success': False,
            'message': f'Failed to copy Redis {redis_version} to {server_ip}: {copy_output}'
        }

    return {
        'success': True,
        'message': f'Successfully copied Redis {redis_version} to {server_ip}'
    }


def copy_redis_binary_local_wv(redis_version, source_dir):
    """
    Copies a compiled Redis binary tree into the local binary directory for the given version.

    Args:
        redis_version: Redis version string (e.g., 7.2.4)
        source_dir: Directory holding the compiled Redis tree (trailing slash copies its contents)

    Returns:
        dict with success status and message
    """
    dest_dir = sec.path_inside(redisBinaryBase, f'redis-{redis_version}')

    if os.path.abspath(source_dir) == os.path.abspath(dest_dir):
        return {'success': True, 'message': f'Redis {redis_version} is already in {dest_dir}'}

    os.makedirs(dest_dir, exist_ok=True)
    copy_status, copy_output = runArgs(['rsync', '-a', source_dir, dest_dir + '/'])
    if copy_status != 0:
        return {
            'success': False,
            'message': f'Failed to copy Redis {redis_version} locally: {copy_output}'
        }

    return {
        'success': True,
        'message': f'Redis {redis_version} copied to {dest_dir}'
    }


def redis_binary_runs_wv(server_ip, binary_path, redis_version):
    """
    Checks that a Redis binary exists and runs on a server.
    A binary built on another OS or CPU architecture fails here, so this catches it before nodes are started.

    Args:
        server_ip: IP address of the server (local or remote)
        binary_path: Full path to redis-server on that server
        redis_version: Expected Redis version string

    Returns:
        True if the binary runs and reports the expected version
    """
    if is_local_server(server_ip):
        local_binary = installedRedisServer(redis_version)      # taken from the directory listing, not built from the value
        if local_binary is None:
            return False
        version_cmd = [local_binary, '--version']
    else:
        version_cmd = sshArgs(server_ip, shq(binary_path) + ' --version',
                              ('-q', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', '-o', 'StrictHostKeyChecking no'), compress=False)

    version_status, version_output = runArgs(version_cmd)
    return version_status == 0 and f'v={redis_version}' in version_output


def redis_cli_wv(node_ip, port_number, redis_version, *command):
    """
    Runs a redis-cli command against a node using the redis-cli of the given version.

    Returns:
        stdout of the command, or None if the node could not be reached
    """
    if not isSafeHost(node_ip):
        return None
    cli_args = [f"{redisBinaryBase}redis-{redis_version}/src/redis-cli", '-h', node_ip, '-p', str(port_number), '--no-auth-warning']
    if redisPwdAuthentication == 'on':
        cli_args += ['-a', redisPwd]
    cli_args += list(command)

    try:
        result = subprocess.run(cli_args, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None

    return result.stdout if result.returncode == 0 else None


def redis_node_ping_wv(node_ip, port_number, redis_version):
    """
    Returns True if the node answers PONG.
    """
    output = redis_cli_wv(node_ip, port_number, redis_version, 'ping')
    return output is not None and 'PONG' in output


def redis_cluster_state_wv(node_ip, port_number, redis_version):
    """
    Reads cluster_state from a node.

    Returns:
        'ok', 'fail', or None if the node could not be queried
    """
    output = redis_cli_wv(node_ip, port_number, redis_version, 'cluster', 'info')
    if output is None:
        return None

    for line in output.splitlines():
        if line.startswith('cluster_state:'):
            return line.split(':', 1)[1].strip()
    return None


def redis_node_empty_wv(node_ip, port_number, redis_version):
    """
    Checks that a node is fresh enough for 'redis-cli --cluster create':
    it knows no other nodes and holds no keys (data left from an earlier run makes creation fail).

    Returns:
        (True, '') if the node is empty, otherwise (False, reason)
    """
    cluster_output = redis_cli_wv(node_ip, port_number, redis_version, 'cluster', 'info')
    dbsize_output = redis_cli_wv(node_ip, port_number, redis_version, 'dbsize')
    if cluster_output is None or dbsize_output is None:
        return False, 'could not be queried'

    known_nodes = 0
    for line in cluster_output.splitlines():
        if line.startswith('cluster_known_nodes:'):
            known_nodes = int(line.split(':', 1)[1].strip())

    keys = int(dbsize_output.strip() or 0)
    if known_nodes > 1:
        return False, f'already knows {known_nodes - 1} other cluster node(s)'
    if keys > 0:
        return False, f'holds {keys} key(s) from an earlier run (its data directory must be cleared)'
    return True, ''


#step2 extract & compile
def redisNewBinaryCopier_wv(redis_version, mode='copy', with_modules=False):
    """
    Distributes a Redis version to all servers in the cluster. A binary compiled here only runs on a
    server with the same OS and CPU, so:
      mode 'copy' ("Deploy a compiled version"): every server receives the compiled binary tree via rsync;
                  a server with another OS or CPU is reported, nothing is compiled.
      mode 'auto' ("Compile & Distribute"): servers with the same OS and CPU receive the compiled
                  tree; only a server that differs compiles Redis itself from the tarball.

    Args:
        redis_version: The version of Redis to distribute (e.g., 7.2.4)
        mode: 'copy' or 'auto'
        with_modules: Redis 8+ only: a server that compiles itself builds with the bundled modules

    Returns:
        HTML-formatted result of the operation
    """
    try:
        # Validate version format
        import re
        if not re.match(r'^\d+\.\d+\.\d+$', redis_version):
            return f"""
            <div class="error-message">
                <p style="color: orange; font-weight: bold;">Invalid Redis Version Format</p>
                <p>The version must be in the format X.Y.Z (e.g., 7.2.4)</p>
            </div>
            """

        # Construct source directory path
        source_dir = sec.path_inside(redisBinaryBase, f'redis-{sec.esc(redis_version)}') + '/'
        tar_file = f"redis-{sec.esc(redis_version)}.tar.gz"

        # Copying needs the compiled binary tree on this server.
        if mode == 'copy' and not os.path.exists(source_dir):
            return f"""
            <div class="error-message">
                <p style="color: orange; font-weight: bold;">Source Directory Not Found</p>
                <p>The Redis {sec.esc(redis_version)} binaries directory was not found at:</p>
                <p>{sec.esc(source_dir)}</p>
                <p>Please compile Redis {sec.esc(redis_version)} first.</p>
            </div>
            """

        # Results container
        results = []
        successful_copies = 0
        failed_copies = 0
        skipped_servers = 0
        remote_compiled = 0
        remote_copied = 0

        # Collect unique server IPs to avoid redundant copying
        unique_servers = set()
        for node in pareNodes:
            if node[4]:  # Only consider active nodes
                unique_servers.add(node[0][0])

        # Separate local and remote servers
        local_servers = []
        remote_servers = []
        
        for server_ip in unique_servers:
            if is_local_server(server_ip):
                local_servers.append(server_ip)
            else:
                remote_servers.append(server_ip)

        # Handle local servers - binaries already compiled locally
        for server_ip in local_servers:
            results.append(f"<p>⏭️ Skipping local server {sec.esc(server_ip)} - binaries already compiled locally</p>")
            skipped_servers += 1

        # Handle remote servers
        local_platform = serverPlatform(None)
        for server_ip in remote_servers:
            # Check if server is reachable
            if not pingServer(server_ip):
                results.append(f"<p style='color: orange;'>⚠️ Server {sec.esc(server_ip)} is not reachable</p>")
                failed_copies += 1
                continue

            # Same OS and CPU: the binary compiled here runs there. Another OS or CPU: it cannot.
            remote_platform = serverPlatform(server_ip)
            compile_there = (mode == 'auto' and remote_platform is not None and remote_platform != local_platform)

            if compile_there:
                # This server differs from the host: it compiles Redis itself
                if not findRedisTarball(tar_file):
                    results.append(f"<p style='color: red;'>❌ Redis tarball not found locally: {sec.esc(tar_file)} (looked in {redisTarballDir()} and the working directory)</p>")
                    failed_copies += 1
                    continue

                results.append(f"<p>🔧 {sec.esc(server_ip)} is {sec.esc(remote_platform)} (this server: {sec.esc(local_platform)}), compiling Redis {sec.esc(redis_version)} there...</p>")

                compile_result = compile_redis_remote_wv(
                    server_ip, tar_file, redis_version, resolve_with_modules_wv(redis_version, with_modules))

                if compile_result['success']:
                    results.append(f"<p style='color: green;'>✅ Successfully compiled Redis {sec.esc(redis_version)} on {sec.esc(server_ip)}</p>")
                    successful_copies += 1
                    remote_compiled += 1
                else:
                    results.append(f"<p style='color: red;'>❌ Failed to compile Redis {sec.esc(redis_version)} on {sec.esc(server_ip)}: {sec.esc(compile_result.get('message', 'Unknown error'))}</p>")
                    failed_copies += 1
            else:
                if remote_platform is None:
                    results.append(f"<p style='color: red;'>❌ Could not read the OS and CPU of {sec.esc(server_ip)} over SSH.</p>")
                    failed_copies += 1
                    continue
                # A binary compiled here only runs on a server with the same OS and CPU
                platform_problem = platform_copy_problem_wv(server_ip, local_platform, remote_platform)
                if platform_problem:
                    results.append(f"<p style='color: red;'>❌ {sec.esc(platform_problem)}</p>")
                    failed_copies += 1
                    continue

                # Copy the already compiled binaries to the remote server.
                results.append(f"<p>📦 Copying compiled Redis {sec.esc(redis_version)} to remote server {sec.esc(server_ip)} (same OS and CPU)...</p>")

                copy_result = copy_redis_binary_remote_wv(server_ip, redis_version, source_dir)

                if copy_result['success']:
                    results.append(f"<p style='color: green;'>✅ {sec.esc(copy_result['message'])}</p>")
                    successful_copies += 1
                    remote_copied += 1
                else:
                    results.append(f"<p style='color: red;'>❌ {sec.esc(copy_result['message'])}</p>")
                    failed_copies += 1

        # Generate the summary report
        summary = f"""
        <div class="results-summary">
            <h4>Binary Distribution Summary</h4>
            <p>Total unique servers: {len(unique_servers)}</p>
            <p>Local servers (skipped - already compiled): {skipped_servers}</p>
            <p>Remote servers copied: {remote_copied} &middot; compiled on their own: {remote_compiled}</p>
            <p>Successfully processed: {successful_copies} servers</p>
            <p>Failed: {failed_copies} servers</p>
        </div>
        """

        # Combine summary and detailed results (data-failed lets the web UI chain steps reliably)
        return f"""
        <div class="operation-results" data-failed="{failed_copies}">
            {summary}
            <h4>Details:</h4>
            <div class="operation-details">
                {"".join(results)}
            </div>
        </div>
        """

    except Exception as e:
        return f"""
        <div class="error-message">
            <h4 style="color: orange; font-weight: bold;">Unexpected Error</h4>
            <p>An error occurred while distributing Redis binaries:</p>
            <p style="color: orange;">{sec.safe_error(e)}</p>
        </div>
        """

#restart all slave nodes with new redis version
def restartAllSlaves_wv(wait_seconds=60, redis_version=None, progress_callback=None):
    """
    Restarts all slave nodes in the cluster with a delay between each restart.
    If redis_version is provided, updates the nodes to use that version.
    
    Args:
        wait_seconds: Number of seconds to wait between node restarts
        redis_version: Optional Redis version to upgrade to (e.g. '7.2.4')
        
    Returns:
        HTML-formatted result of the operation
    """
    results = []
    success_count = 0
    error_count = 0
    
    try:
        # Store original values to restore later
        global redisBinaryDir
        global redisVersion
        original_binary_dir = redisBinaryDir
        original_version = redisVersion

        # Update Redis version and binary directory if specified
        if redis_version:
            logWrite(pareLogFile, f"Updating Redis binary directory to use version {redis_version}")
            redisVersion = redis_version
            redisBinaryDir = f"{redisBinaryBase}redis-{redis_version}/src/"
            results.append(f"Updated Redis binary path to: {redisBinaryDir}")

        # Get slave nodes from the cluster
        slave_nodes = []
        
        # Log operation start
        log_message = f"Starting rolling restart of all slave nodes"
        if redis_version:
            log_message += f" with upgrade to Redis {redis_version}"
        logWrite(pareLogFile, log_message)
        results.append(log_message)
        
        # Find all active slave nodes
        for node_index, pareNode in enumerate(pareNodes, start=1):
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            
            if pareNode[4]:  # If node is active
                if pingredisNode(nodeIP, portNumber):
                    # Check if this is a slave node
                    if slaveORMasterNode(nodeIP, portNumber) == 'S':
                        dedicateCpuCores = pareNode[2][0]
                        slave_nodes.append({
                            'ip': nodeIP,
                            'port': portNumber,
                            'node_index': node_index,
                            'cpu_cores': dedicateCpuCores
                        })
        
        # If no slave nodes found
        if not slave_nodes:
            # Restore original binary directory
            if redis_version:
                redisBinaryDir = original_binary_dir

            return f"""
            <div class="warning-message">
                <h4 style="color: #856404; font-weight: bold;">No Slave Nodes Found</h4>
                <p>No active slave nodes were found in the cluster.</p>
                <p>You may restart master nodes separately after verifying cluster health.</p>
            </div>
            """
        
        # Process each slave node
        results.append(f"Found {len(slave_nodes)} slave nodes to restart.")
        
        for i, node in enumerate(slave_nodes):
            node_display = f"{node['ip']}:{node['port']} (Node #{node['node_index']})"
            results.append(f"Processing slave node {i+1}/{len(slave_nodes)}: {node_display}")
            
            try:
                # Perform the restart
                if redis_version:
                    results.append(f"Restarting slave node with Redis {redis_version}: {node_display}")
                    # Call restartNode with the redis_version parameter
                    restartNode(node['ip'], str(node['node_index']), node['port'], node['cpu_cores'], redis_version)
                else:
                    results.append(f"Restarting slave node with default Redis version: {node_display}")
                    # Call restartNode without specifying a version
                    restartNode(node['ip'], str(node['node_index']), node['port'], node['cpu_cores'])
                
                # Verify node is back online
                sleep(5)  # Give node time to start
                if pingredisNode(node['ip'], node['port']):
                    success_count += 1
                    success_message = f"<span style='color: green;'>✓ Successfully restarted {node_display}</span>"
                    results.append(success_message)
                    if progress_callback:
                        progress_callback(success_message)
                    
                    # Check Redis version if update was requested
                    if redis_version:
                        version_status, version_output = redisCliQuery(node['ip'], node['port'], ['info', 'server'], grep=['redis_version'])
                        if version_status == 0 and 'redis_version' in version_output:
                            current_version = version_output.split(':')[1].strip()
                            if current_version == redis_version:
                                results.append(f"<span style='color: green;'>✓ Node {node_display} now running Redis {current_version}</span>")
                            else:
                                results.append(f"<span style='color: orange;'>⚠ Node {node_display} running Redis {current_version} (expected {sec.esc(redis_version)})</span>")
                        else:
                            results.append(f"<span style='color: orange;'>⚠ Could not verify Redis version for {node_display}</span>")
                else:
                    error_count += 1
                    results.append(f"<span style='color: red;'>✗ Failed to restart {node_display}</span>")
                
                # Wait between restarts if not the last node
                if i < len(slave_nodes) - 1 and wait_seconds > 0:
                    results.append(f"Waiting {wait_seconds} seconds before next restart...")
                    sleep(wait_seconds)
            
            except Exception as e:
                error_count += 1
                results.append(f"<span style='color: red;'>✗ Error processing {node_display}: {sec.safe_error(e)}</span>")
        
        # After all operations are complete, restore original values if needed
        if redis_version:
            # Only restore for this function's scope - the nodes should keep using new version
            redisVersion = original_version
            redisBinaryDir = original_binary_dir

        # Log completion
        logWrite(pareLogFile, f"Completed restarting slave nodes. Success: {success_count}, Errors: {error_count}")
        results.append(f"Completed slave node restart process.")
        
        # Format the results as HTML
        result_details = "<br>".join(results)
        
        if error_count == 0:
            return f"""
            <div class="success-message">
                <h4 style="color: green; font-weight: bold;">All Slave Nodes Restarted Successfully</h4>
                <p>Successfully restarted {success_count} slave nodes.</p>
                <div class="code-output" style="padding: 10px; border-left: 4px solid green; margin-top: 10px; max-height: 400px; overflow-y: auto;">
                    {result_details}
                </div>
                <p style="margin-top: 10px;">Cluster should be healthy with all slave nodes running the new version.</p>
                <p>You may restart master nodes next after verifying cluster health.</p>
            </div>
            """
        elif success_count > 0:
            return f"""
            <div class="warning-message">
                <h4 style="color: #856404; font-weight: bold;">Slave Nodes Restarted with Warnings</h4>
                <p>Restarted {success_count} slave nodes successfully. Failed to restart {error_count} nodes.</p>
                <div class="code-output" style="padding: 10px; border-left: 4px solid #856404; margin-top: 10px; max-height: 400px; overflow-y: auto;">
                    {result_details}
                </div>
                <p style="margin-top: 10px;">Please check the errors and try again for failed nodes.</p>
            </div>
            """
        else:
            return f"""
            <div class="error-message">
                <h4 style="color: red; font-weight: bold;">Failed to Restart Slave Nodes</h4>
                <p>Failed to restart any slave nodes.</p>
                <div class="code-output" style="padding: 10px; border-left: 4px solid red; margin-top: 10px; max-height: 400px; overflow-y: auto;">
                    {result_details}
                </div>
                <p style="margin-top: 10px;">Please check the errors and try again.</p>
            </div>
            """
    
    except Exception as e:
        # Make sure we restore the binary directory even if there's an exception
        if 'original_binary_dir' in locals() and redis_version:
            redisBinaryDir = original_binary_dir

        return f"""
        <div class="error-message">
            <h4 style="color: red; font-weight: bold;">Unexpected Error</h4>
            <p>An error occurred during the slave node restart process:</p>
            <p style="color: red;">{sec.safe_error(e)}</p>
        </div>
        """

#update redisVersion in pareConfig.py
def update_redis_config_wv(new_redis_version):
    """
    Update Redis version in configuration files for web UI.
    """
    try:
        new_redis_version = sec.valid_version(new_redis_version)
        # Get current configuration
        from pareConfig import redisVersion, redisBinaryDir

        # Check if version is the same
        if new_redis_version == redisVersion:
            return f"""
            <div class="warning-message">
                <h4 style="color: orange; font-weight: bold;">No Change Required</h4>
                <p>The specified version is already the current version (Redis {sec.esc(new_redis_version)}).</p>
            </div>
            """

        # Check if new binary directory exists
        new_binary_dir = sec.path_inside(os.path.dirname(os.path.normpath(redisBinaryDir)), f'redis-{new_redis_version}') + '/'
        if not os.path.exists(new_binary_dir):
            return f"""
            <div class="error-message">
                <h4 style="color: red; font-weight: bold;">Binary Directory Not Found</h4>
                <p>The binary directory for Redis {sec.esc(new_redis_version)} ({sec.esc(new_binary_dir)}) does not exist.</p>
                <p>Please compile Redis {sec.esc(new_redis_version)} first.</p>
            </div>
            """

        # Update configuration file
        success = True
        success = success and changePareConfigFile(f"redisVersion = '{redisVersion}'",
                                                 f"redisVersion = '{new_redis_version}'")
        success = success and changePareConfigFile(f"redisTarFile = 'redis-{redisVersion}.tar.gz'",
                                                 f"redisTarFile = 'redis-{new_redis_version}.tar.gz'")

        if success:
            # Get node information for display
            node_info = []
            for i, pareNode in enumerate(pareNodes, 1):
                if pareNode[4]:  # If node is active
                    nodeIP = pareNode[0][0]
                    portNumber = pareNode[1][0]
                    _, version_output = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])
                    node_info.append(f"<tr><td>{i}</td><td>{sec.esc(nodeIP)}</td><td>{sec.esc(portNumber)}</td><td>{version_output.strip()}</td></tr>")

            node_table = f"""
            <table>
                <tr>
                    <th>Node #</th>
                    <th>IP</th>
                    <th>Port</th>
                    <th>Redis Version</th>
                </tr>
                {''.join(node_info)}
            </table>
            """

            return f"""
            <div class="success-message">
                <h4 style="color: green; font-weight: bold;">Configuration Updated Successfully</h4>
                <p>Redis version in configuration updated from {redisVersion} to {sec.esc(new_redis_version)}.</p>
                <p>Binary directory updated to: {sec.esc(new_binary_dir)}</p>
                <p>Current node versions:</p>
                {node_table}
                <p><strong>Note:</strong> To complete upgrade, switch masters and restart them to take effect.</p>
            </div>
            """
        else:
            return f"""
            <div class="error-message">
                <h4 style="color: red; font-weight: bold;">Configuration Update Failed</h4>
                <p>Failed to update Redis version in configuration files.</p>
            </div>
            """
    except Exception as e:
        return f"""
        <div class="error-message">
            <h4 style="color: red; font-weight: bold;">Error Updating Configuration</h4>
            <p>Error: {sec.safe_error(e)}</p>
        </div>
        """


# redis version control
def redisNodesVersionControl_wv():
    """
    Get Redis version information for all nodes in the cluster.
    Returns HTML-formatted table showing all nodes and their Redis versions.
    """
    try:
        restart_in_progress, restart_node = get_version_control_restart_state()

        # Reload pareConfig to get the latest redisVersion
        import importlib
        import sys
        importlib.reload(sys.modules['pareConfig'])
        from pareConfig import redisVersion as configured_version

        # Container for results
        node_versions = []
        inconsistent_versions = False

        # Check each active node
        for i, pareNode in enumerate(pareNodes):
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            node_num = i + 1

            if not pareNode[4]:  # Skip inactive nodes
                continue

            # Get node role
            role = slaveORMasterNode(nodeIP, portNumber)
            node_role = "Master" if role == "M" else "Replica" if role == "S" else "Unknown"

            # Check if node is reachable
            if not pingredisNode(nodeIP, portNumber):
                node_versions.append({
                    "node_id": node_num,
                    "ip": nodeIP,
                    "port": portNumber,
                    "role": node_role,
                    "version": "Unreachable",
                    "status": "error"
                })
                continue

            # Get Redis version from the node
            cmd_status, cmd_output = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])

            if cmd_status != 0 or "redis_version" not in cmd_output:
                node_version = "Error"
                status = "error"
            else:
                node_version = cmd_output.split(":")[1].strip()
                # Check if version matches configured version
                if node_version != configured_version:
                    status = "warning"
                    inconsistent_versions = True
                else:
                    status = "ok"

            node_versions.append({
                "node_id": node_num,
                "ip": nodeIP,
                "port": portNumber,
                "role": node_role,
                "version": node_version,
                "status": status
            })

        # Format the HTML output
        html_output = f"""
        <div class="version-control-container">
            <h3>Redis Version Control</h3>
            <div class="version-summary">
                <p>Configured Redis Version: <strong>{configured_version}</strong></p>
                <p class="{'warning-text' if inconsistent_versions else ''}">
                    {("⚠️ Inconsistent versions detected, restart node(s) to fix" if inconsistent_versions else "✓ All nodes running configured version")}
                </p>
                {f'<p class="warning-text">⏳ Restart in progress for <strong>{sec.esc(restart_node)}</strong>. Please wait for the result before starting another restart.</p>' if restart_in_progress else ''}
            </div>
            
            <table class="version-table">
                <thead>
                    <tr>
                        <th>Node #</th>
                        <th>IP:Port</th>
                        <th>Role</th>
                        <th>Version</th>
                        <th>Status</th>
                    </tr>
                </thead>
                <tbody>
        """

        for node in node_versions:
            status_class = {
                "ok": "status-ok",
                "warning": "status-warning",
                "error": "status-error"
            }.get(node["status"], "")

            # Create status cell with hover tooltip for warning status
            if node["status"] == "warning":
                node_address = f"{node['ip']}:{node['port']}"
                is_master = "true" if node["role"] == "Master" else "false"
                restart_disabled_attr = "disabled" if restart_in_progress else ""
                restart_onclick = "" if restart_in_progress else f"onclick=\"restartNodeFromVersion('{node_address}', {is_master})\""
                status_cell = f'''
                    <div class="warning-icon-container">
                        <span class="warning-icon">⚠️</span>
                        <div class="restart-tooltip">
                            <p>Node needs restart to apply new version</p>
                            <button class="restart-btn" {restart_onclick} {restart_disabled_attr}>
                                🔄 Restart Node
                            </button>
                        </div>
                    </div>
                '''
            elif node["status"] == "ok":
                status_cell = "✓"
            elif node["status"] == "error":
                status_cell = "❌"
            else:
                status_cell = "?"

            # Add role-based styling class
            role_class = "version-master-row" if node["role"] == "Master" else "version-replica-row"

            html_output += f"""
                <tr class="{status_class} {role_class}">
                    <td>{node["node_id"]}</td>
                    <td>{node["ip"]}:{node["port"]}</td>
                    <td><strong>{node["role"]}</strong></td>
                    <td>{node["version"]}</td>
                    <td>{status_cell}</td>
                </tr>
            """

        html_output += """
                </tbody>
            </table>
        </div>
        """

        return html_output

    except Exception as e:
        return f"""
        <div class="error-message">
            <h4>Error Retrieving Version Information</h4>
            <p>An error occurred: {sec.safe_error(e)}</p>
        </div>
        """


# ============================================================================
# CLUSTER MAKER FUNCTIONS - Web Interface for Creating Redis Cluster
# ============================================================================

def get_available_redis_versions_wv():
    """
    Get list of available Redis versions (compiled versions in redisBinaryBase).
    Also checks for tar.gz files that could be compiled.
    
    Returns:
        dict with 'compiled' and 'available' lists
    """
    import re
    compiled_versions = []
    tarball_versions = []
    
    try:
        # Check for compiled Redis versions in redisBinaryBase
        if os.path.exists(redisBinaryBase):
            for item in os.listdir(redisBinaryBase):
                if item.startswith('redis-') and os.path.isdir(os.path.join(redisBinaryBase, item)):
                    # Check if it's actually compiled (has redis-server binary)
                    binary_path = os.path.join(redisBinaryBase, item, 'src', 'redis-server')
                    if os.path.exists(binary_path):
                        version = item.replace('redis-', '')
                        if re.match(r'^\d+\.\d+\.\d+$', version):
                            compiled_versions.append(version)
        
        # Check for available tar.gz files: the tarball directory, plus older ones in the working directory
        tarball_files = sorted({item for d in (redisTarballDir(), '.') if os.path.isdir(d) for item in os.listdir(d)})
        for item in tarball_files:
            if item.startswith('redis-') and item.endswith('.tar.gz'):
                version = item.replace('redis-', '').replace('.tar.gz', '')
                if re.match(r'^\d+\.\d+\.\d+$', version):
                    tarball_versions.append(version)
        
        # Sort versions (newest first)
        compiled_versions.sort(key=lambda v: [int(x) for x in v.split('.')], reverse=True)
        tarball_versions.sort(key=lambda v: [int(x) for x in v.split('.')], reverse=True)
        
        return {
            'compiled': compiled_versions,
            'tarballs': tarball_versions,
            'current': redisVersion
        }
    except Exception as e:
        return {
            'compiled': [],
            'tarballs': [],
            'current': redisVersion,
            'error': sec.safe_error(e)
        }


def check_cluster_exists_wv():
    """
    Check if a Redis cluster has already been created.
    
    Returns:
        dict: {
            'exists': bool - True if cluster exists,
            'message': str - Status message,
            'html': str - HTML formatted status
        }
    """
    cluster_exists = os.path.isfile('paredicma.done')
    
    if cluster_exists:
        return {
            'exists': True,
            'message': 'Redis cluster already exists',
            'html': f"""
            <div class="warning-message">
                <h4 style="color: orange;">⚠️ Cluster Already Exists</h4>
                <p>A Redis cluster has already been created. The marker file <code>paredicma.done</code> exists.</p>
                <p>To recreate the cluster, you must first remove this file manually:</p>
                <pre style="padding: 10px; border-left: 4px solid orange;">rm paredicma.done</pre>
            </div>
            """
        }
    else:
        return {
            'exists': False,
            'message': 'No cluster exists yet',
            'html': f"""
            <div class="info-message">
                <h4 style="color: #17a2b8;">ℹ️ Ready for Cluster Creation</h4>
                <p>No existing cluster detected. You can proceed with cluster creation.</p>
            </div>
            """
        }


def get_cluster_preview_wv(replication_number=1):
    """
    Get a preview of the cluster configuration before creation.
    Shows which nodes will be masters and which will be replicas.
    
    Args:
        replication_number: Number of replicas per master (0, 1, 2, etc.)
        
    Returns:
        HTML formatted cluster preview
    """
    try:
        replication_number = int(replication_number)
        
        # Count active nodes
        active_nodes = [node for node in pareNodes if node[4]]
        total_nodes = len(active_nodes)
        
        # Redis cluster requires minimum 3 masters
        min_masters = 3
        nodes_per_shard = 1 + replication_number  # 1 master + N replicas
        required_nodes = min_masters * nodes_per_shard
        
        # Check if we have enough nodes
        if total_nodes < required_nodes:
            return f"""
            <div class="error-message">
                <h4 style="color: red;">❌ Insufficient Nodes</h4>
                <p>You need at least <strong>{required_nodes}</strong> nodes for this configuration:</p>
                <ul>
                    <li>Minimum masters required: {min_masters}</li>
                    <li>Replicas per master: {sec.esc(replication_number)}</li>
                    <li>Total nodes needed: {min_masters} × (1 + {sec.esc(replication_number)}) = {required_nodes}</li>
                    <li>Available active nodes: {total_nodes}</li>
                </ul>
                <p>Please add more nodes or reduce the replication factor.</p>
            </div>
            """
        
        # Calculate actual distribution
        num_masters = total_nodes // nodes_per_shard
        num_replicas = num_masters * replication_number
        slots_per_master = 16384 // num_masters
        
        # Get unique servers
        servers = list(set([node[0][0] for node in active_nodes]))
        
        # Build preview HTML
        html = f"""
        <div class="cluster-preview">
            <h4 style="color: #28a745;">📊 Cluster Configuration Preview</h4>
            
            <div class="config-summary" style="padding: 15px; margin: 10px 0; border-left: 4px solid #28a745;">
                <table class="config-table" style="width: 100%;">
                    <tr><td><strong>Total Active Nodes:</strong></td><td>{total_nodes}</td></tr>
                    <tr><td><strong>Master Nodes:</strong></td><td>{num_masters}</td></tr>
                    <tr><td><strong>Replica Nodes:</strong></td><td>{num_replicas}</td></tr>
                    <tr><td><strong>Replication Factor:</strong></td><td>{sec.esc(replication_number)}</td></tr>
                    <tr><td><strong>Slots per Master:</strong></td><td>~{slots_per_master}</td></tr>
                    <tr><td><strong>Unique Servers:</strong></td><td>{len(servers)}</td></tr>
                    <tr><td><strong>Redis Version:</strong></td><td>{redisVersion}</td></tr>
                </table>
            </div>
            
            <h5>Node Distribution:</h5>
            <table class="node-table" style="width: 100%; border-collapse: collapse;">
                <thead>
                    <tr class="table-header">
                        <th style="padding: 8px; border: 1px solid #ddd;">#</th>
                        <th style="padding: 8px; border: 1px solid #ddd;">IP Address</th>
                        <th style="padding: 8px; border: 1px solid #ddd;">Port</th>
                        <th style="padding: 8px; border: 1px solid #ddd;">Max Memory</th>
                        <th style="padding: 8px; border: 1px solid #ddd;">CPU Cores</th>
                        <th style="padding: 8px; border: 1px solid #ddd;">Expected Role</th>
                    </tr>
                </thead>
                <tbody>
        """
        
        for idx, node in enumerate(active_nodes):
            node_ip = node[0][0]
            node_port = node[1][0]
            cpu_cores = node[2][0]
            max_mem = node[3][0]
            
            # Determine expected role (Redis distributes automatically, this is approximate)
            if replication_number == 0:
                expected_role = "Master"
                role_color = "#28a745"
            elif idx < num_masters:
                expected_role = "Master (likely)"
                role_color = "#28a745"
            else:
                expected_role = "Replica (likely)"
                role_color = "#6c757d"
            
            html += f"""
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;">{idx + 1}</td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{sec.esc(node_ip)}</td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{node_port}</td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{max_mem}</td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{cpu_cores}</td>
                    <td style="padding: 8px; border: 1px solid #ddd; color: {role_color};">{expected_role}</td>
                </tr>
            """
        
        html += """
                </tbody>
            </table>
            
            <div class="note-box">
                <strong>Note:</strong> Redis Cluster automatically distributes masters and replicas. 
                The actual role assignment may differ from the preview to optimize for fault tolerance.
            </div>
        </div>
        """
        
        return html
        
    except Exception as e:
        return f"""
        <div class="error-message">
            <h4>Error Generating Preview</h4>
            <p>An error occurred: {sec.safe_error(e)}</p>
        </div>
        """


def check_tcp_port(host, port, timeout=2):
    """
    Check if a TCP port is open on the given host.
    
    Args:
        host: IP address or hostname
        port: Port number to check
        timeout: Connection timeout in seconds
        
    Returns:
        True if port is open, False otherwise
    """
    import socket
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, int(port)))
        sock.close()
        return result == 0
    except Exception:
        return False


def validate_cluster_nodes_wv():
    """
    Validate all nodes before cluster creation.
    Checks server reachability (ICMP), TCP port connectivity, and Redis cluster bus port.
    
    Returns:
        dict with validation results and HTML output
    """
    try:
        results = {
            'valid': True,
            'total_nodes': 0,
            'reachable_servers': 0,
            'unreachable_servers': [],
            'active_nodes': 0,
            'inactive_nodes': 0,
            'port_checks': {
                'passed': 0,
                'failed': 0
            },
            'bus_port_checks': {
                'passed': 0,
                'failed': 0
            },
            'warnings': [],
            'errors': [],
            'node_details': []  # Detailed per-node results
        }
        
        servers_checked = {}
        active_nodes = []
        
        for idx, node in enumerate(pareNodes):
            node_ip = node[0][0]
            node_port = node[1][0]
            is_active = node[4]
            
            results['total_nodes'] += 1
            
            if not is_active:
                results['inactive_nodes'] += 1
                continue
                
            results['active_nodes'] += 1
            active_nodes.append(node)
            
            node_detail = {
                'index': idx + 1,
                'ip': node_ip,
                'port': node_port,
                'bus_port': int(node_port) + 10000,
                'icmp': False,
                'tcp_port': False,
                'tcp_bus_port': False,
                'status': 'unknown'
            }
            
            # Check server reachability via ICMP (once per server)
            if node_ip not in servers_checked:
                if pingServer(node_ip):
                    servers_checked[node_ip] = True
                    results['reachable_servers'] += 1
                    node_detail['icmp'] = True
                else:
                    servers_checked[node_ip] = False
                    results['unreachable_servers'].append(node_ip)
                    results['errors'].append(f"Server {node_ip} is unreachable (ICMP ping failed)")
                    results['valid'] = False
            else:
                node_detail['icmp'] = servers_checked[node_ip]
            
            # Only check TCP ports if server is reachable
            if servers_checked.get(node_ip, False):
                # Check Redis node port (TCP)
                if check_tcp_port(node_ip, node_port):
                    results['port_checks']['passed'] += 1
                    node_detail['tcp_port'] = True
                else:
                    results['port_checks']['failed'] += 1
                    node_detail['tcp_port'] = False
                    # Port not open is a warning for new cluster (ports won't be open until nodes start)
                    results['warnings'].append(f"Node {node_ip}:{node_port} - TCP port {node_port} is not open (expected if node not started)")
                
                # Check Redis cluster bus port (node_port + 10000)
                bus_port = int(node_port) + 10000
                if check_tcp_port(node_ip, bus_port):
                    results['bus_port_checks']['passed'] += 1
                    node_detail['tcp_bus_port'] = True
                else:
                    results['bus_port_checks']['failed'] += 1
                    node_detail['tcp_bus_port'] = False
                    # Bus port not open is a warning for new cluster
                    results['warnings'].append(f"Node {node_ip}:{node_port} - Cluster bus port {bus_port} is not open (expected if node not started)")
            
            # Determine overall node status
            if node_detail['icmp']:
                if node_detail['tcp_port'] and node_detail['tcp_bus_port']:
                    node_detail['status'] = 'ready'
                elif not node_detail['tcp_port'] and not node_detail['tcp_bus_port']:
                    node_detail['status'] = 'not_started'
                else:
                    node_detail['status'] = 'partial'
            else:
                node_detail['status'] = 'unreachable'
            
            results['node_details'].append(node_detail)
        
        # Minimum node check
        if results['active_nodes'] < 3:
            results['errors'].append(f"Minimum 3 nodes required. Only {results['active_nodes']} active nodes found.")
            results['valid'] = False
        
        # Build HTML output
        if results['valid']:
            status_class = "success-message"
            status_icon = "✅"
            status_text = "All Validations Passed"
        else:
            status_class = "error-message"
            status_icon = "❌"
            status_text = "Validation Failed"
        
        html = f"""
        <div class="{status_class}">
            <h4>{status_icon} {status_text}</h4>
            
            <table class="validation-table" style="width: 100%; margin: 10px 0; border-collapse: collapse;">
                <tr><td style="padding: 5px; border-bottom: 1px solid #ddd;"><strong>Total Nodes in Config:</strong></td><td style="padding: 5px; border-bottom: 1px solid #ddd;">{results['total_nodes']}</td></tr>
                <tr><td style="padding: 5px; border-bottom: 1px solid #ddd;"><strong>Active Nodes:</strong></td><td style="padding: 5px; border-bottom: 1px solid #ddd;">{results['active_nodes']}</td></tr>
                <tr><td style="padding: 5px; border-bottom: 1px solid #ddd;"><strong>Inactive Nodes:</strong></td><td style="padding: 5px; border-bottom: 1px solid #ddd;">{results['inactive_nodes']}</td></tr>
                <tr><td style="padding: 5px; border-bottom: 1px solid #ddd;"><strong>Servers Reachable (ICMP):</strong></td><td style="padding: 5px; border-bottom: 1px solid #ddd;">{results['reachable_servers']} / {len(servers_checked)}</td></tr>
                <tr><td style="padding: 5px; border-bottom: 1px solid #ddd;"><strong>Node Ports Open (TCP):</strong></td><td style="padding: 5px; border-bottom: 1px solid #ddd;">{results['port_checks']['passed']} / {results['port_checks']['passed'] + results['port_checks']['failed']}</td></tr>
                <tr><td style="padding: 5px; border-bottom: 1px solid #ddd;"><strong>Bus Ports Open (TCP):</strong></td><td style="padding: 5px; border-bottom: 1px solid #ddd;">{results['bus_port_checks']['passed']} / {results['bus_port_checks']['passed'] + results['bus_port_checks']['failed']}</td></tr>
            </table>
            
            <h5 style="margin-top: 15px;">Node Details:</h5>
            <table style="width: 100%; margin: 10px 0; border-collapse: collapse; font-size: 0.9em;">
                <tr class="table-header">
                    <th style="padding: 8px; border: 1px solid #ddd; text-align: left;">#</th>
                    <th style="padding: 8px; border: 1px solid #ddd; text-align: left;">Node</th>
                    <th style="padding: 8px; border: 1px solid #ddd; text-align: center;">ICMP</th>
                    <th style="padding: 8px; border: 1px solid #ddd; text-align: center;">Port</th>
                    <th style="padding: 8px; border: 1px solid #ddd; text-align: center;">Bus Port</th>
                    <th style="padding: 8px; border: 1px solid #ddd; text-align: left;">Status</th>
                </tr>
        """
        
        for detail in results['node_details']:
            icmp_icon = "✅" if detail['icmp'] else "❌"
            port_icon = "✅" if detail['tcp_port'] else "⚠️"
            bus_icon = "✅" if detail['tcp_bus_port'] else "⚠️"
            
            if detail['status'] == 'ready':
                status_badge = '<span style="background-color: #28a745; color: white; padding: 2px 8px; border-radius: 3px;">Ready</span>'
            elif detail['status'] == 'not_started':
                status_badge = '<span style="background-color: #ffc107; color: black; padding: 2px 8px; border-radius: 3px;">Not Started</span>'
            elif detail['status'] == 'partial':
                status_badge = '<span style="background-color: #fd7e14; color: white; padding: 2px 8px; border-radius: 3px;">Partial</span>'
            else:
                status_badge = '<span style="background-color: #dc3545; color: white; padding: 2px 8px; border-radius: 3px;">Unreachable</span>'
            
            html += f"""
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;">{detail['index']}</td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{detail['ip']}:{detail['port']}</td>
                    <td style="padding: 8px; border: 1px solid #ddd; text-align: center;">{icmp_icon}</td>
                    <td style="padding: 8px; border: 1px solid #ddd; text-align: center;" title="TCP {detail['port']}">{port_icon}</td>
                    <td style="padding: 8px; border: 1px solid #ddd; text-align: center;" title="TCP {detail['bus_port']}">{bus_icon}</td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{status_badge}</td>
                </tr>
            """
        
        html += "</table>"
        
        # Info box explaining port requirements
        html += """
            <div class="info-box">
                <strong>ℹ️ Port Requirements:</strong>
                <ul>
                    <li><strong>ICMP:</strong> Server must respond to ping</li>
                    <li><strong>Node Port:</strong> TCP port for Redis client connections (e.g., 6379)</li>
                    <li><strong>Bus Port:</strong> TCP port for cluster node-to-node communication (node port + 10000, e.g., 16379)</li>
                </ul>
                <p class="note"><em>Note: Ports showing ⚠️ are expected if nodes haven't been started yet.</em></p>
            </div>
        """
        
        if results['errors']:
            html += """
            <div class="error-box">
                <strong>Errors:</strong>
                <ul>
            """
            for error in results['errors']:
                html += f"<li>{error}</li>"
            html += "</ul></div>"
        
        if results['warnings'] and len(results['warnings']) <= 10:
            html += """
            <div class="warning-box">
                <strong>Warnings:</strong>
                <ul>
            """
            for warning in results['warnings']:
                html += f"<li>{warning}</li>"
            html += "</ul></div>"
        elif results['warnings']:
            # Too many warnings, show summary
            html += f"""
            <div class="warning-box">
                <strong>Warnings:</strong> {len(results['warnings'])} port warnings (nodes not started yet)
            </div>
            """
        
        html += "</div>"
        
        results['html'] = html
        return results
        
    except Exception as e:
        return {
            'valid': False,
            'errors': [sec.safe_error(e)],
            'html': f"""
            <div class="error-message">
                <h4>❌ Validation Error</h4>
                <p>An error occurred during validation: {sec.safe_error(e)}</p>
            </div>
            """
        }


def create_cluster_wv(replication_number, skip_start=False, redis_version=None):
    """
    Web interface version of pareClusterMaker.
    Creates Redis cluster with step-by-step progress reporting.

    Args:
        replication_number: Number of replicas per master (0, 1, 2, etc.)
        skip_start: If True, skip starting nodes (assume already running)
        redis_version: Redis version to use (if None, uses configured redisVersion)

    Returns:
        HTML formatted result of the cluster creation process
    """
    global logWrite

    # Use specified version or fall back to configured version
    selected_version = redis_version if redis_version else redisVersion

    try:
        replication_number = str(replication_number)
        
        # Check if cluster already exists
        if os.path.isfile('paredicma.done'):
            return f"""
            <div class="error-message">
                <h4 style="color: red;">❌ Cluster Already Exists</h4>
                <p>A Redis cluster has already been created.</p>
                <p>To recreate, remove the <code>paredicma.done</code> file first.</p>
            </div>
            """
        
        # Validate nodes first
        validation = validate_cluster_nodes_wv()
        if not validation['valid']:
            return f"""
            <div class="error-message">
                <h4 style="color: red;">❌ Pre-flight Validation Failed</h4>
                {validation['html']}
            </div>
            """
        
        # Validate replication number
        if not replication_number.isdigit():
            return f"""
            <div class="error-message">
                <h4 style="color: red;">❌ Invalid Replication Number</h4>
                <p>Replication number must be a digit (0, 1, 2, etc.)</p>
            </div>
            """
        
        # Check node count for replication
        active_nodes = [node for node in pareNodes if node[4]]
        required_nodes = 3 * (1 + int(replication_number))
        
        if len(active_nodes) < required_nodes:
            return f"""
            <div class="error-message">
                <h4 style="color: red;">❌ Insufficient Nodes</h4>
                <p>You need at least {required_nodes} nodes for {sec.esc(replication_number)} replica(s) per master.</p>
                <p>Available: {len(active_nodes)} active nodes.</p>
            </div>
            """

        # Pre-flight: the selected version has to run on every server BEFORE anything is changed.
        # Compiling and distributing is done before (Compile & Distribute); nothing is compiled here.
        binary_path = sec.path_inside(redisBinaryBase, f'redis-{selected_version}/src/redis-server')
        preflight_servers = sorted({node[0][0] for node in active_nodes})
        missing_servers = [server for server in preflight_servers
                           if not redis_binary_runs_wv(server, binary_path, selected_version)]
        if missing_servers:
            return f"""
            <div class="error-message">
                <h4 style="color: red;">❌ Redis {sec.esc(selected_version)} is not on every server</h4>
                <p>It is missing or does not run on: {sec.esc(', '.join(missing_servers))}.</p>
                <p>Use <strong>Compile &amp; Distribute</strong> (section 0) to put it on every server, then click Create Cluster again.</p>
            </div>
            """
        # Capture log messages
        log_messages = []
        original_logWrite = logWrite
        
        def capture_log(*args):
            if len(args) >= 2:
                log_messages.append(args[1])
            original_logWrite(*args)
        
        logWrite = capture_log
        
        steps_html = [f"""
            <div class="step success" style="padding: 10px; margin: 5px 0; border-left: 4px solid #28a745;">
                ✓ Redis {sec.esc(selected_version)} runs on all {len(preflight_servers)} server(s)
            </div>
            """]
        errors = []
        
        try:
            # Step 1: Create directories
            steps_html.append("""
            <div class="step" style="padding: 10px; margin: 5px 0; border-left: 4px solid #17a2b8;">
                <strong>Step 1:</strong> Creating directories...
            </div>
            """)
            
            makeDir(pareTmpDir)
            
            node_number = 0
            server_list = []
            
            for pareNode in pareNodes:
                node_ip = pareNode[0][0]
                port_number = pareNode[1][0]
                max_memory_size = pareNode[3][0]
                node_number += 1
                
                if pareNode[4]:
                    server_list.append(node_ip)
                    redisDirMaker(node_ip, str(node_number), selected_version)
                    redisConfMaker(node_ip, str(node_number), port_number, max_memory_size)
            
            unique_servers = list(set(server_list))
            
            steps_html.append(f"""
            <div class="step success" style="padding: 10px; margin: 5px 0; border-left: 4px solid #28a745;">
                ✓ Created directories and config files for {sec.esc(node_number)} nodes on {len(unique_servers)} server(s)
            </div>
            """)
            
            # Step 2: Start nodes (optional)
            if doStartNodes and not skip_start:
                steps_html.append("""
                <div class="step" style="padding: 10px; margin: 5px 0; border-left: 4px solid #17a2b8;">
                    <strong>Step 2:</strong> Starting Redis nodes...
                </div>
                """)
                
                node_number = 0
                started_nodes = 0
                already_running = 0
                active_addresses = []
                
                for pareNode in pareNodes:
                    node_ip = pareNode[0][0]
                    port_number = pareNode[1][0]
                    dedicate_cpu_cores = pareNode[2][0]
                    node_number += 1
                    
                    if pareNode[4]:
                        active_addresses.append((node_ip, port_number))
                        # Resume: leave nodes that already answer untouched
                        if redis_node_ping_wv(node_ip, port_number, selected_version):
                            already_running += 1
                            continue
                        startNode(node_ip, str(node_number), port_number, dedicate_cpu_cores, selected_version)
                        started_nodes += 1
                
                # Wait for nodes to start, then confirm every node answers before forming the cluster
                not_responding = []
                for _ in range(5):
                    sleep(2)
                    not_responding = [(ip, port) for ip, port in active_addresses if not redis_node_ping_wv(ip, port, selected_version)]
                    if not not_responding:
                        break
                
                if not_responding:
                    failed_list = ', '.join(f'{sec.esc(ip)}:{sec.esc(port)}' for ip, port in not_responding)
                    errors.append(f"Redis nodes not responding: {sec.esc(failed_list)}. Check the binary and logs on those servers, then click Create Cluster again.")
                    steps_html.append(f"""
                    <div class="step error" style="padding: 10px; margin: 5px 0; border-left: 4px solid #dc3545;">
                        ❌ {len(not_responding)} node(s) not responding: {sec.esc(failed_list)}
                    </div>
                    """)
                else:
                    steps_html.append(f"""
                    <div class="step success" style="padding: 10px; margin: 5px 0; border-left: 4px solid #28a745;">
                        ✓ Redis nodes ready: {sec.esc(started_nodes)} started, {sec.esc(already_running)} already running
                    </div>
                    """)
            else:
                steps_html.append("""
                <div class="step skipped" style="padding: 10px; margin: 5px 0; border-left: 4px solid #6c757d;">
                    ⏭ Step 2: Starting nodes skipped (assuming already running)
                </div>
                """)
            
            # Step 3: Create cluster
            if redisCluster == 'on' and errors:
                steps_html.append("""
                <div class="step skipped" style="padding: 10px; margin: 5px 0; border-left: 4px solid #6c757d;">
                    ⏭ Step 3: Cluster creation skipped because of the errors above. Fix them and click Create Cluster again; completed steps are skipped on retry.
                </div>
                """)
            elif redisCluster == 'on':
                active_addresses = [(pareNode[0][0], pareNode[1][0]) for pareNode in pareNodes if pareNode[4]]
                first_ip, first_port = active_addresses[0]

                # Resume: a cluster that already formed is not recreated
                if redis_cluster_state_wv(first_ip, first_port, selected_version) == 'ok':
                    os.system('touch paredicma.done')
                    steps_html.append("""
                    <div class="step success" style="padding: 10px; margin: 5px 0; border-left: 4px solid #28a745;">
                        ✓ Step 3: Redis cluster is already formed (cluster_state:ok), skipping creation
                    </div>
                    """)
                else:
                    # redis-cli --cluster create refuses nodes that hold data or know other nodes
                    not_empty = []
                    for ip, port in active_addresses:
                        is_empty, reason = redis_node_empty_wv(ip, port, selected_version)
                        if not is_empty:
                            not_empty.append(f"{sec.esc(ip)}:{sec.esc(port)} {sec.esc(reason)}")

                    if not_empty:
                        errors.append("Nodes not empty, cluster cannot be created: " + '; '.join(not_empty) + '. Clear those data directories, then click Create Cluster again.')
                        steps_html.append(f"""
                        <div class="step error" style="padding: 10px; margin: 5px 0; border-left: 4px solid #dc3545;">
                            ❌ Step 3: {len(not_empty)} node(s) not empty: {'; '.join(not_empty)}
                        </div>
                        """)
                    else:
                        steps_html.append("""
                        <div class="step" style="padding: 10px; margin: 5px 0; border-left: 4px solid #17a2b8;">
                            <strong>Step 3:</strong> Creating Redis Cluster...
                        </div>
                        """)
                    
                        nodes_string = ''
                        for ip, port in active_addresses:
                            nodes_string += ' ' + ip + ':' + port
                    
                        # Execute cluster creation
                        cluster_result = make_redis_cluster_wv(nodes_string, replication_number, selected_version)
                        cluster_output_html = redis_cli_output_html_wv(cluster_result.get('output'))
                    
                        if cluster_result['success']:
                            # Create marker file
                            os.system('touch paredicma.done')
                        
                            steps_html.append(f"""
                            <div class="step success" style="padding: 10px; margin: 5px 0; border-left: 4px solid #28a745;">
                                ✓ Redis Cluster created successfully with {sec.esc(replication_number)} replica(s) per master
                            </div>
                            """)
                            steps_html.append(cluster_output_html)
                        else:
                            errors.append(f"Cluster creation failed: {sec.esc(cluster_result.get('message', 'Unknown error'))}")
                            steps_html.append(cluster_output_html)
            
            # Restore original logWrite
            logWrite = original_logWrite
            
            # Build final result
            if errors:
                result_html = f"""
                <div class="cluster-creation-result error-message">
                    <h4 style="color: red;">❌ Cluster Creation Failed</h4>
                    {''.join(steps_html)}
                    <div class="error-box">
                        <strong>Errors:</strong>
                        <ul>
                            {''.join(f'<li>{sec.esc(e)}</li>' for e in errors)}
                        </ul>
                    </div>
                </div>
                """
            else:
                result_html = f"""
                <div class="cluster-creation-result success-message">
                    <h4 style="color: #28a745;">✅ Redis Cluster Created Successfully!</h4>
                    {''.join(steps_html)}
                    <div class="success-box">
                        <strong>Summary:</strong>
                        <ul>
                            <li>Active Nodes: {len(active_nodes)}</li>
                            <li>Unique Servers: {len(unique_servers)}</li>
                            <li>Replication Factor: {sec.esc(replication_number)}</li>
                            <li>Redis Version: {sec.esc(selected_version)}</li>
                            <li>Marker File: paredicma.done created</li>
                        </ul>
                    </div>
                </div>
                """
            
            # Add log messages if any
            # the redis-cli transcript is shown in its own block under the step, so it is not repeated here
            log_messages = [m for m in log_messages if not str(m).startswith(CLUSTER_OUTPUT_LOG_PREFIX)]
            if log_messages:
                result_html += f"""
                <div class="log-messages" style="margin-top: 15px;">
                    <details>
                        <summary style="cursor: pointer; font-weight: bold;">📋 Log Messages ({len(log_messages)})</summary>
                        <pre class="log-pre">{'<br>'.join(sec.esc(m) for m in log_messages)}</pre>
                    </details>
                </div>
                """
            
            return result_html
            
        except Exception as e:
            logWrite = original_logWrite
            raise e
            
    except Exception as e:
        return f"""
        <div class="error-message">
            <h4 style="color: red;">❌ Cluster Creation Failed</h4>
            <p>An unexpected error occurred: {sec.safe_error(e)}</p>
        </div>
        """


def resolve_with_modules_wv(version, with_modules):
    """
    Normalize the web 'with_modules' flag for a Redis version.
    Redis < 8 bundles no modules -> None (plain make, as before).
    Redis 8+ -> explicit True/False; anything not asked for means core only.
    """
    if not redis_version_supports_modules(version):
        return None
    return bool(with_modules)


def check_redis_modules_wv(redis_version=None, with_modules=True, include_remote=True):
    """
    Check what each server needs for a Compile & Distribute run, following the distribution plan:
      this server           compiles: core build tools (+ module toolchain when with_modules)
      same OS and CPU       gets a copy: rsync and a writable directory
      different OS or CPU   compiles on its own: the same build tools as this server
      unreachable           cannot be checked: reported, does not block (it is skipped at distribution)
    Nothing is installed.

    Returns a JSON-friendly dict:
        {'ok': bool, 'modules': bool, 'local_platform': str,
         'servers': [{'server', 'ok', 'message', 'missing': [...], 'warnings': [...],
                      'action': 'build'|'copy'|'compile'|'unreachable', 'platform', 'note'}]}
    """
    # Redis < 8 bundles no modules: only the core build tools matter
    if redis_version and not redis_version_supports_modules(redis_version):
        with_modules = False
    with_modules = bool(with_modules)

    def entry(server, result, action, platform, note):
        return {
            'server': server,
            'ok': result['ok'],
            'message': result['message'],
            'missing': [name for name, _ in result['missing_required']],
            'warnings': [name for name, _ in result['missing_optional']],
            'action': action,
            'platform': platform,
            'note': note,
        }

    local_platform = serverPlatform(None)
    servers = [entry('this server (paredicma host)', check_redis_build_requirements(None, with_modules),
                     'build', local_platform, f'compiles here ({local_platform})')]
    if include_remote:
        _, plan = redisDistributionPlan([node[0][0] for node in pareNodes if node[4]])
        for item in plan:
            ip = item['server']
            if item['action'] == 'unreachable':
                servers.append({'server': ip, 'ok': True, 'missing': [], 'warnings': [], 'action': 'unreachable',
                                'platform': None, 'note': 'cannot be reached over SSH, it will be skipped',
                                'message': f'Cannot reach {ip} over SSH: it will be skipped.'})
            elif item['action'] == 'copy':
                servers.append(entry(ip, check_redis_build_requirements(ip, False, 'copy'), 'copy',
                                     item['platform'], 'gets a copy of this build (same OS and CPU)'))
            else:
                servers.append(entry(ip, check_redis_build_requirements(ip, with_modules), 'compile',
                                     item['platform'], f"compiles on its own ({item['platform']})"))
    return {'ok': all(s['ok'] for s in servers), 'modules': with_modules, 'local_platform': local_platform,
            'servers': servers}


def platform_copy_problem_wv(server_ip, local_platform, remote_platform):
    """
    Message when a binary compiled on this server cannot run on server_ip (other OS or CPU), else None.
    An unreadable platform is not reported here: the copy itself fails with its own message.
    """
    if remote_platform is None or remote_platform == local_platform:
        return None
    return (f"{server_ip} is {remote_platform} but this server is {local_platform}: a copied binary cannot run there. "
            f"It has to compile Redis itself.")


def list_compiled_redis_versions_wv():
    """
    Compiled Redis versions found in redisBinaryBase on this server, newest first.
    A version counts when redis-X.Y.Z/src/redis-server exists and is executable.
    Returns [{'version': 'X.Y.Z', 'modules': bool}], where modules tells whether module
    libraries (modules/*/*.so) were built with it.
    """
    import glob
    versions = []
    if not os.path.isdir(redisBinaryBase):
        return versions
    for name in os.listdir(redisBinaryBase):
        match = re.fullmatch(r'redis-(\d+\.\d+\.\d+)', name)
        if not match:
            continue
        root = os.path.join(redisBinaryBase, name)
        server = os.path.join(root, 'src', 'redis-server')
        if not (os.path.isfile(server) and os.access(server, os.X_OK)):
            continue
        versions.append({
            'version': match.group(1),
            'modules': bool(glob.glob(os.path.join(root, 'modules', '*', '*.so'))),
        })
    versions.sort(key=lambda v: tuple(int(x) for x in v['version'].split('.')), reverse=True)
    return versions


def modules_check_error_html_wv(check):
    """HTML error block listing the failed servers of a check_redis_modules_wv() result."""
    import html as _html
    blocks = ''.join(
        f"<p><strong>{_html.escape(s['server'])}</strong></p>"
        f"<pre style='white-space: pre-wrap;'>{_html.escape(s['message'])}</pre>"
        for s in check['servers'] if not s['ok'])
    return f"""
    <div class="error-message">
        <h4 style="color: red;">❌ Missing build dependencies</h4>
        <p>Install the items below, then try again. Nothing was changed.</p>
        {blocks}
    </div>
    """


def compile_redis_wv(tar_file, version, with_modules=None):
    """
    Compile Redis for web interface (non-interactive version).

    Args:
        tar_file: Redis tar.gz filename
        version: Redis version string
        with_modules: None = plain make (legacy), False = core only,
                      True = core + modules (dependencies are checked first)

    Returns:
        dict with success status and message
    """
    try:
        prereq = check_redis_compile_requirements_local()
        if not prereq['ok']:
            return {
                'success': False,
                'message': prereq['message']
            }

        if prereq['missing_optional']:
            logWrite(
                pareLogFile,
                f":: Optional compile tools missing: {', '.join(prereq['missing_optional'])}"
            )

        if with_modules:
            mod_prereq = check_redis_module_requirements()
            if not mod_prereq['ok']:
                return {
                    'success': False,
                    'message': mod_prereq['message']
                }

        # Find the tarball (tarball directory first, then the working directory)
        tar_path = findRedisTarball(tar_file)
        if not tar_path:
            return {
                'success': False,
                'message': f'Redis tar file not found: {tar_file} (looked in {redisTarballDir()} and the working directory)'
            }

        # Extract and compile in a temporary build area; the result is copied to redisBinaryBase/redis-<version>/
        result = buildAndPublishRedis(tar_path, version, with_modules)
        if not result['ok']:
            tail = result['output'][-500:] if result['step'] in ('compile', 'copy') else ''
            return {
                'success': False,
                'message': result['message'] + (f': {tail}' if tail else '')
            }

        logWrite(pareLogFile, f":: {result['message']}")

        return {
            'success': True,
            'message': f'Redis {version} compiled successfully'
        }

    except Exception as e:
        return {
            'success': False,
            'message': sec.safe_error(e)
        }


def compile_redis_remote_wv(server_ip, tar_file, version, with_modules=None):
    """
    Compile Redis on a remote server for web interface.
    This is necessary when remote servers have different CPU architectures.

    Args:
        server_ip: IP address of the remote server
        tar_file: Redis tar.gz filename
        version: Redis version string
        with_modules: None = plain make (legacy), False = core only,
                      True = core + modules (dependencies are checked first)

    Returns:
        dict with success status and message
    """
    try:
        if is_local_server(server_ip):
            return {
                'success': True,
                'message': 'Local server - skipping remote compile'
            }
        
        logWrite(pareLogFile, f':: {server_ip} :: Starting remote Redis compilation...')

        prereq = check_redis_compile_requirements_remote(server_ip)
        if not prereq['ok']:
            return {
                'success': False,
                'message': prereq['message']
            }

        if prereq['missing_optional']:
            logWrite(
                pareLogFile,
                f":: {server_ip} :: Optional compile tools missing: {', '.join(prereq['missing_optional'])}"
            )

        if with_modules:
            mod_prereq = check_redis_module_requirements(server_ip)
            if not mod_prereq['ok']:
                return {
                    'success': False,
                    'message': mod_prereq['message']
                }

        # Check if tar file exists locally (tarball directory first, then the working directory)
        tar_path = findRedisTarball(tar_file)
        if not tar_path:
            return {
                'success': False,
                'message': f'Redis tar file not found: {tar_file} (looked in {redisTarballDir()} and the working directory)'
            }
        
        # Create binary base directory on remote server
        if not makeRemoteDir(redisBinaryBase, server_ip):
            return {
                'success': False,
                'message': f'Failed to create binary directory on {server_ip}'
            }
        
        # Copy tar file to remote server
        logWrite(pareLogFile, f':: {server_ip} :: Copying Redis tar file...')
        
        scp_status, scp_output = runArgs(['scp', tar_path, f'{pareOSUser}@{server_ip}:{redisBinaryBase}'])
        
        if scp_status != 0:
            return {
                'success': False,
                'message': f'Failed to copy tar file: {scp_output}'
            }
        
        # Extract and compile on remote server
        logWrite(pareLogFile, f':: {server_ip} :: Extracting and compiling Redis...')
        
        remote_compile_cmd = sshArgs(
            server_ip,
            'cd ' + shq(redisBinaryBase) + ' && '
            + 'rm -rf ' + shq('redis-' + version) + ' && '
            + 'tar -xvf ' + shq(os.path.basename(tar_path)) + ' && '
            + 'cd ' + shq('redis-' + version) + ' && '
            + redisMakeCommand(with_modules))

        compile_status, compile_output = runArgs(remote_compile_cmd)

        # Check for successful compilation
        if redisBuildSucceeded(compile_output, with_modules):
            # Verify the binary exists
            verify_cmd = sshArgs(
                server_ip,
                'test -x ' + shq(f'{redisBinaryBase}redis-{version}/src/redis-server') + ' && echo EXISTS')
            verify_status, verify_output = runArgs(verify_cmd)
            
            if 'EXISTS' in verify_output:
                logWrite(pareLogFile, f':: {server_ip} :: Redis compiled and binary verified.')
                return {
                    'success': True,
                    'message': f'Redis {version} compiled successfully on {server_ip}'
                }
            else:
                return {
                    'success': False,
                    'message': f'Compilation seemed successful but binary not found on {server_ip}'
                }
        else:
            return {
                'success': False,
                'message': f'Compilation failed: {compile_output[-300:]}'
            }
        
    except Exception as e:
        return {
            'success': False,
            'message': sec.safe_error(e)
        }


CLUSTER_OUTPUT_LOG_PREFIX = ':: redis-cli --cluster create output:'


def redis_cli_output_html_wv(output):
    """The redis-cli transcript (colour codes removed, password hidden, escaped) in a collapsible block."""
    text = re.sub(r'\x1b\[[0-9;]*m', '', str(output or '')).strip()
    if not text:
        return ''
    return f"""
    <details class="step" style="padding: 10px; margin: 5px 0; border-left: 4px solid #6c757d;" open>
        <summary><strong>redis-cli output</strong> (the CLUSTER MEET step is in here)</summary>
        <pre style="font-size: 12px; max-height: 360px; overflow: auto;">{sec.esc(sec.redact(text))}</pre>
    </details>
    """


def make_redis_cluster_wv(nodes_string, replication_number, redis_version=None):
    """
    Create Redis cluster for web interface.
    
    Args:
        nodes_string: Space-separated list of node addresses (ip:port)
        replication_number: Number of replicas per master
        redis_version: Redis version to use (if None, uses configured version)
        
    Returns:
        dict with success status and message
    """
    try:
        # Determine binary directory based on version
        if redis_version:
            binary_dir = f"{redisBinaryBase}redis-{redis_version}/"
        else:
            binary_dir = redisBinaryDir
        
        # Build cluster create command (every node address is quoted)
        node_list = str(nodes_string).split()
        if replication_number == '0':
            cluster_args = [binary_dir + 'src/redis-cli', '--cluster', 'create'] + node_list + ['--cluster-yes']
        else:
            cluster_args = [binary_dir + 'src/redis-cli', '--cluster', 'create'] + node_list + ['--cluster-replicas', str(replication_number), '--cluster-yes']
        if redisPwdAuthentication == 'on':
            cluster_args += ['-a', str(redisPwd)]

        logWrite(pareLogFile, f':: Cluster create string: {cmdText(cluster_args)}')

        # Execute cluster creation
        status, output = runArgs(cluster_args)
        # The transcript (CLUSTER MEET, slot allocation, replicas) belongs in the log as well
        logWrite(pareLogFile, CLUSTER_OUTPUT_LOG_PREFIX + '\n' + sec.redact(re.sub(r'\x1b\[[0-9;]*m', '', output)))

        # Check for success indicators
        if status == 0 and ('[OK]' in output or 'All 16384 slots covered' in output):
            return {
                'success': True,
                'message': 'Cluster created successfully',
                'output': output
            }
        else:
            return {
                'success': False,
                'message': f'Cluster creation returned status {status}',
                'output': output
            }
            
    except Exception as e:
        return {
            'success': False,
            'message': sec.safe_error(e)
        }


def ai_cluster_health_wv(thinking: bool = False) -> str:
    """
    Gather cluster topology and call AI to analyze health.
    Checks: each master has a replica, replica is on a different server.
    Returns styled HTML with topology table and AI analysis.
    """
    try:
        from pareAI import analyze_cluster_health
        result = analyze_cluster_health(thinking=thinking)

        if result.get("error"):
            return '<div class="error-box"><strong>Error gathering cluster data:</strong> ' + result["error"] + '</div>'

        topology = result.get("topology", {})
        analysis = result.get("analysis", "No analysis returned.")
        model_used = result.get("model", "unknown")
        masters = topology.get("masters", {})
        down = topology.get("down_nodes", [])

        # Build topology table rows
        rows = ""
        for mid, m in masters.items():
            if not m["replicas"]:
                rep_html = '<span style="color:red;font-weight:bold">&#9888; None &ndash; Critical!</span>'
            else:
                parts = []
                for r in m["replicas"]:
                    same = r["server_ip"] == m["server_ip"]
                    cls = "ai-rep-same" if same else "ai-rep-diff"
                    note = " (same server!)" if same else " (diff server OK)"
                    parts.append(
                        '<span class="' + cls + '"><b>' + r["address"] + '</b>' + note + '</span>'
                    )
                rep_html = "<br>".join(parts)
            rows += (
                "<tr>"
                + '<td class="ai-td-bold">' + m["address"] + "</td>"
                + '<td class="ai-td">' + m["server_ip"] + "</td>"
                + '<td class="ai-td">' + rep_html + "</td>"
                + "</tr>"
            )

        # Down nodes warning
        down_html = ""
        if down:
            items = "".join(
                '<li style="color:red">' + d["address"] + " (" + d["role"] + ")</li>"
                for d in down
            )
            down_html = '<div class="error-box"><strong>Down Nodes:</strong><ul>' + items + '</ul></div>'

        # Status level based on AI assessment
        au = analysis.upper()
        if "CRITICAL" in au:
            level = "critical"
        elif "WARNING" in au:
            level = "warning"
        else:
            level = "ok"

        html = '<div style="margin-top:10px">'
        html += "<h4>Cluster Topology (Master / Replica Map)</h4>"
        html += '<table style="width:100%;border-collapse:collapse;margin-bottom:12px">'
        html += (
            '<thead class="ai-topo-thead"><tr>'
            + '<th class="ai-th">Master Node</th>'
            + '<th class="ai-th">Server IP</th>'
            + '<th class="ai-th">Replicas &amp; Server Location</th>'
            + "</tr></thead>"
        )
        html += "<tbody>" + rows + "</tbody></table>"
        html += down_html
        html += "<h4>AI Health Assessment</h4>"
        html += (
            '<div class="ai-result-box ai-result-' + level + '">'
            + sec.esc(analysis) + '</div>'
        )
        html += '<p class="ai-model-note">Model: ' + sec.esc(model_used) + '</p>'
        html += "</div>"
        return html

    except ImportError:
        return '<div class="error-box">pareAI module not found. Ensure pareAI.py is in the project directory.</div>'
    except Exception as e:
        return '<div class="error-box">AI cluster analysis failed: ' + sec.safe_error(e) + '</div>'


def ai_log_analysis_wv(redisNode: str, line_count: int = 200, thinking: bool = False) -> str:
    """
    Read the logs of the selected nodes, merge them by time, and use AI to analyze them together.
    redisNode is one node or several separated by commas.
    Returns styled HTML with the AI analysis result.
    """
    try:
        from pareAI import analyze_logs
        nodes = [node for node in redisNode.split(',') if node]
        result = analyze_logs(nodes, line_count, thinking=thinking)

        if result.get("error"):
            return '<div class="error-box"><strong>Error reading logs:</strong> ' + sec.esc(result["error"]) + '</div>'

        analysis = result.get("analysis", "No analysis returned.")
        model_used = result.get("model", "unknown")
        analyzed_nodes = result.get("nodes", nodes)

        au = analysis.upper()
        if "CRITICAL" in au:
            level = "critical"
        elif "WARNING" in au:
            level = "warning"
        else:
            level = "ok"

        html = '<div style="margin-top:10px">'
        html += "<h4>AI Log Analysis</h4>"
        html += (
            '<p class="ai-node-note">Analyzed ' + str(result.get("log_lines", 0)) + ' merged log lines '
            + 'from ' + str(len(analyzed_nodes)) + ' node(s): ' + ', '.join(sec.esc(n) for n in analyzed_nodes) + '</p>'
        )
        if result.get("lines_clamped"):
            html += (
                '<p class="ai-node-note">Lines per node were limited to '
                + str(result.get("lines_per_node")) + ' (allowed range: 10 to 100).</p>'
            )
        if result.get("omitted_lines"):
            html += (
                '<p class="ai-node-note">Size limit: ' + str(result["omitted_lines"])
                + ' earlier lines were left out.</p>'
            )
        for node_error in result.get("node_errors", []):
            html += '<p class="ai-node-note" style="color:#b35900;">' + sec.esc(node_error) + '</p>'
        html += (
            '<div class="ai-result-box ai-result-' + level + '">'
            + sec.esc(analysis) + '</div>'
        )
        html += '<p class="ai-model-note">Model: ' + sec.esc(model_used) + '</p>'
        html += "</div>"
        return html

    except ImportError:
        return '<div class="error-box">pareAI module not found. Ensure pareAI.py is in the project directory.</div>'
    except Exception as e:
        return '<div class="error-box">AI log analysis failed: ' + sec.safe_error(e) + '</div>'
