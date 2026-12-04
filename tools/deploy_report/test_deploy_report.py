import contextlib
import gzip
import io
import json
import os
import tempfile
import time
import unittest

import deploy_report as dr

# One apply: a volume and two domains start at 0. The domain A ends at 44 s, the domain C at 100 s. The
# provisionings P and Q depend on A but only start at 100 s, when C frees a slot. P takes 5 minutes, Q 1 minute.
A = 'module.m.module.h.libvirt_domain.domain[0]'
B = 'module.m.module.h.libvirt_volume.main_disk[0]'
C = 'module.k.module.h.libvirt_domain.domain[0]'
P = 'module.m.module.h.terraform_data.provisioning[0]'
Q = 'module.n.module.h.terraform_data.provisioning[0]'


def stamp(seconds):
    return '[2026-12-02T10:%02d:%02dZ] ' % (seconds // 60, seconds % 60)


LINES = [
    (0, 'Plan: 5 to add, 0 to change, 0 to destroy.'),
    (0, A + ': Creating...'), (0, B + ': Creating...'), (0, C + ': Creating...'),
    (5, B + ': Creation complete after 5s [id=1]'),
    (44, A + ': Creation complete after 44s [id=2]'),
    (100, C + ': Creation complete after 1m40s [id=3]'),
    (100, P + ': Creating...'), (100, Q + ': Creating...'),
    (160, Q + ': Creation complete after 1m0s [id=4]'),
    (400, P + ': Creation complete after 5m0s [id=5]'),
    (400, 'Apply complete! Resources: 5 added, 0 changed, 0 destroyed.'),
]

# What `tofu graph` prints: P depends on A, Q on A through an output and a resource that was not applied
GRAPH = '''digraph {
  compound = "true"
  newrank = "true"
  subgraph "root" {
    "[root] module.m.module.h.libvirt_domain.domain (expand)" -> "[root] module.m.module.h.libvirt_volume.main_disk (expand)"
    "[root] module.m.module.h.terraform_data.provisioning (expand)" -> "[root] module.m.module.h.libvirt_domain.domain (expand)"
    "[root] module.n.module.h.terraform_data.provisioning (expand)" -> "[root] module.n.module.h.var.grains (expand)"
    "[root] module.n.module.h.var.grains (expand)" -> "[root] module.n.module.h.libvirt_combustion.combustion_disk (expand)"
    "[root] module.n.module.h.libvirt_combustion.combustion_disk (expand)" -> "[root] module.m.output.configuration (expand)"
    "[root] module.m.output.configuration (expand)" -> "[root] module.m.local.configuration (expand)"
    "[root] module.m.local.configuration (expand)" -> "[root] module.m.module.h.libvirt_domain.domain (expand)"
    "[root] module.m.module (close)" -> "[root] module.m.module.h.terraform_data.provisioning (expand)"
  }
}
'''


def write(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, 'w') as f:
        f.write(text)
    return path


def load(path):
    apply = dr.Apply()
    events = dr.read_log(path, apply)
    dr.build_operations(apply, events)
    return apply


class TestParsing(unittest.TestCase):
    def test_timestamps(self):
        base = dr.parse_timestamp('2026-12-02T10:00:00Z')
        self.assertEqual(dr.parse_timestamp('[2026-12-02T10:00:00.250Z] text'), base + 0.25)
        self.assertEqual(dr.parse_timestamp('2026-12-02T11:00:00+0100'), base)
        self.assertEqual(dr.parse_timestamp('2026-12-02T11:00:00+01:00'), base)
        self.assertEqual(dr.parse_timestamp('2026-12-02 10:00:01'), base + 1)
        self.assertIsNone(dr.parse_timestamp('no timestamp'))

    def test_updates_and_deletions_are_started_with_the_id_of_the_resource(self):
        # What terraform prints: "Creating..." has no id, "Modifying..." and "Destroying..." have one
        lines = [(0, A + ': Modifying... [id=abc]'), (3, A + ': Modifications complete after 3s [id=abc]'),
                 (3, B + ': Destroying... [id=def]'), (5, B + ': Destruction complete after 2s')]
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in lines) + '\n'))
        self.assertTrue(apply.has_times)
        self.assertEqual([(o.resource, o.start is not None, o.end - o.start) for o in apply.operations],
                         [(A, True, 3), (B, True, 2)])

    def test_a_key_with_spaces_is_part_of_the_address(self):
        volume = 'module.k.libvirt_volume.volumes["opensuse 15 sp5"]'
        lines = [(0, volume + ': Creating...'),
                 # the output of a provisioner is not the start of a resource, even when it looks like one
                 (1, P + ' (remote-exec): Creating...'), (1, P + ' (remote-exec): salt: Creating...'),
                 (5, volume + ': Creation complete after 5s [id=1]')]
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in lines) + '\n'))
        self.assertEqual([(o.resource, o.end - o.start) for o in apply.operations], [(volume, 5)])

    def test_durations(self):
        self.assertEqual(dr.parse_duration('5m37s'), 337)
        self.assertEqual(dr.parse_duration('1h2m3s'), 3723)
        self.assertEqual(dr.format_duration(337), '5m37s')
        self.assertEqual(dr.format_duration(44), '44s')

    def test_short_name(self):
        self.assertEqual(dr.short_name('module.cucumber_testsuite.module.server_containerized[0].module.'
                                       'server_containerized.module.host.terraform_data.provisioning[0]'),
                         'cucumber_testsuite.server_containerized[0].terraform_data.provisioning[0]')
        self.assertEqual(dr.short_name(P), 'm.h.terraform_data.provisioning[0]')

    def test_operations_from_a_log(self):
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in LINES) + '\n'))
        self.assertTrue(apply.has_times)
        self.assertEqual(len(apply.operations), 5)
        p = [o for o in apply.operations if o.resource == P][0]
        self.assertEqual(p.end - p.start, 300)
        self.assertEqual(p.seconds, 300)
        self.assertEqual(apply.done_time - apply.plan_time, 400)

    def test_colors_and_other_timestamp_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            text = '[2026-12-02T11:00:00+0100] \x1b[1m' + A + ': Creating...\x1b[0m\n' \
                   '[2026-12-02T11:00:44+0100] ' + A + ': Creation complete after 44s\n'
            apply = load(write(folder, 'apply.log', text))
        self.assertEqual([(o.resource, o.end - o.start) for o in apply.operations], [(A, 44)])

    def test_timings_file_of_terracumber(self):
        events = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': A, 'action': 'Creating'},
                  {'ts': '2026-12-02T10:00:44.500+00:00', 'event': 'complete', 'resource': A, 'action': 'Creation',
                   'seconds': 44.0}]
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, 'timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            apply = dr.Apply()
            dr.build_operations(apply, dr.events_from_timings(path))
        self.assertEqual(apply.operations[0].end - apply.operations[0].start, 44.5)
        self.assertEqual(apply.operations[0].seconds, 44.0)


class TestGraph(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as folder:
            self.graph = dr.read_graph(write(folder, 'graph.dot', GRAPH))

    def test_direct_dependencies_stop_at_resources(self):
        # variables, locals and outputs are crossed, resources are the dependencies
        self.assertEqual(self.graph['module.m.module.h.terraform_data.provisioning'],
                         {'module.m.module.h.libvirt_domain.domain'})
        self.assertEqual(self.graph['module.m.module.h.libvirt_domain.domain'],
                         {'module.m.module.h.libvirt_volume.main_disk'})

    def test_a_resource_that_was_not_applied_is_skipped_over(self):
        by_name = {'module.m.module.h.libvirt_domain.domain': ['domain operation']}
        name = 'module.n.module.h.terraform_data.provisioning'
        # Its direct dependency is the combustion disk, which has no operation: what it waits for counts
        self.assertEqual(self.graph[name], {'module.n.module.h.libvirt_combustion.combustion_disk'})
        self.assertEqual(dr.effective_dependencies(name, self.graph, by_name), {'module.m.module.h.libvirt_domain.domain'})


class TestReport(unittest.TestCase):
    def report(self, graph=True, lines=LINES, parallelism=3, names='short'):
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in lines) + '\n'))
            g = dr.read_graph(write(folder, 'graph.dot', GRAPH)) if graph else None
        return '\n'.join(dr.report(apply, g, parallelism, names=names))

    def test_summary_and_slowest(self):
        text = self.report()
        self.assertIn('Resources: 5 created', text)
        self.assertIn('First resource start to last resource end: 6m40s', text)
        self.assertIn('From the plan to "Apply complete": 6m40s', text)
        slowest = text.split('Slowest resources')[1].split('\n\n')[0].splitlines()
        self.assertIn('5m0s  created    m.h.terraform_data.provisioning[0]', slowest[1])
        self.assertIn('1m40s  created    k.h.libvirt_domain.domain[0]', slowest[2])
        self.assertNotIn('WARNING', text)

    def test_parallelism(self):
        # 3 operations in flight from 0 to 5 s, then 2 until 44, then 1 until 100, then 2 (P and Q) until 160
        text = self.report(parallelism=3)
        self.assertIn('at most 3 at the same time', text)
        self.assertIn('the limit of 3 was reached 1% of the time', text)
        # at least 2 in flight from 0 to 44 s and from 100 to 160 s: 104 of 400 s
        self.assertIn('the limit of 2 was reached 26% of the time', self.report(parallelism=2))

    def test_critical_path_with_the_graph_follows_the_dependencies(self):
        text = self.report(graph=True)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('from the graph', path)
        self.assertIn('m.h.libvirt_domain.domain[0]', path)
        self.assertNotIn('k.h.libvirt_domain', path)
        self.assertIn('(started 56s after the previous one ended)', path)

    def test_critical_path_without_the_graph_follows_what_ended_before(self):
        path = self.report(graph=False).split('Critical path')[1].split('\n\n')[0]
        self.assertIn('add --graph to tell', path)
        self.assertIn('k.h.libvirt_domain.domain[0]', path)  # it ended when P started: a dependency or a free slot

    def test_waiting_for_a_free_slot(self):
        text = self.report(graph=True)
        queue = text.split('Waited after all its dependencies were done')[1].split('\n\n')[0]
        self.assertIn('56s  created    n.h.terraform_data.provisioning[0]', queue)
        self.assertIn('56s  created    m.h.terraform_data.provisioning[0]', queue)
        self.assertIn('median 56s, longest 56s', queue)

    def test_waiting_for_a_slot_of_resources_that_depend_on_nothing(self):
        # Two independent volumes with a parallelism of 1: the second one waited for the first one to free the slot
        first = 'module.k.libvirt_volume.first[0]'
        second = 'module.k.libvirt_volume.second[0]'
        lines = [(0, first + ': Creating...'), (5, first + ': Creation complete after 5s [id=1]'),
                 (5, second + ': Creating...'), (10, second + ': Creation complete after 5s [id=2]')]
        queue = self.report(lines=lines, parallelism=1).split('Waited after all its dependencies were done')
        self.assertEqual(len(queue), 2, 'the wait of the second volume is not reported')
        queue = queue[1].split('\n\n')[0]
        self.assertIn('5s  created    k.libvirt_volume.second[0]', queue)
        self.assertNotIn('first', queue)  # it started with the apply: it waited for nothing

    def test_resources_that_start_with_the_apply_wait_for_nothing(self):
        lines = [(0, A + ': Creating...'), (0, B + ': Creating...'), (4, A + ': Creation complete after 4s [id=1]'),
                 (5, B + ': Creation complete after 5s [id=2]')]
        self.assertIn('none over 1 s', self.report(lines=lines))

    def test_full_names(self):
        self.assertIn(P, self.report(names='full'))

    def test_buffered_output_is_detected(self):
        # Everything is received in one block at the end, while terraform says the operations took minutes
        lines = [(0, A + ': Creating...'), (0, P + ': Creating...'),
                 (400, A + ': Creation complete after 44s [id=2]'), (400, P + ': Creation complete after 5m0s [id=5]')]
        text = self.report(lines=lines, graph=False)
        self.assertIn('WARNING: the times of 2 of 2 resources differ', text)
        self.assertIn('up to 5m56s', text)

    def test_no_timestamps(self):
        with tempfile.TemporaryDirectory() as folder:
            text = '\n'.join(x for _, x in LINES) + '\n'
            apply = load(write(folder, 'apply.log', text))
        report = '\n'.join(dr.report(apply))
        self.assertFalse(apply.has_times)
        self.assertIn('No timestamps in the input', report)
        self.assertIn('5m0s', report)
        self.assertNotIn('Critical path', report)

    def test_nothing_to_report(self):
        self.assertEqual(dr.report(dr.Apply()), ['No resource operation found.'])


class TestReplacement(unittest.TestCase):
    """create_before_destroy: the old object, deposed, is destroyed after the new one, at the same address"""
    DEPOSED = A + ' (deposed object 12345678)'
    LINES = [(0, A + ': Creating...'),
             (30, A + ': Creation complete after 30s [id=new]'),
             (30, DEPOSED + ': Destroying... [id=old]'),
             (50, DEPOSED + ': Destruction complete after 20s'),
             (52, P + ': Creating...'),  # depends on A, and starts after the old object is gone
             (60, P + ' (remote-exec): Destroying...'),  # a provisioner, not a resource
             (112, P + ': Creation complete after 1m0s [id=p]')]

    def test_the_deposed_object_is_an_operation_of_its_own(self):
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in self.LINES) + '\n'))
        self.assertEqual([(o.resource, o.action, o.seconds) for o in apply.operations],
                         [(A, 'Creation', 30.0), (self.DEPOSED, 'Destruction', 20.0), (P, 'Creation', 60.0)])

    def test_graph_name_is_the_resource_of_the_address(self):
        self.assertEqual(dr.graph_name(self.DEPOSED), 'module.m.module.h.libvirt_domain.domain')
        self.assertEqual(dr.graph_name(A), 'module.m.module.h.libvirt_domain.domain')
        self.assertEqual(dr.graph_name('module.m.volumes["a b"]'), 'module.m.volumes')

    def test_a_resource_does_not_wait_for_the_deposed_object_of_its_dependency(self):
        # With create_before_destroy, P (which depends on A) waits for the new A, not for the destruction of the old one
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in self.LINES) + '\n'))
            graph = dr.read_graph(write(folder, 'graph.dot', GRAPH))
        text = '\n'.join(dr.report(apply, graph, 3))
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.h.libvirt_domain.domain[0]', path)
        self.assertNotIn('(deposed object 12345678)', path)
        self.assertIn('from the graph', path)
        self.assertIn('(deposed object 12345678)', text.split('Slowest resources')[1].split('\n\n')[0])

    def test_the_deposed_object_is_destroyed_after_the_new_one_and_what_depends_on_it(self):
        lines = [(0, A + ': Creating...'), (30, A + ': Creation complete after 30s [id=new]'),
                 (30, P + ': Creating...'), (90, P + ': Creation complete after 1m0s [id=p]'),
                 (90, self.DEPOSED + ': Destroying... [id=old]'), (100, self.DEPOSED + ': Destruction complete after 10s')]
        text, _ = report_of(lines, GRAPH, 3)
        path = text.split('Critical path')[1].split('\n\n')[0]
        order = [path.index(x) for x in ('m.h.libvirt_domain.domain[0]', 'm.h.terraform_data.provisioning[0]',
                                         '(deposed object 12345678)')]
        self.assertEqual(order, sorted(order))
        self.assertIn('none over 1 s', text)


def log_of(lines):
    return '\n'.join(stamp(t) + x for t, x in lines) + '\n'


def report_of(lines, graph_text=None, parallelism=10, **options):
    with tempfile.TemporaryDirectory() as folder:
        apply = load(write(folder, 'apply.log', log_of(lines)))
        graph = dr.read_graph(write(folder, 'graph.dot', graph_text)) if graph_text else None
    return '\n'.join(dr.report(apply, graph, parallelism, **options)), apply


class TestPartialApply(unittest.TestCase):
    """An apply that failed or was interrupted: the operations that started and never ended are not dropped"""
    FIRST_FAILS = [(0, 'Plan: 2 to add, 0 to change, 0 to destroy.'), (0, P + ': Creating...'),
                   (100, 'Error: remote-exec provisioner error')]
    LATER_FAILS = [(0, 'Plan: 2 to add, 0 to change, 0 to destroy.'), (0, A + ': Creating...'),
                   (44, A + ': Creation complete after 44s [id=1]'), (44, P + ': Creating...'),
                   (100, 'Error: remote-exec provisioner error')]

    def test_the_first_operation_fails(self):
        text, apply = report_of(self.FIRST_FAILS)
        self.assertNotIn('No resource operation found', text)
        self.assertEqual([o.resource for o in apply.unfinished], [P])
        self.assertIn('PARTIAL', text)
        self.assertIn('1 not finished', text)
        # It ran until the last line of the input
        not_finished = text.split('Not finished')[1].split('\n\n')[0]
        self.assertIn('1m40s  creating   m.h.terraform_data.provisioning[0]', not_finished)

    def test_what_did_not_finish_counts_in_the_times_and_the_concurrency(self):
        text, apply = report_of(self.LATER_FAILS, parallelism=2)
        self.assertIn('Resources: 1 created, 1 not finished', text)
        self.assertIn('PARTIAL', text)
        # From the start of A to the last line of the input, not to the end of A
        self.assertIn('First resource start to the last line of the input: 1m40s', text)
        # P ran from 44 s to the end: 56 s of the 100 s with one operation in flight, and the first 44 s too
        self.assertIn('at most 1 at the same time', text)
        self.assertIn('the limit of 2 was reached 0% of the time', text)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.h.terraform_data.provisioning[0]  (not finished)', path)

    def test_a_complete_apply_is_not_marked_partial(self):
        text, apply = report_of(LINES)
        self.assertEqual(apply.unfinished, [])
        self.assertNotIn('PARTIAL', text)
        self.assertNotIn('not finished', text)

    def test_without_timestamps_the_unfinished_operations_are_listed(self):
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', P + ': Creating...\n' + A + ': Creating...\n' + A +
                               ': Creation complete after 44s [id=1]\n'))
        text = '\n'.join(dr.report(apply))
        self.assertIn('PARTIAL', text)
        self.assertIn('Not finished', text)
        self.assertIn('m.h.terraform_data.provisioning[0]', text.split('Not finished')[1])

    def test_a_timings_file_with_a_start_and_no_end(self):
        events = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': P, 'action': 'Creating'},
                  {'ts': '2026-12-02T10:01:00.000+00:00', 'event': 'start', 'resource': A, 'action': 'Creating'}]
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, 'timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            apply = dr.Apply()
            dr.build_operations(apply, dr.events_from_timings(path))
        self.assertEqual(sorted(o.resource for o in apply.unfinished), sorted([A, P]))
        text = '\n'.join(dr.report(apply))
        self.assertIn('2 not finished', text)
        # The last event is the end of the input: P ran for a minute, A for no time
        self.assertIn('1m0s  creating   m.h.terraform_data.provisioning[0]', text.split('Not finished')[1])

    def test_nothing_started_is_still_nothing(self):
        self.assertEqual(report_of([(0, 'Plan: 0 to add')])[0], 'No resource operation found.')


# Destroying: the domain D first, the volume V it uses after. In the graph, as for a creation, D depends on V.
D = 'module.m.libvirt_domain.domain[0]'
V = 'module.m.libvirt_volume.main_disk[0]'
DESTROY_GRAPH = '''digraph {
  subgraph "root" {
    "[root] module.m.libvirt_domain.domain (expand)" -> "[root] module.m.libvirt_volume.main_disk (expand)"
  }
}
'''


class TestDestruction(unittest.TestCase):
    """What is destroyed waits for what depends on it, the other way round than what is created"""
    DESTROY = [(0, 'Plan: 0 to add, 0 to change, 2 to destroy.'),
               (0, D + ': Destroying... [id=d]'), (10, D + ': Destruction complete after 10s'),
               (10, V + ': Destroying... [id=v]'), (20, V + ': Destruction complete after 10s'),
               (20, 'Apply complete! Resources: 0 added, 0 changed, 2 destroyed.')]

    def test_the_critical_path_of_a_destruction_goes_through_what_depends_on_it(self):
        text, _ = report_of(self.DESTROY, DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.libvirt_domain.domain[0]', path)
        self.assertIn('m.libvirt_volume.main_disk[0]', path)
        self.assertLess(path.index('libvirt_domain'), path.index('libvirt_volume'))

    def test_the_wait_for_what_depends_on_it_is_not_a_wait_for_a_free_slot(self):
        text, _ = report_of(self.DESTROY, DESTROY_GRAPH)
        self.assertIn('Waits after the dependencies were done: none over 1 s', text)

    def test_a_creation_still_waits_for_what_it_depends_on(self):
        lines = [(0, V + ': Creating...'), (10, V + ': Creation complete after 10s [id=v]'),
                 (10, D + ': Creating...'), (20, D + ': Creation complete after 10s [id=d]')]
        text, _ = report_of(lines, DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertLess(path.index('libvirt_volume'), path.index('libvirt_domain'))
        self.assertIn('none over 1 s', text)

    def test_a_replacement_destroys_then_creates_the_same_resource(self):
        lines = [(0, V + ': Destroying... [id=old]'), (10, V + ': Destruction complete after 10s'),
                 (10, V + ': Creating...'), (30, V + ': Creation complete after 20s [id=new]')]
        text, _ = report_of(lines, DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('10s  destroyed  m.libvirt_volume.main_disk[0]', path)
        self.assertIn('20s  created    m.libvirt_volume.main_disk[0]', path)
        self.assertIn('none over 1 s', text)


class TestDeposedAfterTheDependents(unittest.TestCase):
    """The old object is destroyed last: also after the destruction of what depended on it"""
    DEPOSED = V + ' (deposed object 12345678)'
    # The new volume exists at 30 s; its old domain, which depends on it, is destroyed until 90 s; then the old volume
    LINES = [(0, V + ': Creating...'), (30, V + ': Creation complete after 30s [id=new]'),
             (30, D + ': Destroying... [id=d]'), (90, D + ': Destruction complete after 1m0s'),
             (90, DEPOSED + ': Destroying... [id=old]'), (100, DEPOSED + ': Destruction complete after 10s')]

    def test_the_destruction_of_a_dependent_is_a_prerequisite(self):
        text, _ = report_of(self.LINES, DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.libvirt_domain.domain[0]', path)
        self.assertLess(path.index('libvirt_domain'), path.index('(deposed object 12345678)'))
        self.assertNotIn('after the previous one ended', path)

    def test_it_did_not_wait_for_a_free_slot(self):
        text, _ = report_of(self.LINES, DESTROY_GRAPH)
        waits = text.split('Waited after all its dependencies were done')[1]
        self.assertNotIn('(deposed object 12345678)', waits)

    def test_the_old_object_follows_the_new_one_when_nothing_depends_on_it(self):
        lines = [self.LINES[0], self.LINES[1], (30, self.DEPOSED + ': Destroying... [id=old]'),
                 (40, self.DEPOSED + ': Destruction complete after 10s')]
        text, _ = report_of(lines, DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertLess(path.index('created'), path.index('(deposed object 12345678)'))
        self.assertIn('Waits after the dependencies were done: none over 1 s', text)

    def test_the_new_object_alone_is_not_what_it_waited_for(self):
        # Without the domain in the apply, only the new volume is a prerequisite, and there was a wait
        lines = [self.LINES[0], self.LINES[1], self.LINES[4], self.LINES[5]]
        text, _ = report_of(lines, DESTROY_GRAPH)
        self.assertIn('(deposed object 12345678)', text.split('Waited after all its dependencies were done')[1])


class TestInputThatBeginsInTheMiddle(unittest.TestCase):
    """A log captured partway through an apply: some completions have no start"""
    LINES = [(5, A + ': Creation complete after 1m0s [id=1]'), (10, P + ': Creating...'),
             (20, P + ': Creation complete after 10s [id=2]')]

    def test_a_completion_without_a_start_is_not_an_operation_in_flight(self):
        text, _ = report_of(self.LINES)
        self.assertIn('at most 1 at the same time', text)

    def test_the_limit_is_measured_with_the_operations_that_are_known(self):
        text, _ = report_of(self.LINES, parallelism=1)
        self.assertIn('the limit of 1 was reached 100% of the time', text)

    def test_the_duration_of_what_has_no_start_is_still_listed_and_the_report_says_so(self):
        text, apply = report_of(self.LINES)
        self.assertIn('1m0s  created    m.h.libvirt_domain.domain[0]', text.split('Slowest resources')[1].split('\n\n')[0])
        self.assertIn('Resources: 2 created', text)
        self.assertIn('NOTE: 1 operation has an end and no start in the input', text)

    def test_a_complete_input_or_one_without_times_has_no_note(self):
        self.assertNotIn('NOTE', report_of(LINES)[0])
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(x for _, x in LINES) + '\n'))
        self.assertNotIn('NOTE', '\n'.join(dr.report(apply)))


class TestPredecessors(unittest.TestCase):
    def test_a_long_operation_followed_by_two_short_ones_stays_in_the_path(self):
        # A takes 100 s, then P 1 s, then Q 1 s, one after the other, with a tolerance of 3 s
        lines = [(0, A + ': Creating...'), (100, A + ': Creation complete after 1m40s [id=1]'),
                 (100, P + ': Creating...'), (101, P + ': Creation complete after 1s [id=2]'),
                 (101, Q + ': Creating...'), (102, Q + ': Creation complete after 1s [id=3]')]
        text, _ = report_of(lines)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual([line.split()[-1] for line in path.splitlines()[1:]],
                         ['m.h.libvirt_domain.domain[0]', 'm.h.terraform_data.provisioning[0]',
                          'n.h.terraform_data.provisioning[0]'])

    def test_operations_with_the_same_time_do_not_make_a_chain(self):
        # The times of a log that was buffered: everything is received at once. Nothing started before the others, so
        # nothing is the predecessor of anything
        lines = [(0, A + ': Creating...'), (0, P + ': Creating...'), (0, Q + ': Creating...'),
                 (0, A + ': Creation complete after 10s [id=1]'), (0, P + ': Creation complete after 20s [id=2]'),
                 (0, Q + ': Creation complete after 30s [id=3]')]
        text, _ = report_of(lines)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual(len(path.splitlines()), 2)  # the title and one operation

    def test_an_operation_that_ended_after_it_is_not_its_predecessor(self):
        # B starts at 100 and ends at 101, C ends at 102: C is not what B waited for
        lines = [(0, A + ': Creating...'), (100, A + ': Creation complete after 1m40s [id=1]'),
                 (100, P + ': Creating...'), (100, Q + ': Creating...'),
                 (101, P + ': Creation complete after 1s [id=2]'), (102, Q + ': Creation complete after 2s [id=3]')]
        text, _ = report_of(lines)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual(path.count('terraform_data.provisioning'), 1)
        self.assertIn('m.h.libvirt_domain.domain[0]', path)


class TestActionInTheLines(unittest.TestCase):
    """A replaced resource has two operations: every line says which one it is"""
    LINES = [(0, A + ': Destroying... [id=old]'), (1, A + ': Destruction complete after 1s'),
             (1, A + ': Creating...'), (31, A + ': Creation complete after 30s [id=new]')]

    def test_the_destruction_and_the_creation_of_a_resource_are_told_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in self.LINES) + '\n'))
        text = '\n'.join(dr.report(apply))
        slowest = text.split('Slowest resources')[1].split('\n\n')[0]
        self.assertIn('30s  created    m.h.libvirt_domain.domain[0]', slowest)
        self.assertIn('1s  destroyed  m.h.libvirt_domain.domain[0]', slowest)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('1s  destroyed  m.h.libvirt_domain.domain[0]', path)
        self.assertIn('30s  created    m.h.libvirt_domain.domain[0]', path)


class TestStartWithBrackets(unittest.TestCase):
    """The id, the name or the tag Name of a start can have brackets of its own: the suffix goes to the last bracket"""
    def test_these_starts_are_recognised(self):
        for suffix in ('[id=role[1]]', '[id=["a","b"]]', '[name=a]b]', '[tags.Name=web [prod]]', '[id=simple]', ''):
            line = A + ': Modifying... ' + suffix if suffix else A + ': Creating...'
            match = dr.START_RE.match(line)
            self.assertIsNotNone(match, line)
            self.assertEqual(match.group('resource'), A)

    def test_these_are_not_starts(self):
        for line in (A + ': Modifying... [id=x] and more', A + ' (remote-exec): Modifying... [id=x[1]]',
                     A + ': Modifying... [10s elapsed]x', A + ': Modifying... [no equal sign]'):
            self.assertIsNone(dr.START_RE.match(line), line)

    def test_a_start_with_brackets_gives_an_operation(self):
        lines = [(0, A + ': Modifying... [id=role[1]]'), (7, A + ': Modifications complete after 7s [id=role[1]]')]
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in lines) + '\n'))
        self.assertEqual([(o.resource, o.action, o.end - o.start) for o in apply.operations],
                         [(A, 'Modifications', 7)])


class TestFolder(unittest.TestCase):
    """--folder: what the pipelines run at the end of a build"""
    EVENTS = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': A, 'action': 'Creating'},
              {'ts': '2026-12-02T10:00:44.000+00:00', 'event': 'complete', 'resource': A, 'action': 'Creation',
               'seconds': 44.0}]

    def timings(self, folder, name, events=None):
        text = '\n'.join(json.dumps(e) for e in (events or self.EVENTS)) + '\n'
        return write(folder, name + '-timings.jsonl', text)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = dr.main(list(args))
        return status, out.getvalue()

    def test_a_report_is_written_next_to_each_timings_file_and_printed(self):
        with tempfile.TemporaryDirectory() as folder:
            self.timings(folder, 'sumaform')
            self.timings(folder, 'sumaform-mirror-aws')
            write(folder, 'sumaform.log', 'not a timings file')
            status, out = self.run_main('--folder', folder, '--parallelism', '30')
            written = sorted(os.listdir(folder))
            with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                content = f.read()
        self.assertEqual(status, 0)
        self.assertEqual(written, ['sumaform-deploy-report.txt', 'sumaform-mirror-aws-deploy-report.txt',
                                   'sumaform-mirror-aws-timings.jsonl', 'sumaform-timings.jsonl', 'sumaform.log'])
        self.assertIn('the limit of 30 was reached', content)
        self.assertEqual(out.count('=== deploy_report: '), 2)
        self.assertIn(content, out)

    def test_the_log_of_the_deployment_next_to_the_timings_gives_the_salt_states(self):
        prefix = P + ' (remote-exec): '
        salt = [prefix + '          ID: mgradm_install', prefix + '    Duration: 158400.5 ms',
                prefix + 'Total run time: 158.4 s']
        events = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': P, 'action': 'Creating'},
                  {'ts': '2026-12-02T10:03:00.000+00:00', 'event': 'complete', 'resource': P, 'action': 'Creation',
                   'seconds': 180.0}]
        with tempfile.TemporaryDirectory() as folder:
            self.timings(folder, 'sumaform', events)
            write(folder, 'sumaform.log', '\n'.join(salt) + '\n')  # a log has no timestamps in the pipelines
            self.timings(folder, 'other', events)  # no other.log: no Salt for this one, and no error
            status, out = self.run_main('--folder', folder)
            with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                with_salt = f.read()
            with open(os.path.join(folder, 'other-deploy-report.txt')) as f:
                without_salt = f.read()
        self.assertEqual(status, 0)
        self.assertIn('2m38s  mgradm_install', with_salt)
        self.assertIn('provisioning 3m0s, of which 22s outside Salt', with_salt)
        # The times come from the timings file, the log only adds the Salt
        self.assertIn('First resource start to last resource end: 3m0s', with_salt)
        self.assertNotIn('Salt highstates', without_salt)
        self.assertEqual(out.count('Apply report'), 2)

    def test_nothing_to_do_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, 'sumaform.log', 'text')
            status, out = self.run_main('--folder', folder)
            self.assertEqual(os.listdir(folder), ['sumaform.log'])
        self.assertEqual(status, 0)
        self.assertIn('no *-timings.jsonl', out)
        # A folder that does not exist is the same: the build did not get as far as a deployment
        self.assertEqual(self.run_main('--folder', '/does/not/exist')[0], 0)

    def test_a_report_that_cannot_be_written_does_not_hide_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            self.timings(folder, 'a')
            os.mkdir(os.path.join(folder, 'a-deploy-report.txt'))  # the file of the report is a directory
            self.timings(folder, 'b')
            status, out = self.run_main('--folder', folder)
            written = os.path.isfile(os.path.join(folder, 'b-deploy-report.txt'))
        self.assertEqual(status, 1)
        self.assertIn('deploy_report failed for', out)
        self.assertIn('a-timings.jsonl', out.split('deploy_report failed for')[1].split('\n')[0])
        self.assertTrue(written)  # the second one was done
        self.assertEqual(out.count('Apply report'), 2)  # and the first one was printed all the same

    def test_a_broken_file_does_not_hide_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, 'a-timings.jsonl', 'not json\n{"ts":\n')
            self.timings(folder, 'b')
            status, out = self.run_main('--folder', folder)
            written = sorted(os.listdir(folder))
        self.assertEqual(status, 1)
        self.assertIn('deploy_report failed for', out)
        self.assertIn('a-timings.jsonl', out.split('deploy_report failed for')[1].split('\n')[0])
        self.assertIn('Apply report', out)  # the second file
        self.assertEqual(written, ['a-timings.jsonl', 'b-deploy-report.txt', 'b-timings.jsonl'])

    def test_folder_cannot_be_mixed_with_the_other_inputs(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for other in ('--timings', '--log', '--graph'):
                with self.assertRaises(SystemExit):
                    dr.main(['--folder', '.', other, 'x'])


# Two instances of a module (a count or a for_each), each with a domain and a provisioning that depends on it
H0 = 'module.m.module.h[0].libvirt_domain.domain[0]'
H1 = 'module.m.module.h[1].libvirt_domain.domain[0]'
HA = 'module.m.module.h["a"].libvirt_domain.domain[0]'
HB = 'module.m.module.h["b"].libvirt_domain.domain[0]'
INSTANCES_GRAPH = '''digraph {
  subgraph "root" {
    "[root] module.m.module.h.terraform_data.provisioning (expand)" -> "[root] module.m.module.h.libvirt_domain.domain (expand)"
  }
}
'''


def prov(domain):
    return domain.replace('libvirt_domain.domain', 'terraform_data.provisioning')


class TestRetries(unittest.TestCase):
    """The salt-shaker pipeline retries the provisioning: the timings file is appended to, a resource starts twice"""
    LINES = [(0, P + ': Creating...'), (120, P + ': Creating...'),
             (180, P + ': Creation complete after 1m0s [id=1]')]

    def test_the_first_attempt_is_kept(self):
        text, apply = report_of(self.LINES)
        self.assertEqual(len(apply.retried), 1)
        self.assertEqual(apply.retried[0].end - apply.retried[0].start, 120)  # it ended when the second one started
        # From the start of the first attempt, not of the second one
        self.assertIn('First resource start to last resource end: 3m0s', text)

    def test_the_report_says_that_an_attempt_was_started_again(self):
        text, _ = report_of(self.LINES)
        self.assertIn('NOTE: 1 attempt', text)
        self.assertIn('started again', text)
        attempts = text.split('Retried attempts')[1].split('\n\n')[0]
        self.assertIn('2m0s', attempts)
        self.assertIn('m.h.terraform_data.provisioning[0]', attempts)
        self.assertIn('Resources: 1 created', text)

    def test_the_attempts_are_in_the_critical_path(self):
        text, _ = report_of(self.LINES)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual(path.count('m.h.terraform_data.provisioning[0]'), 2)
        self.assertIn('(not finished: started again)', path)

    def test_several_retries(self):
        lines = [(0, P + ': Creating...'), (60, P + ': Creating...'), (100, P + ': Creating...'),
                 (130, P + ': Creation complete after 30s [id=1]')]
        text, apply = report_of(lines)
        self.assertEqual([o.end - o.start for o in apply.retried], [60, 40])
        self.assertIn('NOTE: 2 attempts', text)

    def test_without_a_retry_there_is_no_note(self):
        text, apply = report_of(LINES)
        self.assertEqual(apply.retried, [])
        self.assertNotIn('started again', text)


class TestModuleInstances(unittest.TestCase):
    """The graph has no index: the instances of a module must not be taken for each other"""
    def test_the_dependency_is_in_the_same_instance_of_the_module(self):
        lines = [(0, H0 + ': Creating...'), (5, H0 + ': Creation complete after 5s [id=0]'),
                 (0, H1 + ': Creating...'), (9, H1 + ': Creation complete after 9s [id=1]'),
                 (10, prov(H0) + ': Creating...'), (20, prov(H0) + ': Creation complete after 10s [id=2]')]
        text, _ = report_of(lines, INSTANCES_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.h[0].libvirt_domain.domain[0]', path)
        self.assertNotIn('h[1]', path)
        waits = text.split('Waited after all its dependencies were done')[1]
        self.assertIn('5s', waits.splitlines()[1])

    def test_the_dependency_is_in_the_same_instance_of_a_module_with_keys(self):
        lines = [(0, HA + ': Creating...'), (10, HA + ': Creation complete after 10s [id=a]'),
                 (0, HB + ': Creating...'), (30, HB + ': Creation complete after 30s [id=b]'),
                 (40, prov(HA) + ': Creating...'), (50, prov(HA) + ': Creation complete after 10s [id=pa]')]
        text, _ = report_of(lines, INSTANCES_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('h["a"].libvirt_domain', path)
        self.assertNotIn('h["b"]', path)
        waits = text.split('Waited after all its dependencies were done')[1]
        self.assertIn('30s', waits.splitlines()[1])

    def test_instances_of_other_modules_are_still_dependencies(self):
        # The dependency is in another module: nothing to compare, what the graph says is kept
        other = 'module.k.libvirt_volume.v[0]'
        graph = INSTANCES_GRAPH.replace('}\n}', '    "[root] module.m.module.h.libvirt_domain.domain (expand)" -> '
                                        '"[root] module.k.libvirt_volume.v (expand)"\n  }\n}')
        lines = [(0, other + ': Creating...'), (4, other + ': Creation complete after 4s [id=v]'),
                 (4, H0 + ': Creating...'), (9, H0 + ': Creation complete after 5s [id=0]')]
        text, _ = report_of(lines, graph)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('k.libvirt_volume.v[0]', path)
        self.assertIn('m.h[0].libvirt_domain.domain[0]', path)

    def test_compatible_instances(self):
        compatible = dr.compatible_modules
        self.assertTrue(compatible(H0, prov(H0)))
        self.assertFalse(compatible(H0, H1))
        self.assertFalse(compatible(HA, HB))
        self.assertTrue(compatible(HA, prov(HA)))
        self.assertTrue(compatible(A, P))  # no index
        self.assertTrue(compatible(H0, 'module.k.libvirt_volume.v[0]'))  # not the same module
        self.assertTrue(compatible('module.m.module.h[0].module.g[1].x.y[0]', 'module.m.module.h[0].module.z[2].x.y[0]'))
        self.assertFalse(compatible('module.m.module.h[0].module.g[1].x.y[0]', 'module.m.module.h[0].module.g[2].x.y[0]'))


class TestOperationsWithTheSameTime(unittest.TestCase):
    """The times of a log have a resolution of one second: a fast resource starts and ends at the same time"""
    def peak(self, lines, parallelism=10):
        text, _ = report_of(lines, parallelism=parallelism)
        return text.split('at most ')[1].split(' ')[0]

    def test_one_resource_that_starts_and_ends_at_the_same_time(self):
        self.assertEqual(self.peak([(5, A + ': Creating...'), (5, A + ': Creation complete after 0s [id=1]')]), '1')

    def test_a_fast_resource_during_a_longer_one(self):
        lines = [(0, B + ': Creating...'), (5, A + ': Creating...'), (5, A + ': Creation complete after 0s [id=1]'),
                 (10, B + ': Creation complete after 10s [id=2]')]
        self.assertEqual(self.peak(lines), '2')

    def test_fast_resources_of_the_same_second_do_not_add_up(self):
        # Ten resources that take no time, one after the other during the same second, and one that lasts: at most 2
        lines = [(0, B + ': Creating...')]
        for i in range(10):
            resource = 'module.m.libvirt_volume.v[%d]' % i
            lines += [(5, resource + ': Creating...'), (5, resource + ': Creation complete after 0s [id=%d]' % i)]
        lines.append((10, B + ': Creation complete after 10s [id=b]'))
        self.assertEqual(self.peak(lines), '2')

    def test_a_fast_resource_needs_a_free_slot(self):
        # Two resources last until 10 s, with a limit of 2: the fast one of 5 s ran in a slot that was just freed
        lines = [(0, B + ': Creating...'), (0, C + ': Creating...'), (5, A + ': Creating...'),
                 (5, A + ': Creation complete after 0s [id=1]'), (10, B + ': Creation complete after 10s [id=2]'),
                 (10, C + ': Creation complete after 10s [id=3]')]
        self.assertEqual(self.peak(lines, parallelism=2), '2')
        self.assertEqual(self.peak(lines, parallelism=3), '3')

    def test_what_ends_when_another_starts_is_not_an_overlap(self):
        lines = [(0, B + ': Creating...'), (10, B + ': Creation complete after 10s [id=1]'),
                 (10, A + ': Creating...'), (20, A + ': Creation complete after 10s [id=2]')]
        self.assertEqual(self.peak(lines), '1')

    def test_the_time_at_the_limit_is_not_changed_by_a_fast_resource(self):
        lines = [(0, B + ': Creating...'), (5, A + ': Creating...'), (5, A + ': Creation complete after 0s [id=1]'),
                 (10, B + ': Creation complete after 10s [id=2]')]
        text, _ = report_of(lines, parallelism=1)
        self.assertIn('the limit of 1 was reached 100% of the time', text)


class TestDestructionAfterAModification(unittest.TestCase):
    """What is destroyed also waits for the dependent that is modified to stop using it"""
    LINES = [(0, D + ': Modifying... [id=d]'), (90, D + ': Modifications complete after 1m30s [id=d]'),
             (90, V + ': Destroying... [id=v]'), (100, V + ': Destruction complete after 10s')]

    def test_the_modification_of_the_dependent_is_a_prerequisite(self):
        text, _ = report_of(self.LINES, DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.libvirt_domain.domain[0]', path)
        self.assertLess(path.index('libvirt_domain'), path.index('libvirt_volume'))

    def test_it_is_not_a_wait_for_a_free_slot(self):
        text, _ = report_of(self.LINES, DESTROY_GRAPH)
        self.assertIn('Waits after the dependencies were done: none over 1 s', text)

    def test_a_modification_after_the_destruction_does_not_hide_a_wait(self):
        # The dependent is modified after the volume it used was destroyed and replaced: not a prerequisite
        lines = [(0, D + ': Creating...'), (1, D + ': Creation complete after 1s [id=d]'),
                 (50, V + ': Destroying... [id=v]'), (60, V + ': Destruction complete after 10s'),
                 (60, D + ': Modifying... [id=d]'), (100, D + ': Modifications complete after 40s [id=d]')]
        text, _ = report_of(lines, DESTROY_GRAPH)
        waits = text.split('Waited after all its dependencies were done')[1]
        self.assertIn('libvirt_volume', waits)


class TestTimingsWinOverTheLog(unittest.TestCase):
    """With a timings file, the log next to it is read for its Salt output only: its times are not the ones to use"""
    def run_analyse(self, log_text):
        events = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': A, 'action': 'Creating'},
                  {'ts': '2026-12-02T10:00:44.000+00:00', 'event': 'complete', 'resource': A, 'action': 'Creation',
                   'seconds': 44.0},
                  {'ts': '2026-12-02T10:00:44.000+00:00', 'event': 'start', 'resource': P, 'action': 'Creating'}]
        with tempfile.TemporaryDirectory() as folder:
            timings = write(folder, 'sumaform-timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            log = write(folder, 'sumaform.log', log_text)
            return '\n'.join(dr.analyse(timings, log, None, None, 10, 5, False))

    def log(self):
        prefix = '[2026-12-02T10:30:00Z] ' + P + ' (remote-exec): '
        return '\n'.join(['[2026-12-02T10:30:00Z] Plan: 2 to add, 0 to change, 0 to destroy.',
                           prefix + '          ID: mgradm_install', prefix + '    Duration: 158400.5 ms',
                           prefix + 'Total run time: 158.4 s',
                           '[2026-12-02T10:40:00Z] Apply complete! Resources: 2 added, 0 changed, 0 destroyed.']) + '\n'

    def test_the_times_of_the_log_do_not_extend_what_did_not_finish(self):
        text = self.run_analyse(self.log())
        # P started at 44 s and the timings file ends there: it ran for no time, not until the log at 30 minutes
        not_finished = text.split('Not finished')[1].split('\n\n')[0]
        self.assertIn('0s  creating   m.h.terraform_data.provisioning[0]', not_finished)
        self.assertIn('First resource start to the last line of the input: 44s', text)

    def test_the_plan_and_the_end_of_the_log_are_not_used(self):
        self.assertNotIn('From the plan to "Apply complete"', self.run_analyse(self.log()))

    def test_the_salt_output_of_the_log_is_still_used(self):
        self.assertIn('2m38s  mgradm_install', self.run_analyse(self.log()))

    def test_a_log_alone_still_gives_its_times(self):
        with tempfile.TemporaryDirectory() as folder:
            log = write(folder, 'apply.log', self.log())
            text = '\n'.join(dr.analyse(None, log, None, None, 10, 5, False))
        self.assertNotIn('No timestamps', text)


# The Feilong and ssh backends have no count on their provisioning: no index in the address
S390 = 'module.m.module.s390_minion[0]'
S390_PROVISIONING = S390 + '.terraform_data.provisioning'


def salt_lines(resource, states, total=None):
    """The output of a highstate printed by the provisioner of resource: states is [(id, milliseconds)]"""
    prefix = resource + ' (remote-exec): '
    lines = []
    for state, milliseconds in states:
        lines += [prefix + '          ID: ' + state, prefix + '    Duration: %s ms' % milliseconds]
    if total is not None:
        lines.append(prefix + 'Total run time: %s s' % total)
    return lines


class TestProvisioningWithoutAnIndex(unittest.TestCase):
    def apply_of(self, lines):
        with tempfile.TemporaryDirectory() as folder:
            return load(write(folder, 'apply.log', '\n'.join(lines) + '\n'))

    def test_the_salt_output_of_an_unindexed_provisioning_is_read(self):
        apply = self.apply_of(salt_lines(S390_PROVISIONING, [('install', 120000.0)], 120))
        self.assertEqual(list(apply.salt), [(S390, '')])
        self.assertEqual(apply.salt[(S390, '')]['states'], [(120.0, 'install')])

    def test_the_indexed_hosts_keep_their_identity(self):
        lines = (salt_lines(P, [('a', 1000.0)]) + salt_lines(P.replace('[0]', '[1]'), [('b', 2000.0)]) +
                 salt_lines(S390_PROVISIONING, [('c', 3000.0)]))
        apply = self.apply_of(lines)
        self.assertEqual(sorted(apply.salt), sorted([(P[:-len('.terraform_data.provisioning[0]')], '0'),
                                                     (P[:-len('.terraform_data.provisioning[0]')], '1'),
                                                     (S390, '')]))

    def test_the_report_shows_the_host_without_an_index_in_its_name(self):
        text = '\n'.join(dr.salt_section(self.apply_of(salt_lines(S390_PROVISIONING, [('install', 120000.0)])).salt))
        self.assertIn('m.s390_minion[0]: 1 states, 2m0s', text)
        self.assertNotIn('[]', text)

    def test_an_unindexed_host_never_gets_an_empty_index_in_its_name(self):
        # Not a real case: an unindexed provisioning and an indexed one in the same module
        lines = salt_lines(S390_PROVISIONING, [('a', 1000.0)]) + salt_lines(S390_PROVISIONING + '[1]', [('b', 2000.0)])
        text = '\n'.join(dr.salt_section(self.apply_of(lines).salt))
        self.assertNotIn('[]', text)
        self.assertIn('m.s390_minion[0][1]: 1 states', text)

    def test_the_provisioning_time_of_an_unindexed_host_is_found(self):
        lines = [(0, S390_PROVISIONING + ': Creating...'), (180, S390_PROVISIONING + ': Creation complete after 3m0s [id=1]')]
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', log_of(lines) + '\n'.join(salt_lines(
                S390_PROVISIONING, [('install', 120000.0)], 120)) + '\n'))
        text = '\n'.join(dr.report(apply))
        self.assertIn('provisioning 3m0s, of which 1m0s outside Salt', text)

    def test_the_provisioning_time_is_not_taken_from_another_host(self):
        other = 'module.m.module.other[0].terraform_data.provisioning'
        ops = [dr.Operation(other, 'Creation')]
        ops[0].done, ops[0].seconds = True, 99.0
        self.assertIsNone(dr.provisioning_seconds((S390, ''), ops))
        self.assertEqual(dr.provisioning_seconds(('module.m.module.other[0]', ''), ops), 99.0)


class TestARetryFollowsItsFirstAttempt(unittest.TestCase):
    """With the graph, the retry of a resource waited for the attempt before it, not for a free slot"""
    LINES = [(0, A + ': Creating...'), (10, A + ': Creation complete after 10s [id=1]'),
             (10, P + ': Creating...'), (130, P + ': Creating...'),
             (190, P + ': Creation complete after 1m0s [id=2]')]

    def test_the_first_attempt_is_in_the_critical_path(self):
        text, _ = report_of(self.LINES, GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual(path.count('m.h.terraform_data.provisioning[0]'), 2)
        self.assertIn('2m0s  creating', path)

    def test_it_is_not_a_wait_for_a_free_slot(self):
        text, _ = report_of(self.LINES, GRAPH)
        self.assertIn('Waits after the dependencies were done: none over 1 s', text)

    def test_only_an_attempt_before_is_a_prerequisite(self):
        lines = [(0, A + ': Creating...'), (10, A + ': Creation complete after 10s [id=1]'),
                 (10, P + ': Creating...'), (60, P + ': Creating...'), (130, P + ': Creating...'),
                 (190, P + ': Creation complete after 1m0s [id=2]')]
        _, apply = report_of(lines, GRAPH)
        first, second = apply.retried
        third = [o for o in apply.operations if o.resource == P][0]
        prerequisites = dr.Prerequisites(apply.operations + apply.retried, self.graph())
        self.assertNotIn(second, prerequisites.of(first))
        self.assertNotIn(third, prerequisites.of(first))
        self.assertIn(first, prerequisites.of(second))
        self.assertNotIn(third, prerequisites.of(second))
        self.assertIn(second, prerequisites.of(third))

    def graph(self):
        with tempfile.TemporaryDirectory() as folder:
            return dr.read_graph(write(folder, 'graph.dot', GRAPH))

    def test_without_the_graph_nothing_changes(self):
        text, _ = report_of(self.LINES)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual(path.count('m.h.terraform_data.provisioning[0]'), 2)


class TestSaltOfACutLog(unittest.TestCase):
    """A log captured during a provisioning has Salt durations, and no line of terraform about an operation"""
    def test_the_salt_section_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(salt_lines(P, [('mgradm_install', 158400.5)], 158.4)) + '\n'))
        lines = dr.report(apply)
        self.assertEqual(lines[0], 'No resource operation found.')
        text = '\n'.join(lines)
        self.assertIn('Salt highstates (1 hosts', text)
        self.assertIn('2m38s  mgradm_install', text)

    def test_nothing_at_all_is_still_nothing(self):
        self.assertEqual(dr.report(dr.Apply()), ['No resource operation found.'])
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', 'some text\n'))
        self.assertEqual(dr.report(apply), ['No resource operation found.'])


class TestSaltOfARetriedProvisioning(unittest.TestCase):
    """The Salt of all the attempts is in the log: it cannot be taken away from the time of the last one"""
    def lines(self, retried):
        events = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': P, 'action': 'Creating'}]
        if retried:
            events.append({'ts': '2026-12-02T10:01:00.000+00:00', 'event': 'start', 'resource': P, 'action': 'Creating'})
        events.append({'ts': '2026-12-02T10:02:40.000+00:00', 'event': 'complete', 'resource': P,
                       'action': 'Creation', 'seconds': 100.0})
        # 50 s of Salt before the retry, 60 s during the attempt that succeeded
        salt = salt_lines(P, [('before', 50000.0)], 50) + salt_lines(P, [('after', 60000.0)], 60)
        with tempfile.TemporaryDirectory() as folder:
            timings = write(folder, 'sumaform-timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            log = write(folder, 'sumaform.log', '\n'.join(salt) + '\n')
            return '\n'.join(dr.analyse(timings, log, None, None, 10, 5, False))

    def test_no_time_outside_salt_for_a_retried_provisioning(self):
        text = self.lines(retried=True)
        self.assertNotIn('outside Salt', text)
        self.assertIn('provisioning 1m40s', text)
        self.assertIn('retried', text.split('Salt highstates')[1].split('\n\n')[0])

    def test_the_time_outside_salt_is_given_without_a_retry(self):
        text = self.lines(retried=False)
        self.assertIn('provisioning 1m40s, of which 0s outside Salt', text)


def main_quietly(*args):
    """dr.main with what it prints thrown away: the status"""
    with contextlib.redirect_stdout(io.StringIO()):
        return dr.main(list(args))


class TestGraphFiles(unittest.TestCase):
    EVENTS = TestFolder.EVENTS

    def timings(self, folder, name='sumaform'):
        return write(folder, name + '-timings.jsonl', '\n'.join(json.dumps(e) for e in self.EVENTS) + '\n')

    def gzipped(self, folder, name, text=GRAPH):
        path = os.path.join(folder, name)
        with gzip.open(path, 'wt') as f:
            f.write(text)
        return path

    def test_a_gzipped_graph_is_read_like_a_plain_one(self):
        with tempfile.TemporaryDirectory() as folder:
            plain = dr.read_graph(write(folder, 'graph.dot', GRAPH))
            by_suffix = dr.read_graph(self.gzipped(folder, 'graph.dot.gz'))
            by_content = dr.read_graph(self.gzipped(folder, 'graph-without-the-suffix'))
        self.assertTrue(plain)
        self.assertEqual(by_suffix, plain)
        self.assertEqual(by_content, plain)

    def test_a_graph_next_to_the_timings_is_used_by_the_folder_mode(self):
        for name, make in (('sumaform-graph.dot.gz', lambda f, n: self.gzipped(f, n)),
                           ('sumaform-graph.dot', lambda f, n: write(f, n, GRAPH))):
            with tempfile.TemporaryDirectory() as folder:
                self.timings(folder)
                make(folder, name)
                main_quietly('--folder', folder)
                with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                    text = f.read()
            self.assertIn('(from the graph)', text, name)

    def test_without_a_graph_the_report_is_as_before(self):
        with tempfile.TemporaryDirectory() as folder:
            self.timings(folder)
            self.assertEqual(main_quietly('--folder', folder), 0)
            with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                text = f.read()
        self.assertIn('add --graph to tell', text)
        self.assertNotIn('graph could not be read', text)

    def test_the_compressed_graph_comes_first(self):
        with tempfile.TemporaryDirectory() as folder:
            self.timings(folder)
            self.gzipped(folder, 'sumaform-graph.dot.gz')
            write(folder, 'sumaform-graph.dot', 'not a graph')
            main_quietly('--folder', folder)
            with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                text = f.read()
        self.assertIn('(from the graph)', text)
        self.assertNotIn('graph could not be read', text)

    def test_a_broken_graph_does_not_stop_the_report(self):
        for content in (b'not gzip at all', b'\x1f\x8b\x08\x00broken', b''):
            with tempfile.TemporaryDirectory() as folder:
                self.timings(folder)
                with open(os.path.join(folder, 'sumaform-graph.dot.gz'), 'wb') as f:
                    f.write(content)
                status = main_quietly('--folder', folder)
                with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                    text = f.read()
            self.assertEqual(status, 0, content)
            self.assertIn('Apply report', text)
            self.assertIn('NOTE: the graph', text)
            self.assertIn('could not be read', text)
            self.assertIn('add --graph to tell', text)  # the report is the one without a graph

    def test_a_graph_without_any_dependency_is_not_used(self):
        with tempfile.TemporaryDirectory() as folder:
            self.timings(folder)
            write(folder, 'sumaform-graph.dot', 'digraph {\n}\n')
            main_quietly('--folder', folder)
            with open(os.path.join(folder, 'sumaform-deploy-report.txt')) as f:
                text = f.read()
        self.assertIn('NOTE: the graph', text)
        self.assertIn('add --graph to tell', text)

    def test_the_option_graph_takes_a_gzipped_file_and_a_missing_one_is_a_note(self):
        with tempfile.TemporaryDirectory() as folder:
            timings = self.timings(folder)
            graph = self.gzipped(folder, 'graph.dot.gz')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                dr.main(['--timings', timings, '--graph', graph])
                dr.main(['--timings', timings, '--graph', os.path.join(folder, 'does-not-exist.dot')])
        text = out.getvalue()
        self.assertEqual(text.count('(from the graph)'), 1)
        self.assertEqual(text.count('NOTE: the graph'), 1)


class TestKeysWithDots(unittest.TestCase):
    """The key of an instance (for_each) can have dots: it is not a list of levels"""
    def test_the_dots_of_a_key_are_not_separators(self):
        a = 'module.m["api.host.example"].terraform_data.provisioning[0]'
        b = 'module.m["api.example"].terraform_data.provisioning[0]'
        self.assertEqual(dr.short_name(a), 'm["api.host.example"].terraform_data.provisioning[0]')
        self.assertEqual(dr.short_name(b), 'm["api.example"].terraform_data.provisioning[0]')
        self.assertNotEqual(dr.short_name(a), dr.short_name(b))

    def test_the_other_rules_of_the_short_name_still_apply(self):
        self.assertEqual(dr.short_name('module.m.module.h["a.b"].module.host.libvirt_domain.domain[0]'),
                         'm.h["a.b"].libvirt_domain.domain[0]')
        self.assertEqual(dr.short_name('module.k.module.host.libvirt_volume.main_disk[0]'),
                         'k.libvirt_volume.main_disk[0]')

    def test_two_instances_are_two_lines_of_the_report(self):
        a = 'module.m["api.host.example"].terraform_data.provisioning[0]'
        b = 'module.m["api.example"].terraform_data.provisioning[0]'
        lines = [(0, a + ': Creating...'), (0, b + ': Creating...'),
                 (10, a + ': Creation complete after 10s [id=1]'), (20, b + ': Creation complete after 20s [id=2]')]
        text, _ = report_of(lines)
        slowest = text.split('Slowest resources')[1].split('\n\n')[0]
        self.assertIn('m["api.host.example"].terraform_data.provisioning[0]', slowest)
        self.assertIn('m["api.example"].terraform_data.provisioning[0]', slowest)


class TestStartLines(unittest.TestCase):
    """What terraform prints in the start of an operation on what exists: its id, or else its name or its tag Name"""
    def operation(self, line):
        m = dr.START_RE.match(line)
        return (m.group('resource'), m.group('action')) if m else None

    def test_the_id_the_name_or_the_tag_name(self):
        for suffix in (' [id=i-0abc]', ' [name=web-1]', ' [tags.Name=web 1]', ' [name=]', ''):
            self.assertEqual(self.operation(A + ': Modifying...' + suffix), (A, 'Modifying'), suffix)
            self.assertEqual(self.operation(A + ': Destroying...' + suffix), (A, 'Destroying'), suffix)

    def test_what_is_not_a_start_is_not_one(self):
        for line in (A + ': Modifying... [10s elapsed]', A + ': Still modifying... [id=1, 10s elapsed]',
                     A + ': Modifying... [x]', A + ': Modifying... [id=1] more',
                     A + ' (remote-exec): Modifying... [name=x]', A + ' (local-exec): Destroying... [id=x]'):
            self.assertIsNone(self.operation(line), line)

    def test_the_completion_of_such_an_operation_has_its_start(self):
        lines = [(0, A + ': Modifying... [name=web-1]'), (30, A + ': Modifications complete after 30s [name=web-1]')]
        text, apply = report_of(lines)
        self.assertEqual([(o.start, o.end - o.start) for o in apply.operations], [(apply.operations[0].start, 30)])
        self.assertNotIn('NOTE', text)


class TestOutsideSalt(unittest.TestCase):
    """The time of a provisioning outside Salt, from the summaries of the highstates in the log"""
    def text(self, salt):
        events = [{'ts': '2026-12-02T10:00:00.000+00:00', 'event': 'start', 'resource': P, 'action': 'Creating'},
                  {'ts': '2026-12-02T10:03:00.000+00:00', 'event': 'complete', 'resource': P, 'action': 'Creation',
                   'seconds': 180.0}]
        with tempfile.TemporaryDirectory() as folder:
            timings = write(folder, 'sumaform-timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            log = write(folder, 'sumaform.log', '\n'.join(salt) + '\n')
            return '\n'.join(dr.analyse(timings, log, None, None, 10, 5, False))

    def test_the_summary_is_used_when_the_log_begins_in_the_middle_of_a_highstate(self):
        # 60 s of states are in the log, the highstate took 120 s: 60 s outside Salt, not 120
        text = self.text(salt_lines(P, [('install', 60000.0)], 120))
        self.assertIn('provisioning 3m0s, of which 1m0s outside Salt', text)

    def test_the_summaries_of_all_the_highstates_are_added(self):
        salt = salt_lines(P, [('a', 30000.0)], 40) + salt_lines(P, [('b', 30000.0)], 50)
        self.assertIn('of which 1m30s outside Salt', self.text(salt))

    def test_nothing_is_given_when_the_log_ends_in_a_highstate(self):
        salt = salt_lines(P, [('a', 30000.0)], 40) + salt_lines(P, [('b', 30000.0)])  # no summary for the second
        text = self.text(salt)
        self.assertNotIn('of which', text)
        self.assertIn('provisioning 3m0s, the log does not tell', text)

    def test_nothing_is_given_when_the_log_ends_after_the_id_of_the_next_highstate(self):
        # A complete highstate of 40 s, then the next one has begun: its first state has no duration yet
        salt = salt_lines(P, [('a', 40000.0)], 40) + [P + ' (remote-exec):           ID: b']
        text = self.text(salt)
        self.assertNotIn('of which', text)
        self.assertIn('provisioning 3m0s, the log does not tell', text)

    def test_nothing_is_given_without_any_summary(self):
        text = self.text(salt_lines(P, [('a', 30000.0)]))
        self.assertNotIn('of which', text)
        self.assertIn('provisioning 3m0s, the log does not tell', text)

    def test_a_complete_log_is_as_before(self):
        self.assertIn('of which 22s outside Salt', self.text(salt_lines(P, [('install', 158000.0)], 158)))


# An intermediate resource that only one instance of a module applies, between two other resources
X_H1 = 'module.m.module.h[1].libvirt_volume.x[0]'
S_SHARED = 'module.k.libvirt_volume.v[0]'
P_H0 = 'module.m.module.h[0].terraform_data.provisioning[0]'
SIBLING_GRAPH = '''digraph {
  subgraph "root" {
    "[root] module.m.module.h.terraform_data.provisioning (expand)" -> "[root] module.m.module.h.libvirt_volume.x (expand)"
    "[root] module.m.module.h.libvirt_volume.x (expand)" -> "[root] module.k.libvirt_volume.v (expand)"
  }
}
'''
# The same, for what is destroyed: W depends on Y, Y on Z, so W goes first, then Y, then Z
Z_H0 = 'module.m.module.h[0].libvirt_volume.z[0]'
Y_H1 = 'module.m.module.h[1].libvirt_domain.y[0]'
W_H0 = 'module.m.module.h[0].terraform_data.w[0]'
SIBLING_DESTROY_GRAPH = '''digraph {
  subgraph "root" {
    "[root] module.m.module.h.terraform_data.w (expand)" -> "[root] module.m.module.h.libvirt_domain.y (expand)"
    "[root] module.m.module.h.libvirt_domain.y (expand)" -> "[root] module.m.module.h.libvirt_volume.z (expand)"
  }
}
'''


class TestSiblingInstancesDoNotStopTheTraversal(unittest.TestCase):
    """A resource that only another instance of a module applies is skipped over, like one that is not applied"""
    def test_a_creation_goes_through_the_resource_of_the_other_instance(self):
        lines = [(0, S_SHARED + ': Creating...'), (5, S_SHARED + ': Creation complete after 5s [id=s]'),
                 (5, X_H1 + ': Creating...'), (8, X_H1 + ': Creation complete after 3s [id=x]'),
                 (20, P_H0 + ': Creating...'), (30, P_H0 + ': Creation complete after 10s [id=p]')]
        text, _ = report_of(lines, SIBLING_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('k.libvirt_volume.v[0]', path)
        self.assertIn('m.h[0].terraform_data.provisioning[0]', path)
        self.assertNotIn('h[1]', path)
        # It waited 15 s after what it depends on (the shared resource, at 5 s): the wait of a free slot, not 20 s
        self.assertIn('15s  created', text.split('Waited after all its dependencies were done')[1])

    def test_a_destruction_goes_through_the_resource_of_the_other_instance(self):
        lines = [(0, W_H0 + ': Destroying... [id=w]'), (10, W_H0 + ': Destruction complete after 10s'),
                 (0, Y_H1 + ': Destroying... [id=y]'), (5, Y_H1 + ': Destruction complete after 5s'),
                 (10, Z_H0 + ': Destroying... [id=z]'), (20, Z_H0 + ': Destruction complete after 10s')]
        text, _ = report_of(lines, SIBLING_DESTROY_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.h[0].terraform_data.w[0]', path)
        self.assertIn('m.h[0].libvirt_volume.z[0]', path)
        self.assertNotIn('h[1]', path)
        self.assertIn('Waits after the dependencies were done: none over 1 s', text)

    def test_what_the_same_instance_has_still_stops_the_traversal(self):
        # h[0] applies the intermediate resource too: it is the prerequisite, not the shared resource behind it
        x_h0 = 'module.m.module.h[0].libvirt_volume.x[0]'
        lines = [(0, S_SHARED + ': Creating...'), (5, S_SHARED + ': Creation complete after 5s [id=s]'),
                 (5, x_h0 + ': Creating...'), (15, x_h0 + ': Creation complete after 10s [id=x]'),
                 (15, P_H0 + ': Creating...'), (25, P_H0 + ': Creation complete after 10s [id=p]')]
        text, _ = report_of(lines, SIBLING_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('m.h[0].libvirt_volume.x[0]', path)
        self.assertIn('none over 1 s', text)


class TestRetriedDestructions(unittest.TestCase):
    """A destruction that is started again follows its first attempt, like a creation"""
    DEPOSED = D + ' (deposed object 12345678)'

    def lines(self, resource):
        return [(0, resource + ': Destroying... [id=d]'), (60, resource + ': Destroying... [id=d]'),
                (90, resource + ': Destruction complete after 30s')]

    def check(self, resource):
        text, apply = report_of(self.lines(resource), DESTROY_GRAPH)
        self.assertEqual(len(apply.retried), 1)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertEqual(path.count('libvirt_domain'), 2)
        self.assertIn('1m0s  destroying', path)
        self.assertIn('Waits after the dependencies were done: none over 1 s', text)

    def test_a_plain_destruction(self):
        self.check(D)

    def test_the_destruction_of_a_deposed_object(self):
        self.check(self.DEPOSED)

    def test_only_an_attempt_of_the_same_kind_before_counts(self):
        # A retried creation is not what a destruction of the same address waited for
        lines = [(0, V + ': Creating...'), (10, V + ': Creating...'), (20, V + ': Creation complete after 10s [id=v]'),
                 (30, V + ': Destroying... [id=v]'), (40, V + ': Destruction complete after 10s')]
        _, apply = report_of(lines, DESTROY_GRAPH)
        destruction = [o for o in apply.operations if o.action == 'Destruction'][0]
        creation = apply.retried[0]
        prerequisites = dr.Prerequisites(apply.operations + apply.retried, self.graph())
        self.assertNotIn(creation, prerequisites.of(destruction))

    def graph(self):
        with tempfile.TemporaryDirectory() as folder:
            return dr.read_graph(write(folder, 'graph.dot', DESTROY_GRAPH))


# The key of an instance (for_each) can have a ], a dot, a space and an escaped quote
TRICKY = 'module.m["a]b.c \\"d"].terraform_data.provisioning[0]'
TRICKY_DOMAIN = 'module.m.module.h["a]b.c \\"d"].libvirt_domain.domain[0]'


class TestQuotedKeysWithBrackets(unittest.TestCase):
    """An index ends at its closing bracket, not at the first ] of the key it contains"""
    def test_the_index_is_removed_whole(self):
        self.assertEqual(dr.graph_name(TRICKY), 'module.m.terraform_data.provisioning')
        self.assertEqual(dr.graph_name('module.m["a]b"].terraform_data.provisioning[0]'),
                         'module.m.terraform_data.provisioning')
        self.assertEqual(dr.graph_name('module.m["a]b"].x.y[0] (deposed object 1234abcd)'), 'module.m.x.y')

    def test_the_address_is_split_on_the_dots_of_the_levels_only(self):
        self.assertEqual(dr.split_address(TRICKY),
                         ['module', 'm["a]b.c \\"d"]', 'terraform_data', 'provisioning[0]'])
        self.assertEqual(dr.split_address('a["x]y.z"].b["p.q"]'), ['a["x]y.z"]', 'b["p.q"]'])

    def test_the_name_keeps_the_key(self):
        self.assertEqual(dr.short_name(TRICKY), 'm["a]b.c \\"d"].terraform_data.provisioning[0]')

    def test_the_patterns_of_the_lines_take_the_whole_address(self):
        self.assertEqual(dr.START_RE.match(TRICKY + ': Creating...').group('resource'), TRICKY)
        self.assertEqual(dr.COMPLETE_RE.match(TRICKY + ': Creation complete after 3s [id=1]').group('resource'), TRICKY)
        prov = dr.PROVISIONER_RE.match(TRICKY + ' (remote-exec): ID: x')
        self.assertEqual((prov.group('resource'), prov.group('index')), ('module.m["a]b.c \\"d"]', '0'))

    def test_the_instances_of_a_module_are_told_apart(self):
        a = 'module.m["a]b"].x.y[0]'
        self.assertEqual(dr.module_path(a), [('m', '["a]b"]')])
        self.assertTrue(dr.compatible_modules(a, 'module.m["a]b"].z.w[0]'))
        self.assertFalse(dr.compatible_modules(a, 'module.m["a"].z.w[0]'))
        self.assertFalse(dr.compatible_modules(a, 'module.m["a]c"].z.w[0]'))

    def test_the_dependencies_of_such_an_instance_are_found(self):
        lines = [(0, TRICKY_DOMAIN + ': Creating...'), (30, TRICKY_DOMAIN + ': Creation complete after 30s [id=d]'),
                 (40, TRICKY_DOMAIN.replace('libvirt_domain.domain', 'terraform_data.provisioning') + ': Creating...'),
                 (50, TRICKY_DOMAIN.replace('libvirt_domain.domain', 'terraform_data.provisioning') +
                  ': Creation complete after 10s [id=p]')]
        text, _ = report_of(lines, INSTANCES_GRAPH)
        path = text.split('Critical path')[1].split('\n\n')[0]
        self.assertIn('libvirt_domain.domain[0]', path)
        self.assertIn('10s  created', text.split('Waited after all its dependencies were done')[1])

    def test_a_line_with_thousands_of_indices_is_handled_fast(self):
        # Every line of the output goes through the patterns: the time must grow with the length of the line
        address = 'module.m' + ''.join('["k%d]"]' % i for i in range(4000)) + '.res.x[0]'
        longest = 0.0
        for tail in (': Still creating... [10s elapsed]', ' (remote-exec): Creating...', ': Creating... extra', ''):
            begin = time.perf_counter()
            dr.START_RE.match(address + tail)
            dr.COMPLETE_RE.match(address + tail)
            dr.PROVISIONER_RE.match(address + tail)
            dr.graph_name(address)
            dr.split_address(address)
            longest = max(longest, time.perf_counter() - begin)
        self.assertLess(longest, 1.0)
        self.assertEqual(dr.START_RE.match(address + ': Creating...').group('resource'), address)


class TestSeveralCompletedProvisionings(unittest.TestCase):
    """Inputs that are appended to: the Salt of all the cycles is in the log, so are the cycles in the timings"""
    def text(self, cycles, retry=False):
        events = []
        for i in range(cycles):
            minute = 10 * i
            events.append({'ts': '2026-12-02T10:%02d:00.000+00:00' % minute, 'event': 'start', 'resource': P,
                           'action': 'Creating'})
            if retry and i == 0:
                events.append({'ts': '2026-12-02T10:00:30.000+00:00', 'event': 'start', 'resource': P,
                               'action': 'Creating'})
            events.append({'ts': '2026-12-02T10:%02d:40.000+00:00' % minute, 'event': 'complete', 'resource': P,
                           'action': 'Creation', 'seconds': 100.0})
        salt = []
        for i in range(cycles):
            salt += salt_lines(P, [('state%d' % i, 60000.0)], 60)
        with tempfile.TemporaryDirectory() as folder:
            timings = write(folder, 'sumaform-timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            log = write(folder, 'sumaform.log', '\n'.join(salt) + '\n')
            return '\n'.join(dr.analyse(timings, log, None, None, 10, 5, False))

    def test_the_durations_of_all_the_cycles_are_added(self):
        text = self.text(2)
        self.assertIn('provisioning 3m20s in 2 runs, of which 1m20s outside Salt', text)

    def test_one_cycle_is_as_before(self):
        self.assertIn('provisioning 1m40s, of which 40s outside Salt', self.text(1))

    def test_with_a_retry_the_estimate_is_still_not_given(self):
        text = self.text(2, retry=True)
        self.assertNotIn('of which', text)
        self.assertIn('provisioning 3m20s in 2 runs after 1 retried attempt', text)

    def test_the_provisioning_seconds_of_a_host(self):
        ops = []
        for seconds in (100.0, 100.0, 50.0):
            o = dr.Operation(P, 'Creation')
            o.done, o.seconds = True, seconds
            ops.append(o)
        self.assertEqual(dr.provisioning_seconds((P[:-len('.terraform_data.provisioning[0]')], '0'), ops), 250.0)


class TestUnfinishedProvisioning(unittest.TestCase):
    """The Salt of a run that did not finish is in the log: it cannot be taken away from the runs that did"""
    def start(self, resource, minute):
        return {'ts': '2026-12-02T10:%02d:00.000+00:00' % minute, 'event': 'start', 'resource': resource,
                'action': 'Creating'}

    def complete(self, resource, minute):
        return {'ts': '2026-12-02T10:%02d:40.000+00:00' % minute, 'event': 'complete', 'resource': resource,
                'action': 'Creation', 'seconds': 100.0}

    def text(self, events, salt):
        with tempfile.TemporaryDirectory() as folder:
            timings = write(folder, 'sumaform-timings.jsonl', '\n'.join(json.dumps(e) for e in events) + '\n')
            log = write(folder, 'sumaform.log', '\n'.join(salt) + '\n')
            return '\n'.join(dr.analyse(timings, log, None, None, 10, 5, False))

    def host_line(self, text):
        return [line for line in text.splitlines() if ' states, ' in line][0]

    def test_a_run_that_finished_then_one_that_did_not(self):
        # 100 s with 60 s of Salt, then a second run: 30 s of Salt in the log, and no end for it
        events = [self.start(P, 0), self.complete(P, 0), self.start(P, 10)]
        salt = salt_lines(P, [('first', 60000.0)], 60) + salt_lines(P, [('second', 30000.0)], 30)
        line = self.host_line(self.text(events, salt))
        self.assertNotIn('of which', line)
        self.assertIn('provisioning 1m40s with a run that did not finish, the Salt of the attempts is not told apart',
                      line)

    def test_a_first_run_that_did_not_finish_still_shows_its_salt(self):
        events = [self.start(P, 0)]
        text = self.text(events, salt_lines(P, [('install', 120000.0)], 120))
        self.assertIn('2m0s  install', text)
        self.assertIn('Not finished', text)
        self.assertNotIn('of which', text)

    def test_a_retry_and_a_run_that_did_not_finish(self):
        events = [self.start(P, 0), self.start(P, 1), self.complete(P, 1), self.start(P, 10)]
        salt = salt_lines(P, [('a', 60000.0)], 60)
        line = self.host_line(self.text(events, salt))
        self.assertIn('after 1 retried attempt, with a run that did not finish', line)
        self.assertNotIn('of which', line)

    def test_another_host_that_did_not_finish_changes_nothing_here(self):
        events = [self.start(P, 0), self.complete(P, 0), self.start(Q, 0)]
        salt = salt_lines(P, [('first', 60000.0)], 60)
        self.assertIn('provisioning 1m40s, of which 40s outside Salt', self.host_line(self.text(events, salt)))

    def test_without_an_unfinished_run_it_is_as_before(self):
        events = [self.start(P, 0), self.complete(P, 0)]
        salt = salt_lines(P, [('first', 60000.0)], 60)
        self.assertIn('provisioning 1m40s, of which 40s outside Salt', self.host_line(self.text(events, salt)))


class TestAnEmptyTimingsFile(unittest.TestCase):
    """The timings file wins even when it has no event: the log is for its Salt output only"""
    LOG = [(0, A + ': Creating...'), (60, A + ': Creation complete after 1m0s [id=1]')]

    def lines(self, timings_text, log_text):
        with tempfile.TemporaryDirectory() as folder:
            timings = write(folder, 'sumaform-timings.jsonl', timings_text)
            log = write(folder, 'sumaform.log', log_text)
            return dr.analyse(timings, log, None, None, 10, 5, False)

    def test_the_creation_of_the_log_is_not_reported(self):
        lines = self.lines('', log_of(self.LOG))
        self.assertEqual(lines, ['No resource operation found.'])

    def test_the_salt_of_the_log_is_kept(self):
        salt = '\n'.join(salt_lines(P, [('install', 120000.0)], 120)) + '\n'
        text = '\n'.join(self.lines('\n', log_of(self.LOG) + salt))
        self.assertTrue(text.startswith('No resource operation found.'))
        self.assertIn('2m0s  install', text)
        self.assertNotIn('created', text)

    def test_without_a_timings_file_the_log_gives_its_times(self):
        with tempfile.TemporaryDirectory() as folder:
            log = write(folder, 'apply.log', log_of(self.LOG))
            text = '\n'.join(dr.analyse(None, log, None, None, 10, 5, False))
        self.assertIn('Resources: 1 created', text)


class TestSalt(unittest.TestCase):
    def salt_report(self):
        prefix = P.replace('terraform_data.provisioning[0]', '') + 'terraform_data.provisioning[0] (remote-exec): '
        host2 = Q + ' (remote-exec): '
        lines = [prefix + '          ID: mgradm_install', prefix + '    Function: cmd.run',
                 prefix + '      Result: True', prefix + '    Duration: 158400.5 ms',
                 prefix + '          ID: cobbler_restart',
                 prefix + '     Comment: Attempt 1: Returned a result of "False", with the following comment:',
                 prefix + '    Duration: 11210.4 ms',
                 prefix + 'Total run time: 169.611 s',
                 host2 + '          ID: refresh_repos', host2 + '    Duration: 3000.0 ms']
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(0) + x for x in lines) + '\n'))
        return apply, dr.salt_section(apply.salt, top=3, hosts=1)

    def test_slowest_states_and_retries(self):
        apply, lines = self.salt_report()
        text = '\n'.join(lines)
        self.assertIn('2 hosts, the slowest 1 shown', text)
        self.assertIn('m.h: 2 states, 2m50s', text)
        self.assertIn('2m38s  mgradm_install', text)
        self.assertIn('11s  cobbler_restart', text)
        self.assertIn('1 more hosts, from 3s to 3s', text)
        self.assertIn('cobbler_restart on m.h (1)', text)

    def test_hosts_are_the_instances_of_the_provisioned_resources(self):
        apply, _ = self.salt_report()
        self.assertEqual(sorted(apply.salt), [('module.m.module.h', '0'), ('module.n.module.h', '0')])

    def salt_apply(self, lines):
        with tempfile.TemporaryDirectory() as folder:
            return load(write(folder, 'apply.log', '\n'.join(stamp(0) + x for x in lines) + '\n'))

    def test_the_instances_of_a_host_with_a_quantity_are_not_mixed_up(self):
        # A module with quantity 2 has provisioning[0] and provisioning[1], and they run at the same time
        p0, p1 = (P.replace('[0]', '[%d]' % i) + ' (remote-exec): ' for i in (0, 1))
        apply = self.salt_apply([p0 + '          ID: state_a', p1 + '          ID: state_b',
                                 p0 + '    Duration: 1000.0 ms', p1 + '    Duration: 2000.0 ms',
                                 p0 + '          ID: state_c', p0 + '    Duration: 500.0 ms'])
        self.assertEqual(sorted(apply.salt), [('module.m.module.h', '0'), ('module.m.module.h', '1')])
        self.assertEqual(apply.salt[('module.m.module.h', '0')]['states'], [(1.0, 'state_a'), (0.5, 'state_c')])
        self.assertEqual(apply.salt[('module.m.module.h', '1')]['states'], [(2.0, 'state_b')])
        text = '\n'.join(dr.salt_section(apply.salt))
        self.assertIn('m.h[0]: 2 states, 2s', text)  # with several instances, the report says which one
        self.assertIn('m.h[1]: 1 states, 2s', text)

    def test_the_index_of_the_instance_is_not_shown_for_a_single_one(self):
        apply, lines = self.salt_report()
        self.assertIn('m.h: 2 states, 2m50s', '\n'.join(lines))
        self.assertNotIn('m.h[0]', '\n'.join(lines))

    def test_the_instances_of_a_module_with_a_key_are_hosts_of_their_own(self):
        x, y = (P.replace('module.m.', 'module.m["%s"].' % key) + ' (remote-exec): ' for key in 'xy')
        apply = self.salt_apply([x + '          ID: one', y + '          ID: two',
                                 x + '    Duration: 1000.0 ms', y + '    Duration: 3000.0 ms'])
        self.assertEqual(len(apply.salt), 2)
        text = '\n'.join(dr.salt_section(apply.salt))
        self.assertIn('m["y"].h: 1 states, 3s', text)
        self.assertIn('m["x"].h: 1 states, 1s', text)


    def test_a_state_of_several_highstates_is_listed_once_with_its_runs(self):
        # A host is prepared by a first highstate, then configured by the real one: the same states run twice
        p0 = P + ' (remote-exec): '
        apply = self.salt_apply([p0 + '          ID: timezone_package', p0 + '    Duration: 2000.0 ms',
                                 p0 + 'Total run time: 2.5 s',
                                 p0 + '          ID: timezone_package', p0 + '    Duration: 3000.0 ms',
                                 p0 + '          ID: other', p0 + '    Duration: 1000.0 ms',
                                 p0 + 'Total run time: 4.5 s'])
        text = '\n'.join(dr.salt_section(apply.salt))
        self.assertIn('m.h: 3 states, 6s, 2 highstates', text)
        self.assertIn('5s  timezone_package (2 runs)', text)
        self.assertIn('1s  other', text)
        self.assertNotIn('1s  other (', text)

    def test_the_time_outside_salt_is_the_provisioning_minus_the_highstates(self):
        p0 = P + ' (remote-exec): '
        lines = [(0, P + ': Creating...'), (0, p0 + '          ID: a'), (0, p0 + '    Duration: 60000.0 ms'),
                 (0, p0 + 'Total run time: 60.0 s'), (100, P + ': Creation complete after 1m40s [id=1]')]
        with tempfile.TemporaryDirectory() as folder:
            apply = load(write(folder, 'apply.log', '\n'.join(stamp(t) + x for t, x in lines) + '\n'))
        text = '\n'.join(dr.report(apply))
        self.assertIn('m.h: 1 states, 1m0s, 1 highstate; provisioning 1m40s, of which 40s outside Salt', text)
        # Without the operation of the provisioning (a log that is cut), the line says no more than it knows
        only_salt = '\n'.join(dr.salt_section(apply.salt))
        self.assertIn('m.h: 1 states, 1m0s, 1 highstate', only_salt)
        self.assertNotIn('outside Salt', only_salt)

    def test_five_states_of_each_host_by_default(self):
        p0 = P + ' (remote-exec): '
        lines = []
        for i in range(8):
            lines += [p0 + '          ID: state_%d' % i, p0 + '    Duration: %d.0 ms' % ((i + 1) * 1000)]
        text = '\n'.join(dr.salt_section(self.salt_apply(lines).salt))
        self.assertEqual(sum(1 for line in text.splitlines() if line.strip().endswith(tuple('state_%d' % i for i in range(8)))), 5)
        self.assertIn('8s  state_7', text)
        self.assertNotIn('state_2', text)
        self.assertEqual(len(dr.salt_section(self.salt_apply(lines).salt, top=8)), 1 + 1 + 8)


class TestHelpersInDetail(unittest.TestCase):
    """Cases found with mutation testing (mutmut) that no test had: the helpers with their limits"""

    def test_format_duration(self):
        for seconds, text in [(0, '0s'), (0.4, '0s'), (1.5, '2s'), (59, '59s'), (60, '1m0s'), (125, '2m5s'),
                              (3599, '59m59s'), (3600, '1h0m0s'), (3661, '1h1m1s'), (7384, '2h3m4s'), (86399, '23h59m59s')]:
            self.assertEqual(dr.format_duration(seconds), text, seconds)

    def test_timestamps_with_a_zone(self):
        utc = dr.parse_timestamp('2026-12-02T10:00:00Z')
        self.assertEqual(dr.parse_timestamp('2026-12-02T10:00:00'), utc)
        self.assertEqual(dr.parse_timestamp('2026-12-02T11:00:00+01:00'), utc)
        self.assertEqual(dr.parse_timestamp('2026-12-02T11:00:00+0100'), utc)
        self.assertEqual(dr.parse_timestamp('2026-12-02T05:30:00-04:30'), utc)
        self.assertEqual(dr.parse_timestamp('2026-12-02T15:30:45+05:30'), utc + 45)
        self.assertEqual(dr.parse_timestamp('2026-12-02T10:00:00.25Z'), utc + 0.25)
        self.assertEqual(dr.parse_timestamp('2026-12-02 10:00:00,5Z'), utc + 0.5)
        self.assertIsNone(dr.parse_timestamp('not a time'))

    def test_verbs(self):
        self.assertEqual(dr.verb(dr.Operation('r', 'Creation')), 'created')
        self.assertEqual(dr.verb(dr.Operation('r', 'Destruction')), 'destroyed')
        self.assertEqual(dr.verb(dr.Operation('r', 'Modifications')), 'modified')
        # What is not known is said as it is, in lower case
        self.assertEqual(dr.verb(dr.Operation('r', 'Replacing')), 'replacing')
        unfinished = dr.Operation('r', 'Creation')
        unfinished.unfinished = True
        self.assertEqual(dr.verb(unfinished), 'creation')
        retried = dr.Operation('r', 'Destroying')
        retried.retried = True
        self.assertEqual(dr.verb(retried), 'destroying')

    def test_short_names(self):
        self.assertEqual(dr.short_name('module.m.module.h.libvirt_domain.domain[0]'), 'm.h.libvirt_domain.domain[0]')
        self.assertEqual(dr.short_name('module.m.module.host.libvirt_volume.volume["opensuse 15.5"]'),
                         'm.libvirt_volume.volume["opensuse 15.5"]')
        # A level that repeats the one before it is dropped, the one with the index is kept
        self.assertEqual(dr.short_name('module.a.module.b.module.b[1].x.y'), 'a.b[1].x.y')
        self.assertEqual(dr.short_name('module.a.module.b[1].module.b.x.y'), 'a.b[1].x.y')
        self.assertEqual(dr.short_name('module.a.module.a.x.y'), 'a.x.y')

    def test_split_address(self):
        split = dr.split_address
        self.assertEqual(split('a.b.c'), ['a', 'b', 'c'])
        self.assertEqual(split('a["x.y"].b'), ['a["x.y"]', 'b'])
        self.assertEqual(split('a["x\\".y"].b'), ['a["x\\".y"]', 'b'])
        self.assertEqual(split('a["x\\\\"].b.c'), ['a["x\\\\"]', 'b', 'c'])
        self.assertEqual(split('a["x]y.z"].b'), ['a["x]y.z"]', 'b'])
        self.assertEqual(split('a[0].b[1].c'), ['a[0]', 'b[1]', 'c'])
        self.assertEqual(split('a[b[c.d]].e'), ['a[b[c.d]]', 'e'])
        # A closing bracket that was not opened does not make the depth negative
        self.assertEqual(split('a].b.c'), ['a]', 'b', 'c'])
        self.assertEqual(split('a[0]].b[1.c'), ['a[0]]', 'b[1.c'])
        self.assertEqual(split(''), [''])

    def test_module_path(self):
        self.assertEqual(dr.module_path('module.m.module.h["a"].x.y'), [('m', ''), ('h', '["a"]')])
        self.assertEqual(dr.module_path('module.m[0].x'), [('m', '[0]')])
        self.assertEqual(dr.module_path('module.m'), [('m', '')])
        self.assertEqual(dr.module_path('module'), [])
        self.assertEqual(dr.module_path('x.y'), [])
        self.assertEqual(dr.module_path('module.m.x.module.n.y'), [('m', '')])
        self.assertEqual(dr.module_path('module.m.libvirt_domain.d (deposed object 1a2b3c4d)'), [('m', '')])

    def test_events_from_timings_skips_blank_lines_only(self):
        folder = tempfile.mkdtemp()
        lines = [{'ts': '2026-12-02T10:00:00Z', 'event': 'start', 'resource': 'a', 'action': 'Creating'},
                 {'ts': '2026-12-02T10:00:05Z', 'event': 'complete', 'resource': 'a', 'action': 'Creation', 'seconds': 5.0}]
        path = write(folder, 't.jsonl', '\n' + json.dumps(lines[0]) + '\n\n  \n' + json.dumps(lines[1]) + '\n\n')
        events = dr.events_from_timings(path)
        self.assertEqual([(e.kind, e.resource, e.action, e.seconds) for e in events],
                         [('start', 'a', 'Creating', None), ('complete', 'a', 'Creation', 5.0)])
        self.assertEqual(events[1].ts - events[0].ts, 5)


class TestSaltLines(unittest.TestCase):
    def new_host(self):
        return {'states': [], 'retries': [], 'totals': [], 'open': False}

    def test_a_state_with_its_duration(self):
        host, current = self.new_host(), {}
        dr.read_salt_line(host, current, 'h', '          ID: install_pkg')
        self.assertTrue(host['open'])
        dr.read_salt_line(host, current, 'h', '    Duration: 1500.5 ms')
        self.assertEqual(host['states'], [(1.5005, 'install_pkg')])

    def test_the_total_in_seconds_and_in_milliseconds(self):
        host = self.new_host()
        dr.read_salt_line(host, {}, 'h', 'Total run time: 12.5 s')
        dr.read_salt_line(host, {}, 'h', 'Total run time: 250 ms')
        self.assertEqual(host['totals'], [12.5, 0.25])
        self.assertFalse(host['open'])

    def test_the_summary_closes_the_highstate_that_a_state_opened(self):
        host, current = self.new_host(), {}
        dr.read_salt_line(host, current, 'h', 'ID: a')
        self.assertIs(host['open'], True)
        dr.read_salt_line(host, current, 'h', 'Total run time: 1 s')
        self.assertIs(host['open'], False)

    def test_a_failed_attempt_is_kept_with_its_state(self):
        host, current = self.new_host(), {}
        dr.read_salt_line(host, current, 'h', 'ID: wait_for_x')
        dr.read_salt_line(host, current, 'h', '    Comment: Attempt 2: Returned a result of "False"')
        self.assertEqual(host['retries'], [('wait_for_x', 'Attempt 2: Returned a result of "False"')])

    def test_lines_without_a_state_are_ignored(self):
        host = self.new_host()
        dr.read_salt_line(host, {}, 'h', '    Duration: 5 ms')
        dr.read_salt_line(host, {}, 'h', '    Comment: Attempt 1: Returned a result of "False"')
        self.assertEqual((host['states'], host['retries'], host['open']), ([], [], False))


class TestOperations(unittest.TestCase):
    @staticmethod
    def event(ts, kind, resource, action, seconds=None):
        return dr.Event(ts, kind, resource, action, seconds)

    def build(self, events):
        apply = dr.Apply()
        dr.build_operations(apply, events)
        return apply

    def test_a_new_apply_is_empty(self):
        apply = dr.Apply()
        self.assertEqual((apply.events, apply.operations, apply.unfinished, apply.retried), ([], [], [], []))
        self.assertIs(apply.has_times, False)
        self.assertIsNone(apply.plan_time)
        self.assertIsNone(apply.last_time)
        host = apply.salt['h']
        self.assertEqual(host, {'states': [], 'retries': [], 'totals': [], 'open': False})
        op = dr.Operation('r', 'Creation')
        self.assertEqual((op.start, op.end, op.seconds, op.done, op.unfinished, op.retried),
                         (None, None, None, False, False, False))

    def test_events_are_paired_and_sorted_by_time(self):
        apply = self.build([self.event(10, 'complete', 'a', 'Creation', 8.0), self.event(2, 'start', 'a', 'Creating')])
        self.assertTrue(apply.has_times)
        self.assertEqual([(o.resource, o.action, o.start, o.end, o.seconds, o.done) for o in apply.operations],
                         [('a', 'Creation', 2, 10, 8.0, True)])
        self.assertEqual(apply.last_time, 10)

    def test_without_times_the_order_of_the_input_is_kept(self):
        apply = self.build([self.event(None, 'start', 'a', 'Creating'), self.event(None, 'start', 'b', 'Creating'),
                            self.event(None, 'complete', 'b', 'Creation', 1.0), self.event(None, 'complete', 'a', 'Creation', 2.0)])
        self.assertFalse(apply.has_times)
        self.assertEqual([o.resource for o in apply.operations], ['b', 'a'])
        self.assertIsNone(apply.last_time)

    def test_one_event_without_a_time_means_no_times_at_all(self):
        apply = self.build([self.event(5, 'start', 'a', 'Creating'), self.event(None, 'start', 'b', 'Creating')])
        self.assertFalse(apply.has_times)
        self.assertIsNone(apply.last_time)
        self.assertEqual([o.end for o in apply.unfinished], [None, None])

    def test_no_events_is_no_times(self):
        apply = self.build([])
        self.assertFalse(apply.has_times)
        self.assertEqual(apply.operations, [])

    def test_what_did_not_end_runs_until_the_last_time(self):
        apply = self.build([self.event(0, 'start', 'a', 'Creating'), self.event(3, 'start', 'b', 'Creating'),
                            self.event(5, 'start', 'c', 'Destroying'), self.event(9, 'start', 'd', 'Creating'),
                            self.event(9, 'complete', 'd', 'Creation', 0.0)])
        self.assertEqual([(o.resource, o.start, o.end, o.unfinished) for o in apply.unfinished],
                         [('a', 0, 9, True), ('b', 3, 9, True), ('c', 5, 9, True)])
        self.assertEqual(apply.last_time, 9)

    def test_the_last_time_of_the_log_counts(self):
        apply = dr.Apply()
        apply.last_time = 50
        dr.build_operations(apply, [self.event(0, 'start', 'a', 'Creating'), self.event(3, 'start', 'b', 'Creating')])
        self.assertEqual(apply.last_time, 50)
        self.assertEqual([o.end for o in apply.unfinished], [50, 50])

    def test_a_resource_that_starts_again_has_a_retried_first_attempt(self):
        apply = self.build([self.event(0, 'start', 'a', 'Creating'), self.event(4, 'start', 'a', 'Creating'),
                            self.event(9, 'complete', 'a', 'Creation', 5.0)])
        self.assertEqual([(o.start, o.end, o.retried, o.done) for o in apply.retried], [(0, 4, True, False)])
        self.assertEqual([(o.start, o.end, o.retried, o.done) for o in apply.operations], [(4, 9, False, True)])
        self.assertEqual(apply.unfinished, [])

    def test_an_end_without_a_start_is_an_operation_without_a_start(self):
        apply = self.build([self.event(7, 'complete', 'a', 'Destruction', 2.0)])
        (op,) = apply.operations
        self.assertEqual((op.resource, op.action, op.start, op.end, op.seconds, op.done), ('a', 'Destruction', None, 7, 2.0, True))

    def test_the_action_of_the_end_is_the_one_kept(self):
        apply = self.build([self.event(0, 'start', 'a', 'Modifying'), self.event(1, 'complete', 'a', 'Modifications', 1.0)])
        self.assertEqual(apply.operations[0].action, 'Modifications')


class TestTimestampsCheck(unittest.TestCase):
    @staticmethod
    def apply_with(*operations):
        apply = dr.Apply()
        apply.operations = list(operations)
        return apply

    @staticmethod
    def op(start, end, seconds):
        o = dr.Operation('r', 'Creation')
        o.start, o.end, o.seconds = start, end, seconds
        return o

    def test_a_difference_of_15_seconds_is_not_off(self):
        off, total = dr.check_timestamps(self.apply_with(self.op(0, 25, 10.0)))
        self.assertEqual((off, total), ([], 1))

    def test_a_difference_over_15_seconds_is_off(self):
        o = self.op(0, 25.5, 10.0)
        off, total = dr.check_timestamps(self.apply_with(o))
        self.assertEqual((off, total), ([(15.5, o)], 1))

    def test_15_percent_of_a_long_operation_is_the_limit(self):
        self.assertEqual(dr.check_timestamps(self.apply_with(self.op(0, 230, 200.0))), ([], 1))
        off, _ = dr.check_timestamps(self.apply_with(self.op(0, 231, 200.0)))
        self.assertEqual(len(off), 1)

    def test_the_biggest_difference_comes_first(self):
        small, big = self.op(0, 100, 50.0), self.op(0, 300, 50.0)
        off, total = dr.check_timestamps(self.apply_with(small, big))
        self.assertEqual([o for _, o in off], [big, small])
        self.assertEqual(total, 2)

    def test_an_operation_without_a_start_an_end_or_seconds_is_not_compared(self):
        none_start, none_end, none_seconds = self.op(None, 99, 1.0), self.op(0, None, 1.0), self.op(0, 99, None)
        self.assertEqual(dr.check_timestamps(self.apply_with(none_start, none_end, none_seconds)), ([], 0))
        # Only one of the three missing is enough, and the others after it are still compared
        compared = self.op(0, 100, 1.0)
        off, total = dr.check_timestamps(self.apply_with(none_seconds, none_end, compared))
        self.assertEqual((len(off), total), (1, 1))


class TestDependencies(unittest.TestCase):
    def test_a_resource_reached_twice_is_found_once_and_the_search_goes_on(self):
        graph = {'a': {'b', 'c'}, 'b': {'d'}, 'c': {'d'}, 'd': {'e'}}
        by_name = {'e': [object()]}
        self.assertEqual(dr.effective_dependencies('a', graph, by_name), {'e'})

    def test_a_dependency_without_operations_is_skipped_over(self):
        graph = {'a': {'b'}, 'b': {'c'}}
        self.assertEqual(dr.effective_dependencies('a', graph, {'b': [], 'c': [1]}), {'c'})
        self.assertEqual(dr.effective_dependencies('a', graph, {'b': [1], 'c': [1]}), {'b'})

    def test_accept_chooses_the_operations_that_count(self):
        graph = {'a': {'b'}, 'b': {'c'}}
        by_name = {'b': [1], 'c': [2]}
        self.assertEqual(dr.effective_dependencies('a', graph, by_name, lambda d: d == 2), {'c'})

    def test_a_cycle_does_not_loop(self):
        graph = {'a': {'b'}, 'b': {'a'}}
        self.assertEqual(dr.effective_dependencies('a', graph, {}), set())

    def test_read_graph_keeps_the_resources_and_not_variables_outputs_or_modules(self):
        folder = tempfile.mkdtemp()
        edges = [('module.m.libvirt_domain.d (expand)', 'module.m.var.x (expand)'),
                 ('module.m.var.x (expand)', 'module.m.libvirt_volume.v (expand)'),
                 ('module.m.libvirt_volume.v (expand)', 'data.x (expand)'),
                 ('module.m.libvirt_volume.v (expand)', 'provider["registry.opentofu.org/x/y"]'),
                 ('module.m.libvirt_volume.v (expand)', 'module.m.local.l (expand)'),
                 ('module.m.local.l (expand)', 'module.m.libvirt_pool.p (expand)'),
                 ('module.m.libvirt_pool.p (expand)', 'module.m (close)'),
                 ('module.m (close)', 'module.m.libvirt_net.n (expand)'),
                 ('module.m.libvirt_net.n (expand)', 'output.o (expand)'),
                 ('output.o (expand)', 'module.m.libvirt_end.e (expand)')]
        text = 'digraph {\n' + ''.join('  "[root] %s" -> "[root] %s"\n' % e for e in edges) + '}\n'
        graph = dr.read_graph(write(folder, 'g.dot', text))
        self.assertEqual(graph['module.m.libvirt_domain.d'], {'module.m.libvirt_volume.v'})
        self.assertEqual(graph['module.m.libvirt_volume.v'], {'module.m.libvirt_pool.p'})
        # Through a module that is closed, and an output
        self.assertEqual(graph['module.m.libvirt_pool.p'], {'module.m.libvirt_net.n'})
        self.assertEqual(graph['module.m.libvirt_net.n'], {'module.m.libvirt_end.e'})
        # Variables, outputs, locals, data sources, providers and modules are not resources
        self.assertEqual(sorted(graph), ['module.m.libvirt_domain.d', 'module.m.libvirt_net.n',
                                         'module.m.libvirt_pool.p', 'module.m.libvirt_volume.v'])

    def test_read_graph_shared_nodes_are_followed_each_time(self):
        folder = tempfile.mkdtemp()
        edges = [('r.a (expand)', 'module.m.var.x (expand)'), ('r.b (expand)', 'module.m.var.x (expand)'),
                 ('module.m.var.x (expand)', 'r.c (expand)')]
        text = ''.join('"[root] %s" -> "[root] %s"\n' % e for e in edges)
        graph = dr.read_graph(write(folder, 'g.dot', text))
        self.assertEqual((graph['r.a'], graph['r.b']), ({'r.c'}, {'r.c'}))


class TestPrerequisitesInDetail(unittest.TestCase):
    @staticmethod
    def op(resource, action, start, retried=False):
        o = dr.Operation(resource, action)
        o.start, o.end, o.done, o.retried = start, start + 5, not retried, retried
        return o

    def test_an_attempt_that_started_at_the_same_time_is_not_earlier(self):
        a = self.op('r.x[0]', 'Creating', 10, retried=True)
        same = self.op('r.x[0]', 'Creation', 10)
        earlier = self.op('r.x[0]', 'Creation', 11)
        p = dr.Prerequisites([a, same, earlier], {})
        self.assertEqual(p.earlier_attempts(same), [])
        self.assertEqual(p.earlier_attempts(earlier), [a])

    def test_what_changes_and_what_builds_are_kept_apart(self):
        modify = self.op('r.x[0]', 'Modifying', 0)
        modified = self.op('r.y[0]', 'Modifications', 0)
        create = self.op('r.z[0]', 'Creation', 0)
        p = dr.Prerequisites([modify, modified, create], {})
        self.assertEqual(sorted(p.modified), ['r.x', 'r.y'])
        self.assertEqual(sorted(p.built), ['r.x', 'r.y', 'r.z'])

    def test_completed_provisionings_are_the_finished_creations_with_a_time(self):
        host = ('module.m.module.h', '0')
        base = 'module.m.module.h.terraform_data.provisioning[0]'
        done = self.op(base, 'Creation', 0)
        done.seconds = 30.0
        not_done = self.op(base, 'Creation', 0)
        not_done.seconds, not_done.done = 40.0, False
        no_time = self.op(base, 'Creation', 0)
        no_time.seconds = None
        destroyed = self.op(base, 'Destruction', 0)
        destroyed.seconds = 50.0
        started = self.op(base, 'Creating', 0)
        started.seconds = 60.0
        self.assertEqual(dr.completed_provisionings(host, [done, not_done, no_time, destroyed, started]), [30.0])


class TestReportChoices(unittest.TestCase):
    def write_run(self, folder):
        write(folder, 't-timings.jsonl', '\n'.join(json.dumps(
            {'ts': '2026-12-02T10:%02d:%02dZ' % (sec // 60, sec % 60), 'event': kind, 'resource': res, 'action': action,
             **({'seconds': seconds} if seconds is not None else {})})
            for sec, kind, res, action, seconds in [
                (0, 'start', A, 'Creating', None), (44, 'complete', A, 'Creation', 44.0),
                (0, 'start', B, 'Creating', None), (5, 'complete', B, 'Creation', 5.0)]) + '\n')
        return os.path.join(folder, 't-timings.jsonl')

    def test_full_names_and_short_names(self):
        path = self.write_run(tempfile.mkdtemp())
        short = '\n'.join(dr.analyse(path, None, None, None, 10, 5, False))
        full = '\n'.join(dr.analyse(path, None, None, None, 10, 5, True))
        self.assertIn('m.h.libvirt_domain.domain[0]', short)
        self.assertNotIn('module.m.module.h.libvirt_domain.domain[0]', short)
        self.assertIn('module.m.module.h.libvirt_domain.domain[0]', full)

    def test_top_limits_the_longest_operations(self):
        path = self.write_run(tempfile.mkdtemp())
        one = '\n'.join(dr.analyse(path, None, None, None, 1, 5, False))
        two = '\n'.join(dr.analyse(path, None, None, None, 2, 5, False))
        self.assertIn('libvirt_domain.domain[0]', one)
        self.assertNotIn('libvirt_volume.main_disk[0]', one)
        self.assertIn('libvirt_volume.main_disk[0]', two)

    def test_the_note_about_the_graph_is_the_second_line(self):
        folder = tempfile.mkdtemp()
        path = self.write_run(folder)
        bad = write(folder, 'bad.dot', 'x')
        os.remove(bad)
        lines = dr.analyse(path, None, os.path.join(folder, 'missing.dot'), None, 10, 5, False)
        self.assertIn('graph', lines[1].lower())
        self.assertNotIn('graph', lines[0].lower())


def mk(resource, start, end, action='Creation', seconds=None, **flags):
    o = dr.Operation(resource, action)
    o.start, o.end, o.seconds = start, end, seconds
    o.done = flags.pop('done', end is not None and not flags)
    for key, value in flags.items():
        setattr(o, key, value)
    return o


class TestSections(unittest.TestCase):
    def test_notes_say_one_or_many(self):
        for count, plural, are in [(1, '', 'it is'), (2, 's', 'they are')]:
            apply = dr.Apply()
            apply.unfinished = [mk('u%d' % i, 0, None, done=False) for i in range(count)]
            apply.retried = [mk('r%d' % i, 0, 1, done=False) for i in range(count)]
            partial, note = dr.input_notes(apply, [])
            self.assertIn('PARTIAL: %d operation%s started' % (count, plural), partial)
            self.assertIn('%s counted as running' % are, partial)
            self.assertIn('NOTE: %d attempt%s of a resource did not finish' % (count, plural), note)
            self.assertIn('%s listed below' % are, note)
        apply = dr.Apply()
        apply.has_times = True
        self.assertEqual(dr.input_notes(apply, [mk('a', None, 5)]),
                         ['  NOTE: 1 operation has an end and no start in the input (it begins in the middle of the apply): '
                          'listed with the durations, left out of the operations in flight'])
        self.assertIn('2 operations have an end', dr.input_notes(apply, [mk('a', None, 5), mk('b', None, 6)])[0])
        # Without times the start is not known for any operation: nothing to say
        apply.has_times = False
        self.assertEqual(dr.input_notes(apply, [mk('a', None, 5)]), [])

    def test_attempts_are_cut_at_top(self):
        attempts = [mk('a%d' % i, 0, 10 + i, done=False) for i in range(3)]
        self.assertEqual(len(dr.attempts_section('T', attempts, True, 3, 'short')), 4)
        lines = dr.attempts_section('T', attempts, True, 2, 'short')
        self.assertEqual(lines[0], 'T')
        self.assertEqual(lines[-1], '  ... and 1 more')
        self.assertEqual(lines[1].split()[0], '10s')
        self.assertEqual(dr.attempts_section('T', attempts, True, 1, 'short')[-1], '  ... and 2 more')

    def test_attempts_without_known_times_have_a_question_mark(self):
        self.assertEqual(dr.attempts_section('T', [mk('a', 0, 10, done=False)], False, 5, 'short')[1].split()[0], '?')
        self.assertEqual(dr.attempts_section('T', [mk('a', None, 10, done=False)], True, 5, 'short')[1].split()[0], '?')
        self.assertEqual(dr.attempts_section('T', [mk('a', 0, 10, done=False)], True, 5, 'short')[1].split()[0], '10s')

    def test_parallelism(self):
        ops = [mk('a', 0, 10), mk('b', 0, 5)]
        self.assertEqual(dr.parallelism_section(ops, 0, 10, 2),
                         ['Operations in flight:', '  at most 2 at the same time',
                          '  the limit of 2 was reached 50% of the time'])
        lines = dr.parallelism_section(ops, 0, 10, None)
        self.assertEqual(lines[2], '  the limit of 10 (default of tofu, use --parallelism to change it) was reached 0% of the time')
        self.assertEqual(dr.parallelism_section(ops, 0, 10, 1)[2], '  the limit of 1 was reached 100% of the time')

    def test_parallelism_counts_the_operations_that_have_no_length_or_no_start(self):
        # A fast resource has a slot of its own if there is one free; one that starts before the input does not count
        ops = [mk('a', 0, 10), mk('b', 3, 3), mk('c', None, 8)]
        self.assertEqual(dr.parallelism_section(ops, 0, 10, 5)[1], '  at most 2 at the same time')
        self.assertEqual(dr.parallelism_section(ops, 0, 10, 1)[1], '  at most 1 at the same time')
        self.assertEqual(dr.parallelism_section([mk('a', 5, 5)], 5, 5, 3)[1:], ['  at most 1 at the same time',
                                                                                  '  the limit of 3 was reached 0% of the time'])
        # Two that start and end together, one after the other
        self.assertEqual(dr.parallelism_section([mk('a', 0, 4), mk('b', 0, 4), mk('c', 0, 4)], 0, 4, 9)[1],
                         '  at most 3 at the same time')

    def test_the_critical_path_follows_what_ended_right_before(self):
        ops = [mk('a', 0, 10), mk('b', 10, 20), mk('c', 20, 35), mk('z', 0, 3)]
        lines = dr.critical_path_section(ops, None, 3.0)
        self.assertEqual([l.split()[-1] for l in lines[1:]], ['a', 'b', 'c'])
        self.assertEqual(lines[1], '     0s -   10s       10s  created    a')
        self.assertEqual(lines[3], '    20s -   35s       15s  created    c')

    def test_the_tolerance_of_the_critical_path(self):
        # b started 3 s before a ended: with a tolerance of 3 it still follows a, with 2.9 it does not
        ops = [mk('a', 0, 10), mk('b', 7, 20)]
        self.assertEqual(len(dr.critical_path_section(ops, None, 3.0)), 3)
        self.assertEqual(len(dr.critical_path_section(ops, None, 2.9)), 2)

    def test_a_wait_before_an_operation_is_told_over_the_tolerance_only(self):
        ops = [mk('a', 0, 10), mk('b', 13, 20)]
        self.assertNotIn('started', dr.critical_path_section(ops, None, 3.0)[2])
        self.assertIn('(started 3s after the previous one ended)', dr.critical_path_section(ops, None, 2.9)[2])

    def test_the_path_stops_when_nothing_ended_around_the_start(self):
        # Without a graph: a gap of 10 times the tolerance or less is still taken for a wait for a slot
        self.assertEqual(len(dr.critical_path_section([mk('a', 0, 10), mk('b', 40, 50)], None, 3.0)), 3)
        self.assertEqual(len(dr.critical_path_section([mk('a', 0, 10), mk('b', 40.5, 50)], None, 3.0)), 2)

    def test_what_did_not_finish_is_marked_in_the_path(self):
        ops = [mk('a', 0, 10, done=False, unfinished=True), mk('b', 0, 4)]
        self.assertTrue(dr.critical_path_section(ops, None, 3.0)[-1].endswith('(not finished)'))
        ops = [mk('a', 0, 10, done=False, retried=True), mk('b', 0, 4)]
        self.assertTrue(dr.critical_path_section(ops, None, 3.0)[-1].endswith('(not finished: started again)'))

    def test_the_path_of_an_operation_without_start_has_its_end_as_base(self):
        lines = dr.critical_path_section([mk('a', None, 10, seconds=4.0)], None, 3.0)
        self.assertEqual(lines[1], '     0s -    0s        0s  created    a')

    def test_waits_for_a_free_slot(self):
        graph = {'b': {'a'}, 'c': {'a'}, 'd': {'a'}}
        ops = [mk('a', 0, 10), mk('b', 11, 20), mk('c', 15, 20), mk('d', 21, 30)]
        lines = dr.queue_section(ops, graph, 10, 'short')
        self.assertIn('- 2 resources, the longest:', lines[0])
        # Not over 1 s (b waits exactly 1 s) is not a wait; the longest is first
        self.assertEqual([l.split()[0] for l in lines[1:-1]], ['11s', '5s'])
        self.assertEqual(lines[-1], '  median 11s, longest 11s')

    def test_a_wait_of_one_second_is_none(self):
        self.assertEqual(dr.queue_section([mk('a', 0, 10), mk('b', 11, 20)], {'b': {'a'}}, 10, 'short'),
                         ['Waits after the dependencies were done: none over 1 s'])

    def test_waits_are_cut_at_top_and_have_a_median(self):
        graph = {n: {'a'} for n in 'bcde'}
        ops = [mk('a', 0, 10), mk('b', 12, 20), mk('c', 14, 20), mk('d', 20, 30), mk('e', 40, 50)]
        lines = dr.queue_section(ops, graph, 2, 'short')
        self.assertEqual([l.split()[0] for l in lines[1:-1]], ['30s', '10s'])
        self.assertEqual(lines[-1], '  median 10s, longest 30s')

    def test_a_dependency_that_ends_within_the_tolerance_after_the_start_counts(self):
        graph = {'b': {'a'}}
        ops = [mk('a', 0, 12), mk('b', 9, 20)]
        self.assertEqual(dr.queue_section(ops, graph, 5, 'short', 3.0),
                         ['Waits after the dependencies were done: none over 1 s'])
        # With a tolerance of 2 it is not a dependency that was done: b waited from the start of the apply
        self.assertIn('9s', dr.queue_section(ops, graph, 5, 'short', 2.0)[1])

    def test_an_operation_that_started_before_the_input_is_not_a_wait(self):
        ops = [mk('a', 0, 10), mk('b', None, 20)]
        self.assertEqual(dr.queue_section(ops, {'b': {'a'}}, 5, 'short'),
                         ['Waits after the dependencies were done: none over 1 s'])


class TestReportWarnings(unittest.TestCase):
    def apply_with(self, *durations):
        apply = dr.Apply()
        apply.has_times = True
        apply.operations = [mk('r%d' % i, 0, end, seconds=seconds) for i, (end, seconds) in enumerate(durations)]
        return apply

    def warnings(self, apply):
        return [l for l in dr.report(apply) if 'WARNING' in l]

    def test_three_operations_off_are_a_warning(self):
        self.assertEqual(len(self.warnings(self.apply_with((30, 1.0), (30, 1.0), (30, 1.0)))), 1)
        self.assertEqual(self.warnings(self.apply_with((30, 1.0), (30, 1.0), (1, 1.0))), [])

    def test_one_operation_off_by_over_a_minute_is_a_warning(self):
        self.assertEqual(self.warnings(self.apply_with((60, 0.0))), [])
        self.assertEqual(len(self.warnings(self.apply_with((60.5, 0.0)))), 1)
        line = self.warnings(self.apply_with((300, 0.0), (80, 0.0)))[0]
        self.assertIn('the times of 2 of 2 resources differ', line)
        self.assertIn('up to 5m0s (r0)', line)
        self.assertIn('r0', self.warnings(self.apply_with((300, 0.0), (80, 0.0)))[0])

    def test_the_largest_difference_is_the_one_named(self):
        self.assertIn('up to 5m0s (r1)', self.warnings(self.apply_with((80, 0.0), (300, 0.0)))[0])

    def test_the_line_from_the_plan_to_the_end(self):
        apply = self.apply_with((10, 10.0))
        apply.plan_time, apply.done_time = 100.0, 190.0
        self.assertIn('  From the plan to "Apply complete": 1m30s', dr.report(apply))
        apply.plan_time = None
        self.assertFalse([l for l in dr.report(apply) if 'From the plan' in l])
        apply.plan_time, apply.done_time = 100.0, None
        self.assertFalse([l for l in dr.report(apply) if 'From the plan' in l])

    def test_the_first_lines(self):
        lines = dr.report(self.apply_with((10, 10.0), (20, 20.0)))
        self.assertEqual(lines[:3], ['Apply report', '  Resources: 2 created', '  First resource start to last resource end: 20s'])

    def test_without_times_there_is_no_timeline(self):
        apply = self.apply_with((10, 10.0))
        apply.has_times = False
        lines = dr.report(apply)
        self.assertIn('  No timestamps in the input: only the durations reported by terraform are available', lines)
        self.assertFalse([l for l in lines if 'Operations in flight' in l])

    def test_slowest_resources_are_cut_at_top_and_unfinished_titles(self):
        apply = self.apply_with((10, 10.0), (20, 20.0), (30, 30.0))
        lines = dr.report(apply, top=2)
        slow = lines[lines.index('Slowest resources (duration reported by terraform):') + 1:][:3]
        self.assertEqual([l.split()[0] for l in slow[:2]], ['30s', '20s'])
        self.assertEqual(slow[2], '')
        apply.unfinished = [mk('u', 5, 30, done=False, unfinished=True)]
        self.assertIn('Not finished (no end in the input, time until its last line):', dr.report(apply))
        apply.has_times = False
        self.assertIn('Not finished (no end in the input):', dr.report(apply))
        apply.retried = [mk('t', 5, 8, done=False, retried=True)]
        self.assertTrue([l for l in dr.report(apply) if l.startswith('Retried attempts')])
        self.assertIn('  Resources: 3 created, 1 not finished, 1 retried', dr.report(apply))

    def test_the_resources_are_counted_by_what_was_done(self):
        apply = dr.Apply()
        apply.has_times = True
        apply.operations = [mk('a', 0, 1, 'Creation', 1.0), mk('b', 0, 1, 'Destruction', 1.0),
                            mk('c', 0, 1, 'Modifications', 1.0), mk('d', 0, 1, 'Replacing', 1.0)]
        self.assertEqual(dr.report(apply)[1], '  Resources: 1 created, 1 destroyed, 1 modified, 1 replacing')


class TestCommandLine(unittest.TestCase):
    def run_main(self, argv):
        calls = []
        out = io.StringIO()

        def analyse(*args):
            calls.append(('analyse',) + args)
            return ['report']

        def report_folder(*args):
            calls.append(('folder',) + args)
            return 7

        original = dr.analyse, dr.report_folder
        dr.analyse, dr.report_folder = analyse, report_folder
        try:
            with contextlib.redirect_stdout(out):
                code = dr.main(argv)
        finally:
            dr.analyse, dr.report_folder = original
        return code, calls, out.getvalue()

    def test_every_option_reaches_the_report(self):
        code, calls, out = self.run_main(['--timings', 't', '--log', 'l', '--graph', 'g', '--parallelism', '4', '--top', '3',
                                          '--hosts', '2', '--states', '1', '--full-names'])
        self.assertEqual((code, calls, out), (0, [('analyse', 't', 'l', 'g', 4, 3, 2, True, 1)], 'report\n'))

    def test_the_defaults(self):
        self.assertEqual(self.run_main(['--log', 'l'])[1], [('analyse', None, 'l', None, None, 10, 5, False, 5)])
        self.assertEqual(self.run_main(['--timings', 't'])[1], [('analyse', 't', None, None, None, 10, 5, False, 5)])

    def test_the_folder_reaches_its_report_and_its_status_is_the_exit_code(self):
        code, calls, _ = self.run_main(['--folder', 'f', '--parallelism', '4', '--top', '3', '--hosts', '2', '--states', '1',
                                        '--full-names'])
        self.assertEqual((code, calls), (7, [('folder', 'f', 4, 3, 2, True, 1)]))

    def test_a_folder_does_not_go_with_a_file(self):
        for other in (['--timings', 't'], ['--log', 'l'], ['--graph', 'g']):
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as raised:
                self.run_main(['--folder', 'f'] + other)
            self.assertEqual(raised.exception.code, 2)
            self.assertIn('--folder cannot be used with --timings, --log or --graph', err.getvalue())

    def test_something_to_read_is_needed(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as raised:
            self.run_main([])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn('give --timings, --log or --folder', err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_main(['--graph', 'g'])

    def test_the_folder_report_passes_the_options_on(self):
        folder = tempfile.mkdtemp()
        write(folder, 'x-timings.jsonl', '')
        write(folder, 'x.log', '')
        write(folder, 'x-graph.dot', '')
        calls = []
        original = dr.analyse
        dr.analyse = lambda *args: calls.append(args) or ['line']
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(dr.report_folder(folder, 4, 3, 2, True, 1), 0)
        finally:
            dr.analyse = original
        base = os.path.join(folder, 'x')
        self.assertEqual(calls, [(base + '-timings.jsonl', base + '.log', base + '-graph.dot', 4, 3, 2, True, 1)])


# What `graph` prints for the same configuration (a count of 2 on a resource, a module with for_each, a data source), by
# the program: Terraform 1.17.3 by default (the simplified graph), OpenTofu 1.13.11 (also what 1.10.7 prints, and what
# Terraform prints with -type=plan)
SIMPLIFIED_GRAPH = 'digraph G {\n  rankdir = "RL";\n  node [shape = rect, fontname = "sans-serif"];\n  "data.terraform_remote_state.x" [label="data.terraform_remote_state.x"];\n  "terraform_data.first" [label="terraform_data.first"];\n  "terraform_data.late" [label="terraform_data.late"];\n  subgraph "cluster_module.m" {\n    label = "module.m"\n    fontname = "sans-serif"\n    "module.m.terraform_data.a" [label="terraform_data.a"];\n    "module.m.terraform_data.b" [label="terraform_data.b"];\n  }\n  "terraform_data.late" -> "module.m.terraform_data.b";\n  "module.m.terraform_data.a" -> "terraform_data.first";\n  "module.m.terraform_data.b" -> "module.m.terraform_data.a";\n}\n'
OPENTOFU_GRAPH = 'digraph {\n  compound = "true"\n  newrank = "true"\n  subgraph "root" {\n    "[root] data.terraform_remote_state.x (expand)" [label = "data.terraform_remote_state.x", shape = "box"]\n    "[root] module.m.terraform_data.a (expand)" [label = "module.m.terraform_data.a", shape = "box"]\n    "[root] module.m.terraform_data.b (expand)" [label = "module.m.terraform_data.b", shape = "box"]\n    "[root] provider[\\"terraform.io/builtin/terraform\\"]" [label = "provider[\\"terraform.io/builtin/terraform\\"]", shape = "diamond"]\n    "[root] terraform_data.first (expand)" [label = "terraform_data.first", shape = "box"]\n    "[root] terraform_data.late (expand)" [label = "terraform_data.late", shape = "box"]\n    "[root] var.names" [label = "var.names", shape = "note"]\n    "[root] data.terraform_remote_state.x (expand)" -> "[root] provider[\\"terraform.io/builtin/terraform\\"]"\n    "[root] module.m (close)" -> "[root] module.m.output.id (expand)"\n    "[root] module.m (expand)" -> "[root] var.names (expand, reference)"\n    "[root] module.m.output.id (expand)" -> "[root] module.m.terraform_data.b (expand)"\n    "[root] module.m.terraform_data.a (expand)" -> "[root] module.m.var.seed (expand, reference)"\n    "[root] module.m.terraform_data.b (expand)" -> "[root] module.m.terraform_data.a (expand)"\n    "[root] module.m.var.seed (expand, input)" -> "[root] module.m (expand)"\n    "[root] module.m.var.seed (expand, input)" -> "[root] terraform_data.first (expand)"\n    "[root] module.m.var.seed (expand, reference)" -> "[root] module.m.var.seed (expand, input)"\n    "[root] provider[\\"terraform.io/builtin/terraform\\"] (close)" -> "[root] data.terraform_remote_state.x (expand)"\n    "[root] provider[\\"terraform.io/builtin/terraform\\"] (close)" -> "[root] terraform_data.late (expand)"\n    "[root] root" -> "[root] module.m (close)"\n    "[root] root" -> "[root] provider[\\"terraform.io/builtin/terraform\\"] (close)"\n    "[root] terraform_data.first (expand)" -> "[root] provider[\\"terraform.io/builtin/terraform\\"]"\n    "[root] terraform_data.late (expand)" -> "[root] module.m.output.id (expand)"\n    "[root] var.names (expand, reference)" -> "[root] var.names"\n  }\n}\n\n'
TERRAFORM_PLAN_GRAPH = 'digraph {\n  compound = "true"\n  newrank = "true"\n  subgraph "root" {\n    "[root] data.terraform_remote_state.x (expand)" [label = "data.terraform_remote_state.x", shape = "box"]\n    "[root] module.m.terraform_data.a (expand)" [label = "module.m.terraform_data.a", shape = "box"]\n    "[root] module.m.terraform_data.b (expand)" [label = "module.m.terraform_data.b", shape = "box"]\n    "[root] provider[\\"terraform.io/builtin/terraform\\"]" [label = "provider[\\"terraform.io/builtin/terraform\\"]", shape = "diamond"]\n    "[root] terraform_data.first (expand)" [label = "terraform_data.first", shape = "box"]\n    "[root] terraform_data.late (expand)" [label = "terraform_data.late", shape = "box"]\n    "[root] var.names" [label = "var.names", shape = "note"]\n    "[root] data.terraform_remote_state.x (expand)" -> "[root] provider[\\"terraform.io/builtin/terraform\\"]"\n    "[root] module.m (close)" -> "[root] module.m.output.id (expand)"\n    "[root] module.m (expand)" -> "[root] var.names"\n    "[root] module.m.output.id (expand)" -> "[root] module.m.terraform_data.b (expand)"\n    "[root] module.m.terraform_data.a (expand)" -> "[root] module.m.var.seed (expand)"\n    "[root] module.m.terraform_data.b (expand)" -> "[root] module.m.terraform_data.a (expand)"\n    "[root] module.m.var.seed (expand)" -> "[root] module.m (expand)"\n    "[root] module.m.var.seed (expand)" -> "[root] terraform_data.first (expand)"\n    "[root] provider[\\"terraform.io/builtin/terraform\\"] (close)" -> "[root] data.terraform_remote_state.x (expand)"\n    "[root] provider[\\"terraform.io/builtin/terraform\\"] (close)" -> "[root] terraform_data.late (expand)"\n    "[root] root" -> "[root] module.m (close)"\n    "[root] root" -> "[root] provider[\\"terraform.io/builtin/terraform\\"] (close)"\n    "[root] terraform_data.first (expand)" -> "[root] provider[\\"terraform.io/builtin/terraform\\"]"\n    "[root] terraform_data.late (expand)" -> "[root] module.m.output.id (expand)"\n  }\n}\n'
# (A resource with no dependency has no key in the simplified graph, and an empty set in the other: not told apart here)
GRAPH_DEPENDENCIES = {'module.m.terraform_data.a': {'terraform_data.first'},
                      'module.m.terraform_data.b': {'module.m.terraform_data.a'},
                      'terraform_data.late': {'module.m.terraform_data.b'}}


class TestGraphFormats(unittest.TestCase):
    def read(self, text, name='g.dot'):
        return {k: v for k, v in dr.read_graph(write(tempfile.mkdtemp(), name, text)).items() if v}

    def test_every_format_gives_the_same_dependencies(self):
        for text in (SIMPLIFIED_GRAPH, OPENTOFU_GRAPH, TERRAFORM_PLAN_GRAPH):
            self.assertEqual(self.read(text), GRAPH_DEPENDENCIES)

    def test_the_simplified_graph_compressed(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'g.dot.gz')
        with gzip.open(path, 'wt') as f:
            f.write(SIMPLIFIED_GRAPH)
        self.assertEqual({k: v for k, v in dr.read_graph(path).items() if v}, GRAPH_DEPENDENCIES)

    def test_the_simplified_graph_is_not_taken_for_the_other_when_it_has_one_root_node(self):
        # A node called "[root] x" makes the graph the other format: every node of the file must be known by its suffix
        text = '"[root] a.b (expand)" -> "[root] c.d (expand)"\n'
        self.assertEqual(self.read(text), {'a.b': {'c.d'}})
        self.assertEqual(self.read('"a.b" -> "c.d";\n'), {'a.b': {'c.d'}})

    def test_the_simplified_graph_leaves_out_what_is_not_a_resource(self):
        text = '"a.b" -> "var.x";\n"a.b" -> "local.y";\n"a.b" -> "module.m";\n"a.b" -> "output.o";\n"a.b" -> "c.d";\n'
        self.assertEqual(self.read(text), {'a.b': {'c.d'}})

    def test_a_graph_without_edges_is_empty(self):
        self.assertEqual(self.read('digraph {\n}\n'), {})
        self.assertIsNone(dr.load_graph(write(tempfile.mkdtemp(), 'g.dot', 'digraph {\n}\n'))[0])

    def test_the_report_uses_the_simplified_graph(self):
        folder = tempfile.mkdtemp()
        graph = write(folder, 'g.dot', SIMPLIFIED_GRAPH)
        first, late = 'terraform_data.first[0]', 'terraform_data.late'
        a, b = 'module.m["a"].terraform_data.a', 'module.m["a"].terraform_data.b[0]'
        events = [(0, 'start', first, 'Creating', None), (1, 'complete', first, 'Creation', 1.0),
                  (1, 'start', a, 'Creating', None), (2, 'complete', a, 'Creation', 1.0),
                  (2, 'start', b, 'Creating', None), (4, 'complete', b, 'Creation', 2.0),
                  (4, 'start', late, 'Creating', None), (9, 'complete', late, 'Creation', 5.0)]
        timings = write(folder, 't-timings.jsonl', '\n'.join(json.dumps(
            {'ts': '2026-12-02T10:00:%02dZ' % sec, 'event': kind, 'resource': res, 'action': action,
             **({'seconds': seconds} if seconds is not None else {})}) for sec, kind, res, action, seconds in events) + '\n')
        text = '\n'.join(dr.analyse(timings, None, graph, None, 10, 5, True))
        self.assertIn('Critical path (each one starts after its latest dependency (from the graph)):', text)
        self.assertNotIn('could not be read', text)
        path = text[text.index('Critical path'):]
        self.assertLess(path.index(first), path.index(a))
        self.assertLess(path.index(a), path.index(b))
        self.assertLess(path.index(b), path.index(late))


if __name__ == '__main__':
    unittest.main()
