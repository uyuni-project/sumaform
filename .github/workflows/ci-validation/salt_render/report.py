"""Compare two Salt render trees and write a review-friendly report.

Usage: python3 -m salt_render.report <base dir> <pr dir> --summary FILE --diff FILE

The summary (Markdown, appended to FILE, e.g. $GITHUB_STEP_SUMMARY) lists the affected
product versions, a table of changed combinations per product version, then the diffs
per Salt state, identical changes grouped together. The full diff goes to the --diff FILE.
Exits with 1 when a combination fails to render on the pull request but rendered on the base.
"""
import argparse
import difflib
import html
import json
import sys
from collections import namedtuple
from pathlib import Path

from salt_render import matrix
from salt_render.render import EXECUTION_ORDER

# GitHub caps a step summary at 1 MiB
SUMMARY_CAP = 900_000

Result = namedtuple("Result", ["path", "status", "diff"])

STATUS_ORDER = ["newly_failing", "failing_differently", "changed", "fixed", "still_failing"]


def _tree(root):
    """{combination path: (kind, content)} with kind "json" or "error"."""
    tree = {}
    for file in sorted(Path(root).rglob("*")):
        if file.suffix in (".json", ".error"):
            path = file.relative_to(root).with_suffix("").as_posix()
            tree[path] = (file.suffix[1:], file.read_text())
    return tree


def count_combinations(root):
    return len(_tree(root))


def product_versions_in(root):
    """Product versions rendered in a tree, in matrix order."""
    return _product_versions(_tree(root))


def _product_versions(paths):
    found = {path.split("/")[0] for path in paths}
    known = [pv for pv in matrix.PRODUCT_VERSIONS if pv in found]
    return known + sorted(found - set(known))


def _execution_order_diff(before, after):
    """Diff of the execution sequence, only for states present on both sides: added or removed
    states already appear in their own diff."""
    common = set(before) & set(after)
    before = [state_id + "\n" for state_id in before if state_id in common]
    after = [state_id + "\n" for state_id in after if state_id in common]
    if before == after:
        return ""
    return "".join(difflib.unified_diff(before, after, fromfile="execution order (base)", tofile="execution order (pr)"))


def _state_diff(before, after):
    """Unified diff per changed Salt state, labeled with the state ID, independent of the combination."""
    before = json.loads(before) if before else {}
    after = json.loads(after) if after else {}
    diffs = [_execution_order_diff(before.pop(EXECUTION_ORDER, []), after.pop(EXECUTION_ORDER, []))]
    for state_id in sorted(set(before) | set(after)):
        if before.get(state_id) == after.get(state_id):
            continue
        old = json.dumps(before[state_id], indent=2, sort_keys=True).splitlines(keepends=True) if state_id in before else []
        new = json.dumps(after[state_id], indent=2, sort_keys=True).splitlines(keepends=True) if state_id in after else []
        diffs.append("".join(difflib.unified_diff(
            [line if line.endswith("\n") else line + "\n" for line in old],
            [line if line.endswith("\n") else line + "\n" for line in new],
            fromfile=f"{state_id} (base)", tofile=f"{state_id} (pr)")))
    return "".join(diffs)


def compare(base_dir, head_dir):
    """Results for the combinations that differ, in path order; unchanged ones are omitted."""
    base, head = _tree(base_dir), _tree(head_dir)
    results = []
    for path in sorted(set(base) | set(head)):
        base_kind, base_content = base.get(path, ("json", ""))
        head_kind, head_content = head.get(path, ("json", ""))
        if head_kind == "error" and base_kind != "error":
            results.append(Result(path, "newly_failing", head_content))
        elif head_kind == "error" and base_content == head_content:
            results.append(Result(path, "still_failing", head_content))
        elif head_kind == "error":
            # Already failing, but not the same way: may hide a new error
            results.append(Result(path, "failing_differently", "".join(difflib.unified_diff(
                base_content.splitlines(keepends=True), head_content.splitlines(keepends=True),
                fromfile="error (base)", tofile="error (pr)"))))
        elif base_kind == "error":
            results.append(Result(path, "fixed", ""))
        elif base_content != head_content:
            diff = _state_diff(base_content, head_content)
            if diff:
                results.append(Result(path, "changed", diff))
    return results


ICONS = {"newly_failing": "❌", "failing_differently": "🔁", "changed": "✏️", "fixed": "✅"}
LEGEND = {"newly_failing": "no longer renders", "failing_differently": "fails differently",
          "changed": "changed", "fixed": "fixed"}


def _verdict_part(status, count):
    words = {
        "newly_failing": "no longer renders" if count == 1 else "no longer render",
        "failing_differently": "fails differently" if count == 1 else "fail differently",
        "changed": "changed",
        "fixed": "fixed",
    }[status]
    return f"{ICONS[status]} **{count} {words}**"


def _line_counts(diff):
    lines = [line for line in diff.splitlines() if not line.startswith(("+++ ", "--- "))]
    added = sum(1 for line in lines if line.startswith("+"))
    removed = sum(1 for line in lines if line.startswith("-"))
    return f"+{added} −{removed}"


def _index(name, order):
    return order.index(name) if name in order else len(order)


def _ordered(names, order):
    return sorted(names, key=lambda name: (_index(name, order), name))


def describe(paths, product_versions):
    """Condense combination paths, one line per set of product versions,
    e.g. ["all product versions: minion on sles15sp7, sles160; proxy_containerized on leap160", ...]."""
    versions_by_target = {}
    for path in paths:
        pv, role, os_name = path.split("/", 2)
        versions_by_target.setdefault((role, os_name), set()).add(pv)
    targets_by_versions = {}
    for (role, os_name), pvs in versions_by_target.items():
        targets_by_versions.setdefault(frozenset(pvs), {}).setdefault(role, []).append(os_name)

    def sort_key(pvs):
        # Widest impact first, then in product version order
        return -len(pvs), min(_index(pv, product_versions) for pv in pvs)

    lines = []
    for pvs in sorted(targets_by_versions, key=sort_key):
        everywhere = len(product_versions) > 1 and set(pvs) == set(product_versions)
        where = "all product versions" if everywhere else ", ".join(_ordered(pvs, product_versions))
        roles = targets_by_versions[pvs]
        targets = "; ".join(f"{role} on {', '.join(_ordered(roles[role], list(matrix.OS_PROFILES)))}"
                            for role in _ordered(roles, list(matrix.ROLES)))
        lines.append(f"{where}: {targets}")
    return lines


def _where(paths, product_versions):
    return "**Where:**\n" + "".join(f"- {line}\n" for line in describe(paths, product_versions))


def _fenced(language, body):
    # A fence longer than any backtick run in the body, so error snippets cannot close it
    ticks = 3
    while "`" * ticks in body:
        ticks += 1
    return f"{'`' * ticks}{language}\n{body.rstrip()}\n{'`' * ticks}"


def _details(label, body):
    return f"<details><summary>{label}</summary>\n\n{body}\n\n</details>\n\n"


def _combinations(count):
    return f"{count} combination" if count == 1 else f"{count} combinations"


def _first_line(error, limit=150):
    line = next((line.strip() for line in error.splitlines() if line.strip()), "render error")
    return html.escape(line if len(line) <= limit else line[:limit] + "…", quote=False)


def _split_state_diffs(diff):
    """The diff of a combination, as one diff per state (or execution order)."""
    chunks = []
    for line in diff.splitlines(keepends=True):
        if line.startswith("--- ") and line.rstrip("\n").endswith(" (base)"):
            chunks.append("")
        if chunks:
            chunks[-1] += line
    return chunks


def _changed_states(diff):
    return [line[4:].rsplit(" (base)", 1)[0] for line in diff.splitlines()
            if line.startswith("--- ") and line.endswith(" (base)")]


def _grid(results, product_versions):
    cells = {}
    for result in results:
        pv, role, os_name = result.path.split("/", 2)
        cells.setdefault((role, os_name), {})[pv] = ICONS[result.status]
    roles = list(matrix.ROLES)
    os_order = list(matrix.OS_PROFILES)
    rows = sorted(cells, key=lambda target: (_index(target[0], roles), _index(target[1], os_order), target))
    lines = ["| | " + " | ".join(product_versions) + " |", "|---" * (len(product_versions) + 1) + "|"]
    for role, os_name in rows:
        lines.append(f"| {role} {os_name} | " + " | ".join(cells[(role, os_name)].get(pv, "") for pv in product_versions) + " |")
    return lines


def summary(results, total, cap=SUMMARY_CAP, product_versions=(), refs=None):
    """Markdown summary: verdict, a grid of the affected combinations, the grouped diffs, then a footer."""
    product_versions = list(product_versions) or _product_versions(r.path for r in results)
    relevant = [r for r in results if r.status != "still_failing"]
    pre_existing = [r for r in results if r.status == "still_failing"]

    lines = ["## Salt render diff", ""]
    if not relevant:
        lines += [f"✅ **No rendered changes** in {total} combinations", ""]
    else:
        counts = {status: sum(1 for r in relevant if r.status == status) for status in ICONS}
        affected = _product_versions(r.path for r in relevant)
        verdict = " · ".join(_verdict_part(status, counts[status]) for status in ICONS if counts[status])
        lines += [f"{verdict} of {total} combinations, affecting {', '.join(affected)}", ""]
        lines += _grid(relevant, product_versions) + [""]
        lines += [" · ".join(f"{ICONS[s]} {LEGEND[s]}" for s in ICONS if counts[s]), ""]

    # Identical changes (e.g. one repository URL on many OSes) are shown once, per state
    groups = {}
    for result in relevant:
        if result.status == "changed":
            for chunk in _split_state_diffs(result.diff):
                groups.setdefault((result.status, chunk), []).append(result.path)
        elif result.status != "fixed":
            groups.setdefault((result.status, result.diff), []).append(result.path)
    blocks = ["### Changes\n\n"] if groups else []
    for (status, body), paths in sorted(groups.items(), key=lambda group: STATUS_ORDER.index(group[0][0])):
        where = _where(paths, product_versions)
        if status == "newly_failing":
            label = f"❌ {_first_line(body)} ({len(paths)})"
            blocks.append(_details(label, where + "\n" + _fenced("text", body)))
            continue
        states = ", ".join(f"<code>{html.escape(state, quote=False)}</code>" for state in _changed_states(body)) or "error"
        label = f"{ICONS[status]} {states} {LEGEND[status]} on {_combinations(len(paths))} ({_line_counts(body)})"
        blocks.append(_details(label, where + "\n" + _fenced("diff", body)))

    if pre_existing:
        failures = {}
        for result in pre_existing:
            failures.setdefault(result.diff, []).append(result.path)
        blocks.append(f"### Already failing on the base branch ({len(pre_existing)})\n\nNot caused by this pull request.\n\n")
        for body, paths in failures.items():
            label = f"{_first_line(body)} ({len(paths)})"
            blocks.append(_details(label, _where(paths, product_versions) + "\n" + _fenced("text", body)))

    compared = f"Compared `{refs[0]}` (base) with `{refs[1]}` (pull request) · " if refs else ""
    footer = f"\n<sub>{compared}{total} combinations · full renders and diff in the `salt-render-diff` artifact</sub>\n"
    note = "\n_Output truncated, see the artifact for the full diff._\n"
    text = "\n".join(lines) + "\n"
    for block in blocks:
        if len((text + block + note + footer).encode()) > cap:
            return text + note + footer
        text += block
    return text + footer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_dir")
    parser.add_argument("head_dir")
    parser.add_argument("--summary", required=True, help="Markdown summary, appended")
    parser.add_argument("--diff", required=True, help="full diff, overwritten")
    parser.add_argument("--base-ref", help="base commit, shown in the summary")
    parser.add_argument("--pr-ref", help="pull request commit, shown in the summary")
    args = parser.parse_args(argv)

    results = compare(args.base_dir, args.head_dir)
    refs = (args.base_ref, args.pr_ref) if args.base_ref and args.pr_ref else None
    text = summary(results, count_combinations(args.head_dir), SUMMARY_CAP, product_versions_in(args.head_dir), refs)
    with open(args.summary, "a") as summary_file:
        summary_file.write(text)
    Path(args.diff).write_text("".join(f"### {r.path}: {_label(r.status)}\n{r.diff}\n" for r in results))

    print(text.splitlines()[2])
    newly_failing = [r.path for r in results if r.status == "newly_failing"]
    for path in newly_failing:
        print(f"::error title=Salt render failed::{path} does not render anymore, see the job summary")
    return 1 if newly_failing else 0


def _label(status):
    return status.replace("_", " ")


if __name__ == "__main__":
    sys.exit(main())
