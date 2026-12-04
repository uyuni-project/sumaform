#!/usr/bin/env python3
"""Report where the time of a `tofu apply` (or `terraform apply`) went.

Inputs (at least one of --timings and --log):
  --timings FILE  the file written by `terracumber-cli --timings-file`: one JSON object per line, with the time at
                  which the start and the end of the operation on each resource were received
  --log FILE      the output of the apply with a timestamp in front of each line, like the console of Jenkins
                  ("[2026-12-02T20:12:13.316Z] ...") or the one of an `awk strftime` pipe
  --graph FILE    the output of `tofu graph` of the same configuration (optional), plain or compressed with gzip. With
                  it, the report tells apart what a resource waited for its dependencies from what it waited for a free
                  slot of --parallelism. A graph that cannot be read is a note, and the report goes on without it
  --folder DIR    the folder of a build: a report for each <name>-timings.jsonl, with <name>.log (Salt output) and
                  <name>-graph.dot.gz or <name>-graph.dot (the graph) next to it, when they are there
  --parallelism N the limit given to `tofu apply` (optional, 10 is the default of tofu)

It reads the Salt output printed by the provisioning of the hosts (if --log is given), to point at the slowest states
and at the retries.

Works with the python3 of SLES 15 (3.6), no module to install.
"""
import argparse
import calendar
import glob
import gzip
import json
import os
import re
import sys
import zlib
from collections import Counter, defaultdict

ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')
TS_RE = re.compile(r'^\[?(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:[.,](\d+))?(Z|[+-]\d\d:?\d\d)?\]? ?(.*)$')
# The index of an instance is a number or a quoted string, and the string can have a ], dots, spaces, escaped quotes:
# volumes["opensuse 15"], m["a]b"]. The alternatives do not overlap: a line that is not an event is rejected fast
INDEX = r'\[(?:[0-9]+|"(?:[^"\\]|\\.)*")\]'
# The address of a resource has no space, except in the index
ADDRESS = r'(?:[^\s\[]|' + INDEX + r')+'
# A replacement with create_before_destroy destroys the old object after the new one exists, at the same address:
# "<address> (deposed object 1a2b3c4d): Destroying... [id=...]". It is part of the name of the operation, so that the
# two are not taken for one; for the dependencies it is the resource of the address (see graph_name).
DEPOSED = r'(?: \(deposed object [0-9a-zA-Z]+\))?'
DEPOSED_RE = re.compile(r' \(deposed object [0-9a-zA-Z]+\)$')
# Creating... has no id. Modifying... and Destroying... print the one of the resource, or else its name or its tag Name
# (format.ObjectValueIDOrName of terraform and opentofu): "Modifying... [id=abc]", "[name=abc]", "[tags.Name=abc]"
START_RE = re.compile(r'^(?P<resource>' + ADDRESS + DEPOSED + r'): (?P<action>Creating|Destroying|Modifying)\.\.\.'
                      r'(?: \[[\w.]+=.*\])?$')
COMPLETE_RE = re.compile(r'^(?P<resource>' + ADDRESS + DEPOSED + r'): '
                         r'(?P<action>Creation|Destruction|Modifications) complete after (?P<duration>\S+)')
DURATION_PART_RE = re.compile(r'(\d+(?:\.\d+)?)(ms|h|m|s)')
UNIT_SECONDS = {'h': 3600.0, 'm': 60.0, 's': 1.0, 'ms': 0.001}
INDEX_RE = re.compile(INDEX)
# The index is not there when the resource has no count (the backends feilong and ssh): the host has an empty index
PROVISIONER_RE = re.compile(r'^(?P<resource>(?:[^\s\[]|' + INDEX + r')+?)\.terraform_data\.(?:provisioning|'
                            r'host_salt_configuration|standalone_provisioning)(?:\[(?P<index>\d+)\])? '
                            r'\((?:remote|local)-exec\): ?(?P<text>.*)$')
DEFAULT_TOLERANCE = 3.0
PAST = {'Creating': 'created', 'Creation': 'created', 'Destroying': 'destroyed', 'Destruction': 'destroyed',
        'Modifying': 'modified', 'Modifications': 'modified'}


def graph_name(resource):
    """The name of the resource in the graph of dependencies: without the index and the deposed object"""
    return INDEX_RE.sub('', DEPOSED_RE.sub('', resource))


def verb(operation):
    """What was done: created, destroyed, modified; creating, destroying... for what did not finish"""
    if operation.unfinished or operation.retried:
        return operation.action.lower()
    return PAST.get(operation.action, operation.action.lower())


def short_name(address):
    """Shorten a resource address: drop "module." and the repeated or empty levels"""
    parts = []
    for part in split_address(address):  # the dots inside the brackets of a key are not separators
        if part in ('module', 'host'):
            continue
        if parts and INDEX_RE.sub('', parts[-1]) == INDEX_RE.sub('', part):
            parts[-1] = part if '[' in part else parts[-1]
            continue
        parts.append(part)
    return '.'.join(parts)


def name(address, names):
    """The address to show: the whole one with --full-names"""
    return address if names == 'full' else short_name(address)


def parse_duration(text):
    """Convert a duration printed by terraform ("1h2m3s", "5m37s", "44s", "120ms") to seconds"""
    return sum(float(value) * UNIT_SECONDS[unit] for value, unit in DURATION_PART_RE.findall(text))


def format_duration(seconds):
    """Format a number of seconds like terraform does: "5m37s", "44s" """
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return '%dh%dm%ds' % (hours, minutes, secs)
    if minutes:
        return '%dm%ds' % (minutes, secs)
    return '%ds' % secs


def parse_timestamp(text):
    """Return the seconds since the epoch of an ISO 8601 timestamp, or None"""
    m = TS_RE.match(text)
    if not m:
        return None
    return _epoch(m)


def _epoch(m):
    year, month, day, hour, minute, second = (int(x) for x in m.groups()[:6])
    fraction = float('0.' + m.group(7)) if m.group(7) else 0.0
    offset = 0
    zone = m.group(8)
    if zone and zone != 'Z':
        sign = 1 if zone[0] == '+' else -1
        digits = zone[1:].replace(':', '')
        offset = sign * (int(digits[:2]) * 3600 + int(digits[2:]) * 60)
    return calendar.timegm((year, month, day, hour, minute, second)) + fraction - offset


class Event:
    """The start or the end of the operation on a resource"""
    def __init__(self, ts, kind, resource, action, seconds=None):
        self.ts = ts
        self.kind = kind
        self.resource = resource
        self.action = action
        self.seconds = seconds


class Operation:
    """The operation on a resource: when it started, ended and the time terraform reported"""
    def __init__(self, resource, action):
        self.resource = resource
        self.action = action
        self.start = None
        self.end = None
        self.seconds = None  # reported by terraform
        self.done = False  # the end was seen, with or without a time
        self.unfinished = False  # started, and the input has no end for it: the apply failed or was interrupted
        self.retried = False  # started, and started again before it ended: an attempt that failed, then a retry


class Apply:
    """What the report knows about an apply"""
    def __init__(self):
        self.events = []
        self.operations = []
        self.has_times = False
        # states: (seconds, id), totals: the "Total run time" of each highstate, open: states after the last of them
        self.salt = defaultdict(lambda: {'states': [], 'retries': [], 'totals': [], 'open': False})
        self.plan_time = None
        self.done_time = None
        self.last_time = None  # the time of the last line of the input
        self.unfinished = []  # the operations that started and have no end, with their end set to last_time
        self.retried = []  # the attempts that started again before they ended, with their end set to the new start


def events_from_timings(path):
    events = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            e = json.loads(line)
            events.append(Event(parse_timestamp(e['ts']), e['event'], e['resource'], e['action'], e.get('seconds')))
    return events


def read_log(path, apply):
    """Read the events and the Salt states from a log. Return the events."""
    events = []
    current = {}
    with open(path, errors='replace') as f:
        for raw in f:
            text = ANSI_RE.sub('', raw.rstrip('\r\n'))
            m = TS_RE.match(text)
            ts = _epoch(m) if m else None
            if ts is not None and (apply.last_time is None or ts > apply.last_time):
                apply.last_time = ts
            rest = m.group(9) if m else text
            started = START_RE.match(rest)
            done = COMPLETE_RE.match(rest)
            if started:
                events.append(Event(ts, 'start', started.group('resource'), started.group('action')))
            elif done:
                events.append(Event(ts, 'complete', done.group('resource'), done.group('action'),
                                    parse_duration(done.group('duration'))))
            elif rest.startswith('Plan:'):
                apply.plan_time = ts
            elif rest.startswith('Apply complete'):
                apply.done_time = ts
            prov = PROVISIONER_RE.match(rest)
            if prov:
                # A host is an instance of the provisioning of a module instance: with a quantity of 2, the output of
                # provisioning[0] and provisioning[1] is mixed, and so are the modules with a count or a key
                host = (prov.group('resource'), prov.group('index') or '')
                read_salt_line(apply.salt[host], current, host, prov.group('text'))
    return events


def read_salt_line(host, current, key, text):
    """Collect the states of the highstate of a host: duration of each, and the attempts that failed

    key identifies the host in current, where the state that is running is kept until its duration is printed
    """
    m = re.match(r'\s*ID: (.*)', text)
    if m:
        current[key] = m.group(1)
        host['open'] = True  # a highstate is running until its summary, also before its first state has a duration
        return
    state = current.get(key)
    m = re.match(r'\s*Duration: ([\d.]+) ms', text)
    if m and state:
        host['states'].append((float(m.group(1)) / 1000.0, state))
        host['open'] = True  # until the summary of the highstate
        return
    m = re.match(r'\s*Comment: (Attempt \d+: Returned a result of "False")', text)
    if m and state:
        host['retries'].append((state, m.group(1)))
        return
    m = re.match(r'Total run time:\s*([\d.]+) (\w+)', text.strip())
    if m:
        host['totals'].append(float(m.group(1)) * (0.001 if m.group(2) == 'ms' else 1.0))
        host['open'] = False


def build_operations(apply, events):
    """Pair the start and the end events of each resource"""
    apply.events = events
    apply.has_times = bool(events) and all(e.ts is not None for e in events)
    pending = {}
    operations = []
    ordered = sorted(events, key=lambda e: e.ts) if apply.has_times else events
    retried = []
    for e in ordered:
        if e.kind == 'start':
            earlier = pending.get(e.resource)
            if earlier is not None:
                # The resource starts again, and the first attempt never ended: a retry, against the same timings
                # file (it is appended to). The first attempt is kept, it ended when the second one started
                earlier.retried = True
                earlier.end = e.ts
                retried.append(earlier)
            op = Operation(e.resource, e.action)
            op.start = e.ts
            pending[e.resource] = op
        else:
            op = pending.pop(e.resource, None)
            if op is None:
                op = Operation(e.resource, e.action)
            op.end = e.ts
            op.seconds = e.seconds
            op.action = e.action
            op.done = True
            operations.append(op)
    apply.operations = operations
    apply.retried = retried
    # What is left started and never ended: the apply failed or was interrupted. It is not dropped: it ran until the
    # last line of the input, as far as is known
    times = [e.ts for e in events if e.ts is not None]
    if apply.has_times and times:
        apply.last_time = max(times + ([apply.last_time] if apply.last_time is not None else []))
    apply.unfinished = sorted(pending.values(), key=lambda o: (o.start is None, o.start))
    for op in apply.unfinished:
        op.unfinished = True
        if apply.has_times and apply.last_time is not None:
            op.end = max(apply.last_time, op.start)


def open_text(path):
    """Open a file as text, plain or gzip. A gzip file is known by its first two bytes, whatever its name"""
    with open(path, 'rb') as f:
        magic = f.read(2)
    if magic == b'\x1f\x8b':
        return gzip.open(path, 'rt', errors='replace')
    return open(path, errors='replace')


def load_graph(path):
    """Return (graph, note): the dependencies of the file, or None and a note that says why there is no graph"""
    if not path:
        return None, None
    try:
        graph = read_graph(path)
        reason = '' if graph else 'no dependency in it'
    except (OSError, EOFError, zlib.error, ValueError) as error:
        graph, reason = None, '%s: %s' % (type(error).__name__, error)
    if reason:
        return None, '  NOTE: the graph %s could not be read (%s): the report is without it' % (path, reason)
    return graph, None


def read_graph(path):
    """Return {resource without index: set of the resources it depends on directly} from `tofu graph`

    The file can be compressed with gzip. Two formats are read: the one that OpenTofu prints, and Terraform with
    `graph -type=plan`, with nodes like "[root] module.m.x.y (expand)", and the simplified one that Terraform prints
    by default (since 1.7 or so), where every node is a resource, "module.m.x.y", and the edges are between them.
    """
    edges = defaultdict(set)
    with open_text(path) as f:
        for line in f:
            m = re.match(r'\s*"(.+?)" -> "(.+?)"', line)
            if m:
                edges[m.group(1)].add(m.group(2))

    # The simplified graph of Terraform has no node that starts with "[root] "
    simplified = bool(edges) and not any(node.startswith('[root] ') for node in edges)

    def label(node):
        return re.sub(r'^\[root\] ', '', node)

    def resource_name(node):
        """The name of the resource if the node is a resource, None for variables, outputs, modules..."""
        name = label(node)
        if not simplified:
            if not name.endswith(' (expand)'):
                return None
            name = name[:-len(' (expand)')]
        parts = name.split('.')
        if len(parts) < 2 or parts[-2] in ('module', 'var', 'local', 'output', 'provider', 'data') or \
                'var' in parts[-2:] or name.startswith(('var.', 'local.', 'output.', 'provider')):
            return None
        return name

    deps = {}
    for node in list(edges):
        name = resource_name(node)
        if name is None:
            continue
        found = set()
        seen = set()
        stack = list(edges[node])
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            dep = resource_name(n)
            if dep is not None:
                found.add(dep)  # the dependency stops here: it depends on its own dependencies
            else:
                stack.extend(edges.get(n, ()))
        deps.setdefault(name, set()).update(found)
    return deps


def effective_dependencies(name, graph, by_name, accept=None):
    """The resources an operation had to wait for, which have operations in this apply

    A resource that was not applied (no instance, because of a count of 0) is skipped over, but what it depends on
    is not: terraform still waits for it. With accept, only the operations it accepts count: a resource that has
    none of them is skipped over the same way.
    """
    found = set()
    seen = set()
    stack = list(graph.get(name, ()))
    while stack:
        dep = stack.pop()
        if dep in seen:
            continue
        seen.add(dep)
        operations = by_name.get(dep, ())
        if accept is not None:
            operations = [d for d in operations if accept(d)]
        if operations:
            found.add(dep)
        else:
            stack.extend(graph.get(dep, ()))
    return found


def split_address(address):
    """The parts of an address, split on the dots that are not in an index: a["x.y"].b -> ['a["x.y"]', 'b']"""
    parts = []
    current = ''
    depth = 0
    quoted = False
    escaped = False
    for char in address:
        if quoted:
            # In a quoted key: a bracket or a dot is only a character, as is an escaped quote
            quoted = escaped or char != '"'
            escaped = char == '\\' and not escaped
        elif char == '"' and depth:
            quoted = True
        elif char == '[':
            depth += 1
        elif char == ']':
            depth = max(0, depth - 1)
        if char == '.' and depth == 0 and not quoted:
            parts.append(current)
            current = ''
        else:
            current += char
    parts.append(current)
    return parts


def module_path(address):
    """The modules of an address, each with its index: module.m.module.h["a"].x.y -> [('m', ''), ('h', '["a"]')]"""
    parts = split_address(DEPOSED_RE.sub('', address))
    path = []
    i = 0
    while i + 1 < len(parts) and parts[i] == 'module':
        m = re.match(r'([^\[]*)(\[.*\])?$', parts[i + 1])
        path.append((m.group(1), m.group(2) or ''))
        i += 2
    return path


def compatible_modules(a, b):
    """False if the two addresses are in different instances (an index of a count or a for_each) of a module they share

    The graph has no index, so its dependencies are those of every instance of a module: the instances of the same
    module are not the dependencies of each other. What is in another module is as the graph says.
    """
    for (name_a, index_a), (name_b, index_b) in zip(module_path(a), module_path(b)):
        if name_a != name_b:
            return True
        if index_a != index_b:
            return False
    return True


def is_destroy(operation):
    return operation.action in ('Destroying', 'Destruction')


def is_deposed(operation):
    return DEPOSED_RE.search(operation.resource) is not None


class Prerequisites:
    """The operations that each operation had to wait for, from the graph of dependencies

    The rules, by what the operation does:
    - create or change: after the operations that create or change what it depends on, and after the destruction of
      the object it replaces (same address, a replacement without create_before_destroy)
    - destroy: after the operations that destroy what depends on it, or change it to stop using it
    - destroy the old object of a create_before_destroy (deposed): last, after the new object (same address), and
      after what depends on it was changed or destroyed
    - any of them, when it started again: after the attempts before it, of the same kind, at the same address

    The graph has no index (count, for_each): it gives the dependencies of every instance of a module. Only the
    operations in an instance of the modules that the two resources share count, and a resource that has none in
    such an instance is skipped over like one that was not applied: what it depends on counts.
    """
    def __init__(self, ops, graph):
        self.forward = graph
        self.backward = defaultdict(set)
        for resource, dependencies in graph.items():
            for dependency in dependencies:
                self.backward[dependency].add(resource)
        self.built = {}      # the operations that create or change, by name in the graph
        self.destroyed = {}  # the ones that destroy
        self.modified = {}   # the ones that change what exists (a dependent can be changed to stop using what goes)
        self.built_here = defaultdict(list)      # by resource, with its index
        self.destroyed_here = defaultdict(list)  # the same for what is destroyed, the deposed objects not included
        self.attempts = defaultdict(list)        # all of them, by resource, with the deposed object if there is one
        for o in ops:
            self.attempts[o.resource].append(o)
            if is_destroy(o):
                self.destroyed.setdefault(graph_name(o.resource), []).append(o)
                if not is_deposed(o):
                    self.destroyed_here[o.resource].append(o)
            else:
                self.built.setdefault(graph_name(o.resource), []).append(o)
                self.built_here[o.resource].append(o)
                if o.action in ('Modifying', 'Modifications'):
                    self.modified.setdefault(graph_name(o.resource), []).append(o)

    def reach(self, o, graph, by_name):
        """The operations of by_name that o is connected to through the graph, in compatible instances of modules"""
        def accept(d):
            return d is not o and compatible_modules(o.resource, d.resource)

        names = effective_dependencies(graph_name(o.resource), graph, by_name, accept)
        return [d for n in names for d in by_name[n] if accept(d)]

    def earlier_attempts(self, o):
        """The attempts at the same address that were given up before o started, of the same kind of operation"""
        return [d for d in self.attempts[o.resource]
                if d.retried and is_destroy(d) == is_destroy(o) and
                d.start is not None and o.start is not None and d.start < o.start]

    def of(self, o):
        """The operations that o had to wait for"""
        if not is_destroy(o):
            found = self.reach(o, self.forward, self.built) + self.destroyed_here[o.resource]
        elif not is_deposed(o):
            found = self.reach(o, self.backward, self.destroyed) + self.reach(o, self.backward, self.modified)
        else:
            found = (self.reach(o, self.backward, self.built) + self.reach(o, self.backward, self.destroyed) +
                     self.built_here[DEPOSED_RE.sub('', o.resource)])
        return [d for d in found + self.earlier_attempts(o) if d is not o]


def timelines(apply):
    """Return (first start, last end) of the operations, those that did not finish ending with the input"""
    operations = apply.operations + apply.retried + apply.unfinished
    starts = [o.start for o in operations if o.start is not None]
    ends = [o.end for o in operations if o.end is not None]
    return (min(starts) if starts else None), (max(ends) if ends else None)


def check_timestamps(apply):
    """Find the operations whose times in the input do not agree with the duration terraform reports

    When they differ a lot, the output was buffered on its way (a pipe, a filter, the console of a CI) and the
    times of the lines are those at which they were received. Return the list of (difference, operation) of
    those which differ by more than 15 seconds and 15 percent, and the number of operations compared.
    """
    off = []
    total = 0
    for o in apply.operations:
        if o.start is None or o.end is None or o.seconds is None:
            continue
        total += 1
        difference = abs((o.end - o.start) - o.seconds)
        if difference > max(15.0, 0.15 * o.seconds):
            off.append((difference, o))
    return sorted(off, key=lambda d: -d[0]), total


def report(apply, graph=None, parallelism=None, top=10, tolerance=DEFAULT_TOLERANCE, names='short', hosts=5,
           states=5):
    out = []
    done = [o for o in apply.operations if o.done]
    unfinished = apply.unfinished
    retried = apply.retried
    if not done and not unfinished and not retried:
        return no_operation_report(apply, top, names, hosts, states)
    # The unfinished ones end with the input, when it has times, and the attempts that were started again when they were
    ops = done + retried + unfinished
    counts = Counter(PAST.get(o.action, o.action.lower()) for o in done)
    if unfinished:
        counts['not finished'] = len(unfinished)
    if retried:
        counts['retried'] = len(retried)
    first, last = timelines(apply)
    out.append('Apply report')
    out.append('  Resources: ' + ', '.join('%d %s' % (counts[a], a) for a in sorted(counts)))
    out.extend(input_notes(apply, done))
    if apply.has_times and first is not None:
        wall = last - first
        until = 'the last line of the input' if unfinished else 'last resource end'
        out.append('  First resource start to %s: %s' % (until, format_duration(wall)))
        if apply.plan_time is not None and apply.done_time is not None:
            out.append('  From the plan to "Apply complete": %s' % format_duration(apply.done_time - apply.plan_time))
        off, total = check_timestamps(apply)
        if off and (len(off) >= 3 or off[0][0] > 60):
            out.append('  WARNING: the times of %d of %d resources differ from the duration terraform reports, up to '
                       '%s (%s): the output was probably buffered on its way and the times below are not reliable,'
                       ' use the durations (terracumber-cli --timings-file gives the exact times)' %
                       (len(off), total, format_duration(off[0][0]), name(off[0][1].resource, names)))
    else:
        out.append('  No timestamps in the input: only the durations reported by terraform are available')

    out.append('')
    out.append('Slowest resources (duration reported by terraform):')
    for o in sorted(done, key=lambda o: -(o.seconds or 0))[:top]:
        out.append('  %8s  %-9s  %s' % (format_duration(o.seconds or 0), verb(o), name(o.resource, names)))

    known = apply.has_times and first is not None
    if unfinished:
        title = 'Not finished (no end in the input%s):' % (', time until its last line' if known else '')
        out.extend([''] + attempts_section(title, unfinished, known, top, names))
    if retried:
        out.extend([''] + attempts_section('Retried attempts (no end in the input, the resource was started again, '
                                           'time until the new start):', retried, known, top, names))

    if apply.has_times and first is not None:
        out.extend([''] + parallelism_section(ops, first, last, parallelism))
        out.extend([''] + critical_path_section(ops, graph, tolerance, names))
        if graph:
            out.extend([''] + queue_section(ops, graph, top, names, tolerance))

    if apply.salt:
        out.extend([''] + salt_section(apply.salt, states, hosts, names, ops))
    return out


def no_operation_report(apply, top, names, hosts, states):
    """No operation of terraform in the input: a log captured during a provisioning has the Salt states all the same"""
    lines = ['No resource operation found.']
    if any(host['states'] for host in apply.salt.values()):
        lines.extend([''] + salt_section(apply.salt, states, hosts, names))
    return lines


def input_notes(apply, done):
    """The lines that say that the input is not a whole apply, or that something was started again"""
    lines = []
    unfinished = apply.unfinished
    if unfinished:
        one = len(unfinished) == 1
        lines.append('  PARTIAL: %d operation%s started and never finished (the apply failed or was interrupted, or '
                     'the input is cut): %s counted as running until the last line of the input, and listed below' %
                     (len(unfinished), '' if one else 's', 'it is' if one else 'they are'))
    if apply.retried:
        one = len(apply.retried) == 1
        lines.append('  NOTE: %d attempt%s of a resource did not finish and the resource was started again (a retry: '
                     'the attempt failed or was interrupted): %s listed below, and counted in the times and in the '
                     'operations in flight' % (len(apply.retried), '' if one else 's', 'it is' if one else 'they are'))
    no_start = [o for o in done if o.start is None]
    if apply.has_times and no_start:
        lines.append('  NOTE: %d operation%s an end and no start in the input (it begins in the middle of the apply): '
                     'listed with the durations, left out of the operations in flight' %
                     (len(no_start), ' has' if len(no_start) == 1 else 's have'))
    return lines


def attempts_section(title, attempts, known, top, names):
    """The operations that have no end: how long they ran, when it is known"""
    lines = [title]
    for o in attempts[:top]:
        ran = format_duration(o.end - o.start) if known and o.start is not None else '?'
        lines.append('  %8s  %-9s  %s' % (ran, verb(o), name(o.resource, names)))
    if len(attempts) > top:
        lines.append('  ... and %d more' % (len(attempts) - top))
    return lines


def parallelism_section(ops, first, last, parallelism):
    # For each time: the operations that start, those that end, and those that start and end at once (a fast resource,
    # in a log with a resolution of one second)
    points = defaultdict(lambda: [0, 0, 0])
    for o in ops:
        if o.start is None:
            continue  # the input begins after its start: it is not known when it was in flight, and not counted
        if o.end > o.start:
            points[o.start][0] += 1
            points[o.end][1] += 1
        else:
            points[o.start][2] += 1
    in_flight = 0
    previous = first
    seconds = Counter()
    peak = 0
    limit = parallelism or 10
    for t in sorted(points):
        starts, ends, instants = points[t]
        seconds[in_flight] += max(0.0, t - previous)
        # What ends when another starts is not in flight with it. What has no length is in flight with what lasts, if
        # there is a free slot for it, but not necessarily with the others that have none: they ended one after the
        # other during the same second
        in_flight += starts - ends
        fast = 1 if instants and in_flight < limit else 0
        peak = max(peak, in_flight + fast)
        previous = t
    wall = (last - first) or 1.0
    lines = ['Operations in flight:', '  at most %d at the same time' % peak]
    at_limit = sum(s for n, s in seconds.items() if n >= limit)
    lines.append('  the limit of %d%s was reached %d%% of the time' %
                 (limit, '' if parallelism else ' (default of tofu, use --parallelism to change it)',
                  round(100.0 * at_limit / wall)))
    return lines


def critical_path_section(ops, graph, tolerance, names='short'):
    """The chain of operations that decided the end of the apply"""
    prerequisites = Prerequisites(ops, graph) if graph else None
    last = max(ops, key=lambda o: o.end)
    chain = [last]
    for _ in ops:  # a chain cannot have more operations than the apply
        o = chain[-1]
        if o.start is None:
            break
        predecessor = None
        # A predecessor started before o. Without that, with the tolerance (the times of a log are rounded, and shifted
        # when the output was buffered), the operation that follows o is taken for its predecessor and the chain is
        # cut short (A, then B, then C: from B, C would be the predecessor, then B again), and operations with the
        # same time are taken for each other. Going back, the start is always earlier: the chain ends, and does not
        # contain an operation twice
        candidates = [d for d in (prerequisites.of(o) if graph else ops)
                      if d is not o and d.end is not None and d.end <= o.start + tolerance and
                      (d.start is None or d.start < o.start)]
        if candidates:
            predecessor = max(candidates, key=lambda d: d.end)
            if not graph and o.start - predecessor.end > tolerance * 10:
                predecessor = None  # nothing ended around its start: it was waiting for something else
        if predecessor is None:
            break
        chain.append(predecessor)
    chain.reverse()
    how = ('its latest dependency (from the graph)' if graph else
           'the operation that ended right before it started (a dependency or a free slot, add --graph to tell)')
    lines = ['Critical path (each one starts after %s):' % how]
    base = chain[0].start if chain[0].start is not None else chain[0].end
    previous_end = None
    for o in chain:
        wait = ''
        if previous_end is not None and o.start is not None and o.start - previous_end > tolerance:
            wait = '  (started %s after the previous one ended)' % format_duration(o.start - previous_end)
        start = (o.start - base) if o.start is not None else 0
        if o.unfinished:
            wait += '  (not finished)'
        elif o.retried:
            wait += '  (not finished: started again)'
        lines.append('  %5s -%6s  %8s  %-9s  %s%s' % (format_duration(start), format_duration(o.end - base),
                                                     format_duration(o.end - (o.start if o.start is not None else o.end)),
                                                     verb(o), name(o.resource, names), wait))
        previous_end = o.end
    return lines


def queue_section(ops, graph, top, names='short', tolerance=DEFAULT_TOLERANCE):
    """Resources which started long after all their dependencies were done: they waited for a free slot"""
    prerequisites = Prerequisites(ops, graph)
    waits = []
    # What has no dependency in this apply is ready when the apply starts
    begin = min(o.start for o in ops if o.start is not None)
    for o in ops:
        if o.start is None:
            continue
        # What ended after o started is not what it waited for (a dependent that is changed after what it used is gone)
        ends = [d.end for d in prerequisites.of(o) if d.end is not None and d.end <= o.start + tolerance]
        waits.append((o.start - (max(ends) if ends else begin), o))
    waits = [w for w in waits if w[0] > 1.0]
    if not waits:
        return ['Waits after the dependencies were done: none over 1 s']
    waits.sort(key=lambda w: -w[0])
    lines = ['Waited after all its dependencies were done (a free slot, or the dependencies of the module; after the '
             'start of the apply for those with none) - %d resources, the longest:' % len(waits)]
    for wait, o in waits[:top]:
        lines.append('  %8s  %-9s  %s' % (format_duration(wait), verb(o), name(o.resource, names)))
    values = sorted(w[0] for w in waits)
    lines.append('  median %s, longest %s' % (format_duration(values[len(values) // 2]), format_duration(values[-1])))
    return lines


PROVISIONING = r'\.terraform_data\.(?:provisioning|host_salt_configuration|standalone_provisioning)'


def provisioning_operations(host, ops):
    """The operations that create the provisioning of a host: the attempts that were started again, and the last one"""
    resource, index = host
    suffix = r'\[%s\]' % re.escape(index) if index else ''  # no index: the resource has no count
    pattern = re.compile('^' + re.escape(resource) + PROVISIONING + suffix + '$')
    return [o for o in ops if o.action in ('Creation', 'Creating') and pattern.match(o.resource)]


def completed_provisionings(host, ops):
    """The durations that terraform reports for the provisionings of a host that ended: one for each run"""
    return [o.seconds for o in provisioning_operations(host, ops)
            if o.done and o.seconds is not None and o.action == 'Creation']


def provisioning_seconds(host, ops):
    """The time terraform reports for the provisioning of a host (None if it is not in the operations)

    The inputs can be appended to (the pipelines run the same deployment again): the Salt of all the runs is in the
    log, so the time is the sum of the runs.
    """
    found = completed_provisionings(host, ops)
    return sum(found) if found else None


def provisioning_detail(provisioning, salt, retries, runs=1, unfinished=False):
    """What to say of the time of a provisioning, next to the time of its Salt highstates (None if it is not known)"""
    total = format_duration(provisioning) + (' in %d runs' % runs if runs > 1 else '')
    if retries or unfinished:
        # The Salt of the attempts that failed, or of a run that did not finish, is in the log too: it cannot be told
        # from the Salt of the runs that ended
        reasons = []
        if retries:
            reasons.append('after %d retried attempt%s' % (retries, '' if retries == 1 else 's'))
        if unfinished:  # one at most: a second start of the resource makes the first one a retried attempt
            reasons.append('with a run that did not finish')
        return '; provisioning %s %s, the Salt of the attempts is not told apart' % (total, ', '.join(reasons))
    if salt is None:
        return '; provisioning %s, the log does not tell how much of it is outside Salt' % total
    return '; provisioning %s, of which %s outside Salt' % (total, format_duration(max(provisioning - salt, 0)))


def highstates_seconds(data):
    """The time of the highstates of a host, from their summaries (None if the log does not have them all)

    The states in the log can be a part of a highstate (a log that begins in the middle of one), the summary
    ("Total run time") is the whole of it. A log that ends before the summary of the last highstate does not tell: it
    is also what a log with states and no summary at all is.
    """
    if data['open']:
        return None
    return sum(data['totals'])


def salt_section(salt, top=5, hosts=5, names='short', ops=()):
    """The slowest states of the slowest hosts, and the states whose first attempts failed on any host

    A state that runs in several highstates of a host (a first one to prepare it, then the real one) is listed once,
    with the sum of its times and the number of runs. With the operations, the time of the provisioning outside Salt
    (connecting, copying files, scripts run by terraform) is given too.
    """
    with_states = [h for h in salt if salt[h]['states']]
    ranked = sorted(with_states, key=lambda h: -sum(s for s, _ in salt[h]['states']))
    instances = Counter(resource for resource, _ in with_states)

    def label(host):
        """The name of a host, with the index of the provisioning when the module has several"""
        resource, index = host
        return name(resource, names) + ('[%s]' % index if index and instances[resource] > 1 else '')

    lines = ['Salt highstates (%d hosts, the slowest %d shown):' % (len(ranked), min(hosts, len(ranked)))]
    for host in ranked[:hosts]:
        data = salt[host]
        total = sum(s for s, _ in data['states'])
        runs = len(data['totals'])
        detail = ''
        if runs:
            detail = ', %d highstate%s' % (runs, '' if runs == 1 else 's')
        provisioning = provisioning_seconds(host, ops)
        if provisioning is not None:
            attempts = provisioning_operations(host, ops)
            retries = len([o for o in attempts if o.retried])
            unfinished = any(o.unfinished for o in attempts)
            runs = len(completed_provisionings(host, ops))
            detail += provisioning_detail(provisioning, highstates_seconds(data), retries, runs, unfinished)
        lines.append('  %s: %d states, %s%s' % (label(host), len(data['states']), format_duration(total), detail))
        by_state = Counter()
        runs_of = Counter()
        for seconds, state in data['states']:
            by_state[state] += seconds
            runs_of[state] += 1
        for state, seconds in sorted(by_state.items(), key=lambda s: -s[1])[:top]:
            lines.append('      %8s  %s%s' % (format_duration(seconds), state,
                                              ' (%d runs)' % runs_of[state] if runs_of[state] > 1 else ''))
    if len(ranked) > hosts:
        rest = [sum(s for s, _ in salt[h]['states']) for h in ranked[hosts:]]
        lines.append('  %d more hosts, from %s to %s' % (len(rest), format_duration(min(rest)), format_duration(max(rest))))
    retried = [(h, state, n) for h in ranked for state, n in Counter(st for st, _ in salt[h]['retries']).items()]
    if retried:
        lines.append('  States whose first attempt failed (and were retried):')
        for host, state, n in retried[:10]:
            lines.append('      %s on %s (%d)' % (state, label(host), n))
    return lines


def analyse(timings, log, graph, parallelism, top, hosts, full_names, states=5):
    """The lines of the report of one run, from a timings file or a log, and optionally the output of tofu graph"""
    apply = Apply()
    if timings:
        # The times are the ones of the timings file, exact, also when it has no event. The log was timed when its lines
        # were received, and it has a plan and an end of its own: it is read apart, for its Salt output only
        events = events_from_timings(timings)
        if log:
            log_apply = Apply()
            read_log(log, log_apply)
            apply.salt = log_apply.salt
    else:
        events = read_log(log, apply) if log else []
    build_operations(apply, events)
    graph, note = load_graph(graph)
    lines = report(apply, graph, parallelism, top, names='full' if full_names else 'short', hosts=hosts, states=states)
    if note:
        lines.insert(1, note)
    return lines


def graph_next_to(base):
    """The output of `tofu graph` of a deployment: <base>-graph.dot.gz, else <base>-graph.dot (None if no file)"""
    for suffix in ('-graph.dot.gz', '-graph.dot'):
        if os.path.isfile(base + suffix):
            return base + suffix
    return None


def report_folder(folder, parallelism, top, hosts, full_names, states=5):
    """Write <name>-deploy-report.txt next to each <name>-timings.jsonl of a folder, and print each report

    The times are the ones of the timings file. The log of the same deployment, <name>.log next to it (sumaform.log for
    sumaform-timings.jsonl), is read too when it is there: it has the Salt output of the hosts, so the report tells
    which states took the time of the provisioning. So is the graph, <name>-graph.dot.gz or else <name>-graph.dot:
    the report then tells the waits for the dependencies from the waits for a free slot.

    This is what the Jenkins pipelines run at the end of a job, with the folder of the build. A file that cannot be
    read does not hide the others. Returns 0, or 1 if one of the files failed.
    """
    paths = sorted(glob.glob(os.path.join(folder, '*-timings.jsonl')))
    if not paths:
        print('deploy_report: no *-timings.jsonl in %s' % folder)
        return 0
    status = 0
    for path in paths:
        print('=== deploy_report: %s' % path)
        try:
            base = path[:-len('-timings.jsonl')]
            log = base + '.log'
            text = '\n'.join(analyse(path, log if os.path.isfile(log) else None, graph_next_to(base), parallelism, top,
                                     hosts, full_names, states))
            print(text)
            with open(base + '-deploy-report.txt', 'w') as f:
                f.write(text + '\n')
        except Exception as error:  # a broken file, or a report that cannot be written: say which, go on with the next
            print('deploy_report failed for %s: %s: %s' % (path, type(error).__name__, error))
            status = 1
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--timings', help='file written by terracumber-cli --timings-file')
    ap.add_argument('--log', help='output of the apply, with a timestamp in front of each line')
    ap.add_argument('--folder', help='folder of a build: one report <name>-deploy-report.txt for each '
                                     '<name>-timings.jsonl in it, written next to it and printed')
    ap.add_argument('--graph', help='output of `tofu graph`, to tell dependencies from the wait for a free slot')
    ap.add_argument('--parallelism', type=int, help='limit given to tofu apply (default of tofu: 10)')
    ap.add_argument('--top', type=int, default=10, help='number of resources to list (default 10)')
    ap.add_argument('--hosts', type=int, default=5, help='number of hosts to list for the Salt states (default 5)')
    ap.add_argument('--states', type=int, default=5, help='number of Salt states to list for each host (default 5)')
    ap.add_argument('--full-names', action='store_true', help='show the whole address of the resources')
    args = ap.parse_args(argv)
    if args.folder:
        if args.timings or args.log or args.graph:
            ap.error('--folder cannot be used with --timings, --log or --graph')
        return report_folder(args.folder, args.parallelism, args.top, args.hosts, args.full_names, args.states)
    if not args.timings and not args.log:
        ap.error('give --timings, --log or --folder')
    print('\n'.join(analyse(args.timings, args.log, args.graph, args.parallelism, args.top, args.hosts,
                            args.full_names, args.states)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
