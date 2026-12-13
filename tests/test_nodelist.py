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


if __name__ == '__main__':
    unittest.main()
