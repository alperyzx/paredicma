import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import pareFuncWeb as pw


def node_id(n):
    return ('%040x' % (n * 7919 + 12345))


def line(n, address, flags, master='-', state='connected', slots=''):
    return f'{node_id(n)} {address}@1{address.split(":")[1]} {flags} {master} 0 0 {n} {state} {slots}'.rstrip()


def big_cluster(masters=24, replicas=2):
    rows, n = [], 0
    per = 16384 // masters
    master_ids = []
    for i in range(masters):
        n += 1
        master_ids.append(node_id(n))
        rows.append(line(n, f'10.0.{i}.1:7000', 'myself,master' if i == 0 else 'master', slots=f'{i * per}-{(i + 1) * per - 1}'))
    for i in range(masters):
        for r in range(replicas):
            n += 1
            rows.append(line(n, f'10.1.{i}.{r + 1}:7001', 'slave', master=master_ids[i]))
    return rows


class NodeListHtml(unittest.TestCase):
    def test_counts_and_one_card_per_master(self):
        html = pw.node_list_html_wv('\n'.join(big_cluster(24, 2)))
        self.assertEqual(html.count('class="nl-card"'), 24)
        self.assertEqual(html.count('↳ '), 48)                                  # every replica is a chip
        self.assertIn('<b style="color:#2196F3">24</b>masters', html)
        self.assertIn('<b style="color:#4CAF50">48</b>replicas', html)
        self.assertIn('<b style="color:#f44336">0</b>down', html)

    def test_masters_are_ordered_by_slot_range(self):
        rows = big_cluster(6, 1)
        rows.reverse()                                                          # CLUSTER NODES order is arbitrary
        html = pw.node_list_html_wv('\n'.join(rows))
        addresses = re.findall(r'🔷 (10\.0\.\d+\.1:7000)', html)
        self.assertEqual(addresses, [f'10.0.{i}.1:7000' for i in range(6)])

    def test_ids_are_short_but_the_full_id_is_kept(self):
        html = pw.node_list_html_wv('\n'.join(big_cluster(3, 1)))
        full = node_id(1)
        self.assertIn(full[:8] + '…', html)                                    # shortened on screen
        self.assertIn(f'data-id="{full}"', html)                               # full id to copy
        self.assertIn(f'title="{full} (click to copy)"', html)                 # and in the tooltip
        self.assertNotIn('>' + full + '<', html)                                # never printed in full

    def test_down_unknown_and_no_replica_cases(self):
        rows = big_cluster(3, 1)
        rows.append(line(90, '10.9.9.9:7000', 'slave,fail', master=node_id(1), state='disconnected'))
        rows.append(line(91, '10.9.9.8:7000', 'noflags'))
        rows.append(line(92, '10.8.8.8:7000', 'master', slots='9000-9100'))   # a master without replicas
        html = pw.node_list_html_wv('\n'.join(rows))
        self.assertIn('class="nl-problem nl-down"', html)
        self.assertIn('Down (1)', html)
        self.assertIn('was replica of ' + node_id(1)[:8], html)
        self.assertIn('class="nl-problem nl-unknown"', html)
        self.assertIn('Unknown (1)', html)
        self.assertIn('no replicas', html)

    def test_text_from_the_cluster_is_escaped(self):
        rows = [line(1, '<img src=x onerror=alert(1)>:7000', 'master', slots='0-16383')]
        html = pw.node_list_html_wv('\n'.join(rows))
        self.assertNotIn('<img', html)
        self.assertIn('&lt;img', html)

    def test_empty_and_malformed_output(self):
        for text in ('', 'garbage', 'a b c'):
            html = pw.node_list_html_wv(text)
            self.assertIn('0</b>masters', html)

    def test_the_list_is_much_shorter_than_a_card_per_node(self):
        html = pw.node_list_html_wv('\n'.join(big_cluster(24, 2)))
        self.assertLess(len(html), 60000)                                       # 72 nodes, no per-node block of CSS or markup


class PingNodes(unittest.TestCase):
    NODES = [[[f'10.0.0.{i // 2 + 1}'], [str(7000 + i)], ['0'], ['1gb'], True] for i in range(8)]

    def test_pings_run_at_the_same_time(self):
        import time

        def slow(ip, port):
            time.sleep(1.0)
            return port != '7003'
        started = time.time()
        results = pw.ping_active_nodes_wv(self.NODES, ping=slow)
        self.assertLess(time.time() - started, 3.0)               # eight 1-second pings, not eight seconds
        self.assertEqual(len(results), 8)
        self.assertEqual([r[1] for r in results], [str(7000 + i) for i in range(8)])      # node list order kept
        self.assertEqual([r[1] for r in results if not r[2]], ['7003'])

    def test_inactive_nodes_are_not_pinged(self):
        nodes = self.NODES[:2] + [[['10.9.9.9'], ['7999'], ['0'], ['1gb'], False]]
        seen = []
        results = pw.ping_active_nodes_wv(nodes, ping=lambda ip, port: seen.append((ip, port)) or True)
        self.assertEqual(len(results), 2)
        self.assertNotIn(('10.9.9.9', '7999'), seen)
        self.assertEqual(pw.ping_active_nodes_wv([], ping=lambda ip, port: True), [])

    def test_html_groups_by_server_and_puts_problems_first(self):
        results = [('10.0.0.1', '7000', True), ('10.0.0.1', '7001', True), ('10.0.0.2', '7000', True),
                   ('10.0.0.3', '7000', True), ('10.0.0.3', '7001', False)]
        html = pw.ping_nodes_html_wv(results)
        self.assertIn('<b style="color:#4CAF50">4</b>OK', html)
        self.assertIn('<b style="color:#f44336">1</b>not OK', html)
        self.assertIn('<b>3</b>servers', html)
        self.assertEqual(html.count('class="pn-server'), 3)                     # one card per server
        self.assertEqual(html.count('class="nl-chip pn-ok"'), 4)
        self.assertEqual(html.count('class="nl-chip pn-fail"'), 1)
        self.assertIn('✕', html)                                               # a cross, not only a red colour
        order = re.findall(r'class="pn-ip">([\d.]+)<', html)
        self.assertEqual(order, ['10.0.0.3', '10.0.0.1', '10.0.0.2'])           # the server with a problem is first

    def test_html_escapes_and_handles_an_empty_list(self):
        html = pw.ping_nodes_html_wv([('<script>alert(1)</script>', '<i onclick=x>1</i>', True)])
        self.assertNotIn('<script>', html)
        self.assertNotIn('<i onclick', html)
        self.assertIn('&lt;i onclick=x&gt;', html)
        self.assertIn('No active nodes', pw.ping_nodes_html_wv([]))


class ClusterStates(unittest.TestCase):
    NODES = [[[f'10.0.0.{i // 2 + 1}'], [str(7000 + i)], ['0'], ['1gb'], True] for i in range(6)]

    def test_states_are_read_for_every_node(self):
        def ping(ip, port):
            return port != '7005'

        def query(ip, port, args, **kw):
            return (0, 'cluster_state:fail') if port == '7002' else (0, 'cluster_state:ok')
        results = pw.cluster_states_wv(self.NODES, ping=ping, query=query)
        states = {r[1]: r[2] for r in results}
        self.assertEqual(states['7000'], 'ok')
        self.assertEqual(states['7002'], 'fail')
        self.assertEqual(states['7005'], 'unreachable')

    def test_html_counts_and_marks(self):
        html = pw.cluster_state_html_wv([('10.0.0.1', '7000', 'ok'), ('10.0.0.1', '7001', 'fail'), ('10.0.0.2', '7000', 'unreachable')])
        self.assertIn('<b style="color:#4CAF50">1</b>ok', html)
        self.assertIn('<b style="color:#f44336">1</b>not ok', html)
        self.assertIn('<b style="color:#9e9e9e">1</b>unreachable', html)
        self.assertIn('✕', html)
        self.assertIn('?', html)
        self.assertEqual(html.count('class="pn-server'), 2)


class MemoryUsage(unittest.TestCase):
    NODES = [[['10.0.0.1'], [str(7000 + i)], ['0'], ['1gb'], True] for i in range(4)]

    def rows(self, limit_for=lambda port: 100 * 1024 * 1024, down='7003', replica='7001'):
        def ping(ip, port):
            return port != down

        def query(ip, port, args, **kw):
            if args == ['info', 'memory']:
                return 0, f'used_memory:{int(port) % 100 * 1024 * 1024}\nmaxmemory:{limit_for(port)}\nmaxmemory_human:x'
            return 0, 'role:slave' if port == replica else 'role:master'
        return pw.memory_rows_wv(self.NODES, ping=ping, query=query)

    def test_rows_and_order(self):
        html = pw.memory_usage_html_wv(self.rows())
        order = re.findall(r'<td class="mono">(10\.0\.0\.1:\d+)</td>', html)
        self.assertEqual(order, ['10.0.0.1:7000', '10.0.0.1:7002', '10.0.0.1:7001', '10.0.0.1:7003'])   # masters, replica, down
        self.assertIn('not responding', html)
        self.assertIn('replica', html)
        self.assertIn('<b style="color:#f44336">1</b>down', html)

    def test_a_node_without_a_memory_limit_does_not_break_the_page(self):
        html = pw.memory_usage_html_wv(self.rows(limit_for=lambda port: 0))          # maxmemory 0 = no limit
        self.assertIn('no limit', html)
        self.assertIn('no limit set', html)

    def test_totals_use_the_masters_only(self):
        html = pw.memory_usage_html_wv(self.rows())
        # masters 7000 (0 MB), 7002 (2 MB) of 100 MB each: 2 MB / 200 MB = 1%
        self.assertIn('<b style="color:#4CAF50">1%</b>of master memory (2.0 MB / 200.0 MB)', html)

    def test_human_bytes(self):
        self.assertEqual(pw.human_bytes(512), '512 B')
        self.assertEqual(pw.human_bytes(1536), '1.5 KB')
        self.assertEqual(pw.human_bytes(50 * 1024 * 1024), '50.0 MB')
        self.assertEqual(pw.human_bytes(3 * 1024 ** 3), '3.0 GB')


class SlotInfo(unittest.TestCase):
    def outputs(self, masters=3):
        rows, check = [], ['\x1b[0m']
        per = 16384 // masters
        ids = [node_id(i + 1) for i in range(masters)]
        for i in range(masters):
            rows.append(line(i + 1, f'10.0.{i}.1:7000', 'master', slots=f'{i * per}-{(i + 1) * per - 1}'))
            rows.append(line(100 + i, f'10.1.{i}.1:7001', 'slave', master=ids[i]))
            check.append(f'10.0.{i}.1:7000 ({ids[i][:8]}...) -> {i * 5} keys | {per} slots | 1 slaves.')
        check += [f'[OK] {sum(i * 5 for i in range(masters))} keys in {masters} masters.', '>>> Performing Cluster Check (using node x)',
                  '\x1b[32;1m[OK] All nodes agree about slots configuration.\x1b[0m', '[OK] All 16384 slots covered.']
        return '\n'.join(rows), '\n'.join(check)

    def test_table_has_a_row_per_master_with_keys_slots_and_replicas(self):
        nodes, check = self.outputs(3)
        html = pw.slot_info_html_wv(nodes, check)
        self.assertEqual(html.count('<tr><td class="mono">10.0.'), 3)
        self.assertIn('<b style="color:#2196F3">3</b>masters', html)
        self.assertIn('<b style="color:#4CAF50">3</b>replicas', html)
        self.assertIn('<b>15</b>keys', html)                                     # 0 + 5 + 10
        self.assertIn('10.1.1.1:7001', html)                                     # the replica of the second master
        self.assertIn('All 16384 slots covered', html)
        self.assertIn('All nodes agree about slots configuration', html)
        self.assertNotIn('keys in 3 masters', html.split('<table')[0])           # the redundant line is not a chip
        self.assertNotIn('\x1b', html)                                          # colour codes are removed

    def test_errors_are_shown_and_the_raw_output_is_kept(self):
        nodes, check = self.outputs(3)
        check += '\n[ERR] Nodes don\'t agree about configuration!'
        html = pw.slot_info_html_wv(nodes, check)
        self.assertIn('class="nl-chip bad"', html)
        self.assertIn("Nodes don&#x27;t agree about configuration!", html)
        self.assertIn('<details class="nl-raw">', html)

    def test_text_is_escaped_and_garbage_is_survivable(self):
        nodes = line(1, '<img src=x onerror=1>:7000', 'master', slots='0-16383')
        html = pw.slot_info_html_wv(nodes, '<script>alert(1)</script>')
        self.assertNotIn('<img', html)
        self.assertNotIn('<script>', html)
        for nodes_text, check_text in (('', ''), ('x', 'y')):
            self.assertIn('0</b>masters', pw.slot_info_html_wv(nodes_text, check_text))


if __name__ == '__main__':
    unittest.main()
