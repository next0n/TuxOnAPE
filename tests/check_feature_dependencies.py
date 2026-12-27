#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Check feature dependencies without confusing them with implementation."""

import contextlib
import io
import json
import re
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'docs'))
import generate_traceability as trace


class FeatureDependenciesTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(trace.MANIFEST.read_text())

    def load(self, data):
        with tempfile.TemporaryDirectory(prefix='ape-feature-deps-') as directory:
            manifest = Path(directory) / 'traceability.json'
            manifest.write_text(json.dumps(data))
            with mock.patch.object(trace, 'MANIFEST', manifest):
                return trace.load_graph()

    def rejected(self, requires):
        self.data['fragments']['system.console-transport']['requires'] = requires
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.load(self.data)

    def test_mixed_requirements_keep_interface_consumption_separate(self):
        fragment = {'requires': ['interface.external.linux.generic-irq',
                                {'feature': 'system.doorbell-delivery'}]}
        self.assertEqual(trace.required_interface_ids(fragment),
                         ['interface.external.linux.generic-irq'])
        self.assertEqual(trace.required_feature_ids(fragment), ['system.doorbell-delivery'])

    def test_forward_reverse_and_decomposition_are_distinct(self):
        graph = self.load(self.data)
        fragments = graph[5]
        incoming = trace.reverse_edges(fragments)
        self.assertIn('system.console-transport',
                      incoming['system.doorbell-delivery']['requires'])
        self.assertNotIn('system.console-transport',
                         incoming['system.doorbell-delivery']['decomposed_to'])
        rendered = trace.render_document(ROOT / 'docs/architecture/system.md', *graph)
        console = rendered.split('### Console transport\n', 1)[1].split('\n### ', 1)[0]
        doorbell = rendered.split('### Doorbell delivery\n', 1)[1].split('\n### ', 1)[0]
        self.assertIn('**Requires**', console)
        self.assertIn('[Architecture — Doorbell Delivery](#doorbell-delivery)', console)
        self.assertIn('**Required by**', doorbell)
        self.assertIn('[Architecture — Console Transport](#console-transport)', doorbell)
        self.assertNotIn('**Project dependencies**', console)

    def test_cross_component_hardware_contract_links_to_consumer_and_source(self):
        graph = self.load(self.data)
        host = trace.render_document(ROOT / 'docs/architecture/ape-service.md', *graph)
        guest = trace.render_document(ROOT / 'docs/architecture/a9-linux.md', *graph)
        boot = host.split('#### Boot and image handoff\n', 1)[1].split('\n#### ', 1)[0]
        bindings = guest.split('### Guest Device Tree bindings\n', 1)[1].split('\n### ', 1)[0]
        self.assertIn('**Constrained by**', boot)
        self.assertIn('a9-linux.md#guest-device-tree-bindings', boot)
        self.assertIn('**Constrains features**', bindings)
        self.assertIn('ape-service.md#boot-and-image-handoff', bindings)
        self.assertIn('**Downstream — implemented by**', bindings)
        self.assertIn('../../guest/dtb/tegra210-ape.dts', bindings)

    def test_unknown_and_nonarchitectural_targets_are_rejected(self):
        for target in ('system.missing', 'verification.network-stress', None):
            with self.subTest(target=target):
                self.rejected([{'feature': target}])

    def test_ambiguous_and_duplicate_dependencies_are_rejected(self):
        self.rejected([{'feature': 'system.doorbell-delivery',
                        'interface': 'interface.external.linux.generic-irq'}])
        self.rejected([{'feature': 'system.doorbell-delivery'}] * 2)

    def test_self_and_indirect_cycles_are_rejected(self):
        self.rejected([{'feature': 'system.console-transport'}])
        self.data['fragments']['system.doorbell-delivery']['requires'] = [
            {'feature': 'system.console-transport'}]
        self.rejected([{'feature': 'system.doorbell-delivery'}])

    def test_feature_dependency_does_not_create_an_interface_realization(self):
        graph = self.load(self.data)
        for interface in graph[1].values():
            if interface['kind'] == 'system':
                self.assertNotIn('system.a9-memory-ownership', interface['realized_by'])
        self.assertEqual(graph[5]['system.a9-memory-ownership'],
                         self.data['fragments']['system.a9-memory-ownership'])

    def test_generated_relationships_follow_navigation_direction(self):
        elements, interfaces, _, contracts, _, fragments, targets = self.load(self.data)
        order = [
            'Upstream — allocated from', 'Upstream — decomposed from',
            'Realizes interfaces', 'Required by', 'Upstream — verifies', 'Upstream — exercises',
            'Downstream — allocated to', 'Downstream — decomposed into',
            'Requires', 'Project dependencies', 'External dependencies',
            'Constrained by', 'Downstream — implemented by', 'Verified by',
            'Exercised by', 'Result evidence',
        ]
        reverse = trace.reverse_edges(fragments)
        for identifier in fragments:
            rendered = trace.render_fragment(identifier, elements, interfaces,
                                             contracts, fragments, targets, reverse)
            labels = re.findall(r'^> \*\*(.+)\*\*$', rendered, re.M)
            ranks = [order.index(label) for label in labels]
            self.assertEqual(ranks, sorted(ranks), identifier)
        for document in {element['document'] for element in elements.values()}:
            table = trace.render_interface_index(document, elements, interfaces, fragments)
            for row in table.splitlines():
                labels = re.findall(r'<em>(Required by|Realized by|Defined by):</em>', row)
                ranks = [('Required by', 'Realized by', 'Defined by').index(label)
                         for label in labels]
                self.assertEqual(ranks, sorted(ranks), document)


    def test_diagram_references_resolve_to_recorded_relationships(self):
        fragments = self.data['fragments']
        note = 'Note over A: Start the guest<br/>Ref: Architecture — Boot and Image Handoff'
        for feature in ('system.nfs-root-handoff', 'system.development-nfs-share'):
            with self.subTest(feature=feature):
                refs = trace.diagram_references(feature, note, fragments)
                self.assertEqual(refs, [('Ref', 'Architecture — Boot and Image Handoff',
                                        '[Architecture — Boot and Image Handoff](#boot-and-image-handoff)')])
        graph = self.load(self.data)
        rendered = trace.render_document(ROOT / 'docs/architecture/system.md', *graph)
        boot = rendered.split('#### Boot and image handoff\n', 1)[1].split('\n#### ', 1)[0]
        self.assertNotIn('**Diagram references**', boot)
        self.assertNotIn('Ref: Architecture — NFS-root Boot', boot)
        self.assertNotIn('Ref: Architecture — Development NFS Share', boot)
        self.assertIn('Check export configuration and server liveness before reset release', boot)
        self.assertIn('Service->>Service: Load the selected initramfs into guest RAM', boot)
        self.assertNotIn('Decomposed into:', boot)

    def test_missing_or_inaccurate_diagram_relationships_are_rejected(self):
        for caption in (
            'Ref: Architecture — Missing Feature',
            'Ref: Architecture — Runtime Observability',
        ):
            with self.subTest(caption=caption), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                trace.diagram_references('system.boot-and-image-handoff',
                                         'Note over A: ' + caption, self.data['fragments'])

    def test_implementation_cannot_point_to_a_source_guide(self):
        targets = self.data['implementation_targets']
        targets['implementation.service.direct-ape-diagnostics.commands']['name'] = (
            '[Source Guide](../../host/tools/README.md#direct-diagnostic-commands)')
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
            self.load(self.data)
        self.assertIn('must point to Code Reference or source', errors.getvalue())

    def test_system_exercise_is_distinct_from_component_verification(self):
        component = 'service.runtime-event-dispatch'
        case = 'verification.runtime-fairness'
        graph = self.load(self.data)
        incoming = trace.reverse_edges(graph[5])
        self.assertIn(component, incoming[case]['exercised_by'])
        self.assertNotIn(component, incoming[case]['verified_by'])
        self.data['fragments'][component]['verified_by'].append(case)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.load(self.data)
        self.data['fragments'][component]['verified_by'].remove(case)
        self.data['fragments'][component]['exercised_by'] = [
            'verification.ape-service-component-tests']
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.load(self.data)

    def test_feature_group_membership_follows_interface_realization(self):
        interfaces = self.data['interfaces']
        interfaces['interface.system.operator-control']['realized_by'].remove(
            'system.boot-and-image-handoff')
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            trace.validate_dynamic_coverage(self.data['fragments'], interfaces)


if __name__ == '__main__':
    unittest.main()
