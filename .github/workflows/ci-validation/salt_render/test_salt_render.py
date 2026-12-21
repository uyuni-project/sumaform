"""Tests for the Salt render diff: python3 -m unittest discover -s .github/workflows/ci-validation"""
import contextlib
import io
import json
import os
import subprocess
import time
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from salt_render import matrix, render, report


class MatrixTest(unittest.TestCase):
    def test_combinations_cover_all_product_versions_and_roles(self):
        combos = matrix.combinations()
        expected = {
            (pv, role, os_name)
            for pv in matrix.PRODUCT_VERSIONS
            for role, os_names in matrix.ROLES.items()
            for os_name in os_names
        }
        self.assertEqual(set(combos), expected)
        self.assertEqual(max(Counter(combos).values()), 1)
        self.assertEqual(
            matrix.PRODUCT_VERSIONS,
            ["5.1-nightly", "5.1-released", "5.2-nightly", "5.2-released",
             "head", "head-staging", "uyuni-master", "uyuni-released"],
        )
        self.assertEqual(set(matrix.ROLES),
                         {"minion", "evil_minion", "build_host", "server_containerized", "proxy_containerized",
                          "server_kubernetes", "server_kubernetes_scoped", "controller", "mirror"})
        # Both are deployed on Leap 16.0 by default (modules/controller, modules/mirror)
        self.assertEqual((matrix.ROLES["controller"], matrix.ROLES["mirror"]), (["leap160"], ["leap160"]))

    def test_roles_reference_known_profiles(self):
        for role, os_names in matrix.ROLES.items():
            for os_name in os_names:
                self.assertIn(os_name, matrix.OS_PROFILES, f"{role} uses unknown OS {os_name}")
        self.assertEqual(matrix.ROLES["minion"], list(matrix.OS_PROFILES))

    def test_grains_for_sets_identity(self):
        combo = matrix.Combination("5.1-nightly", "minion", "sles15sp7")
        grains = matrix.grains_for(combo)
        self.assertEqual(grains["product_version"], "5.1-nightly")
        self.assertEqual(grains["roles"], ["minion"])
        self.assertEqual(grains["osfullname"], "SLES")
        self.assertEqual(grains["osrelease"], "15.7")
        self.assertEqual(grains["mirror"], matrix.COMMON_GRAINS["mirror"])
        self.assertEqual(combo.path, "5.1-nightly/minion/sles15sp7")

    def test_os_profile_derives_release_grains(self):
        sles = matrix.OS_PROFILES["sles15sp7"]
        self.assertEqual((sles["osmajorrelease"], sles["osrelease_info"]), (15, [15, 7]))
        self.assertEqual((sles["cpuarch"], sles["osarch"], sles["transactional"]), ("x86_64", "x86_64", False))
        self.assertEqual(matrix.OS_PROFILES["ubuntu2404"]["osarch"], "amd64")
        self.assertTrue(matrix.OS_PROFILES["slmicro61"]["transactional"])
        self.assertEqual(matrix.OS_PROFILES["leap160-aarch64"]["cpuarch"], "aarch64")

    def test_os_profile_derives_osfinger_like_salt(self):
        # The states compare osfinger (salt/default/ids.sls, salt/repos/testsuite.sls)
        self.assertEqual(matrix.OS_PROFILES["sles12sp5"]["osfinger"], "SLES-12")
        self.assertEqual(matrix.OS_PROFILES["amazonlinux2023"]["osfinger"], "Amazon Linux-2023")
        self.assertEqual(matrix.OS_PROFILES["leap160"]["osfinger"], "Leap-16")
        self.assertEqual(matrix.OS_PROFILES["ubuntu2404"]["osfinger"], "Ubuntu-24.04")

    def test_os_profile_sets_selinux(self):
        # The mirror labels its data disk on SELinux hosts (salt/mirror/configuration.sls)
        self.assertEqual(matrix.OS_PROFILES["leap160"]["selinux"], {"enabled": True, "enforced": "Enforcing"})
        self.assertEqual(matrix.OS_PROFILES["sles15sp7"]["selinux"], {"enabled": False, "enforced": "Disabled"})

    def test_grains_for_sets_fqdn(self):
        grains = matrix.grains_for(matrix.Combination("head", "controller", "leap160"))
        self.assertEqual(grains["fqdn"], f"{grains['hostname']}.{matrix.COMMON_GRAINS['domain']}")

    def write_matrix(self, os_line, roles="minion: all"):
        path = Path(tempfile.mkdtemp(), "matrix.yaml")
        path.write_text(f"product_versions: [head]\nroles:\n  {roles}\n"
                        f"common_grains: {{}}\nrole_grains: {{minion: {{}}}}\nos_profiles:\n  {os_line}\n")
        return path

    def test_unquoted_release_rejected(self):
        path = self.write_matrix("sles15sp7: {os: SUSE, os_family: Suse, osfullname: SLES, osrelease: 15.7, oscodename: x}")
        with self.assertRaisesRegex(ValueError, "sles15sp7.*osrelease.*quote"):
            matrix.load(path)

    def test_missing_key_rejected(self):
        path = self.write_matrix('sles15sp7: {os: SUSE, osfullname: SLES, osrelease: "15.7", oscodename: x}')
        with self.assertRaisesRegex(ValueError, "sles15sp7.*os_family"):
            matrix.load(path)

    def test_role_with_unknown_os_rejected(self):
        path = self.write_matrix('sles15sp7: {os: SUSE, os_family: Suse, osfullname: SLES, osrelease: "15.7", oscodename: x}',
                                 roles="minion: [sles15sp7, sles99]")
        with self.assertRaisesRegex(ValueError, "minion.*sles99"):
            matrix.load(path)

    def test_role_grains_can_set_the_salt_roles(self):
        # An evil minion is a minion with evil_minion_count, rendered as its own matrix role
        grains = matrix.grains_for(matrix.Combination("head", "evil_minion", "sles15sp7"))
        self.assertEqual(grains["roles"], ["minion"])
        self.assertEqual(grains["evil_minion_count"], 10)
        self.assertEqual(matrix.grains_for(matrix.Combination("head", "minion", "sles15sp7"))["roles"], ["minion"])
        self.assertNotIn("evil_minion_count", matrix.grains_for(matrix.Combination("head", "minion", "sles15sp7")))

    def test_server_grains_only_for_server(self):
        server = matrix.grains_for(matrix.Combination("head", "server_containerized", "slmicro61"))
        minion = matrix.grains_for(matrix.Combination("head", "minion", "slmicro61"))
        self.assertEqual(server["container_runtime"], "podman")
        self.assertNotIn("container_runtime", minion)

    def test_kubernetes_server_roles_differ_only_in_the_scoped_install(self):
        plain = matrix.grains_for(matrix.Combination("head", "server_kubernetes", "sles15sp7"))
        scoped = matrix.grains_for(matrix.Combination("head", "server_kubernetes_scoped", "sles15sp7"))
        self.assertEqual((plain["roles"], scoped["roles"]), (["server_kubernetes"], ["server_kubernetes"]))
        self.assertIs(plain["kubernetes_scoped_install"], False)
        self.assertIs(scoped["kubernetes_scoped_install"], True)
        differing = {key for key in plain if plain[key] != scoped[key]}
        self.assertEqual(differing - {"hostname", "fqdn"}, {"kubernetes_scoped_install"})


def fake_renderer(salt_dir, grains):
    """Echoes the grains as a single state, fails like Salt for os=Debian."""
    if grains["os"] == "Debian":
        raise render.RenderError("Rendering SLS 'base:repos.os' failed: Jinja variable 'x' is undefined")
    return {"grains_state": {"__sls__": "test", "__env__": "base",
                             "test": ["nop", {"grains": grains}, {"order": 10000}]}}


def nmcli_renderer(salt_dir, grains):
    """Like default/network.sls, runs nmcli while rendering."""
    name = subprocess.run(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", "eth0"],
                          capture_output=True, text=True).stdout.strip()
    return {"connection": {"__sls__": "default.network", "cmd": ["run", {"name": name}]}}


def hanging_renderer(salt_dir, grains):
    time.sleep(10)


def crashing_renderer(salt_dir, grains):
    raise KeyError("pillar")


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp()) / "out"

    def render(self, combo, renderer, **kwargs):
        return render.render("salt", self.out, [combo], jobs=1, renderer=renderer, **kwargs)

    def test_normalize_drops_env_and_order(self):
        highstate = {"repo": {"__sls__": "repos.os", "__env__": "base",
                              "pkgrepo": ["managed", {"baseurl": "http://x"}, {"order": 10000}]}}
        self.assertEqual(render.normalize(highstate),
                         {"repo": {"__sls__": "repos.os", "pkgrepo": ["managed", {"baseurl": "http://x"}]},
                          "__execution_order__": ["repo: pkgrepo.managed"]})

    def test_normalize_records_execution_order(self):
        # Salt runs states in definition order: the numbers shift, the sequence matters
        highstate = {"a": {"cmd": ["run", {"order": 10007}]}, "b": {"pkg": ["installed", {"order": 10003}]},
                     "c": {"file": ["managed", {"order": "last"}]}}
        self.assertEqual(render.normalize(highstate)["__execution_order__"], ["b: pkg.installed", "a: cmd.run"])

    def test_normalize_records_the_order_of_functions_within_a_state(self):
        # Salt numbers each function of a state ID, e.g. augment_mmaps in salt/controller/init.sls
        def augment_mmaps(file_order, cmd_order):
            return {"augment_mmaps": {"file": ["managed", {"name": "/etc/sysctl.conf"}, {"order": file_order}],
                                      "cmd": ["run", {"name": "sysctl -p"}, {"order": cmd_order}]}}
        self.assertEqual(render.normalize(augment_mmaps(10096, 10097))["__execution_order__"],
                         ["augment_mmaps: file.managed", "augment_mmaps: cmd.run"])
        self.assertEqual(render.normalize(augment_mmaps(10097, 10096))["__execution_order__"],
                         ["augment_mmaps: cmd.run", "augment_mmaps: file.managed"])

    def test_normalize_keeps_explicit_order(self):
        # Salt numbers states from 10000 on; lower or named orders come from the states
        highstate = {"a": {"cmd": ["run", {"order": "last"}]}, "b": {"cmd": ["run", {"order": 1}]},
                     "c": {"cmd": ["run", {"order": 10001}]}}
        normalized = render.normalize(highstate)
        self.assertEqual({k: v for k, v in normalized.items() if k != "__execution_order__"},
                         {"a": {"cmd": ["run", {"order": "last"}]}, "b": {"cmd": ["run", {"order": 1}]},
                          "c": {"cmd": ["run"]}})

    def test_render_writes_json_per_combination(self):
        results = self.render(matrix.Combination("head", "minion", "sles15sp7"), fake_renderer)
        self.assertEqual(results, {"head/minion/sles15sp7": "ok"})
        output = self.out / "head/minion/sles15sp7.json"
        rendered = json.loads(output.read_text())
        grains = rendered["grains_state"]["test"][1]["grains"]
        self.assertEqual((grains["osrelease"], grains["product_version"]), ("15.7", "head"))
        self.assertNotIn("__env__", rendered["grains_state"])
        self.assertTrue(output.read_text().endswith("\n"))

    def test_render_writes_error_file_on_failure(self):
        results = self.render(matrix.Combination("head", "minion", "debian12"), fake_renderer)
        self.assertEqual(results, {"head/minion/debian12": "error"})
        error = (self.out / "head/minion/debian12.error").read_text()
        self.assertIn("Rendering SLS 'base:repos.os' failed", error)
        self.assertFalse((self.out / "head/minion/debian12.json").exists())

    def test_render_provides_command_stubs(self):
        # States run nmcli while rendering (default/network.sls), which CI runners lack
        results = self.render(matrix.Combination("head", "minion", "slmicro61"), nmcli_renderer)
        self.assertEqual(results, {"head/minion/slmicro61": "ok"})
        rendered = json.loads((self.out / "head/minion/slmicro61.json").read_text())
        self.assertEqual(rendered["connection"]["cmd"][1]["name"], "Wired connection 1")

    def test_render_times_out(self):
        results = self.render(matrix.Combination("head", "minion", "sles15sp7"), hanging_renderer, timeout=1)
        self.assertEqual(results, {"head/minion/sles15sp7": "error"})
        self.assertIn("timed out", (self.out / "head/minion/sles15sp7.error").read_text())

    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            code = render.main(["salt", str(self.out), "--jobs", "1", *args], renderer=fake_renderer)
        return code, stdout.getvalue()

    def test_strict_fails_on_render_errors(self):
        code, stdout = self.run_main("--strict", "--only", "head/minion/sles15sp7", "head/minion/debian12")
        self.assertEqual(code, 1)
        self.assertIn("::error title=Salt render failed::head/minion/debian12", stdout)
        self.assertIn("Rendering SLS 'base:repos.os' failed", stdout)

    def test_errors_do_not_fail_without_strict(self):
        code, _ = self.run_main("--only", "head/minion/debian12")
        self.assertEqual(code, 0)

    def test_only_rejects_unknown_combinations(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_main("--only", "head/minion/sles99")

    def test_rerender_replaces_previous_result(self):
        # A stale .json next to a new .error would hide the failure in the report
        ok = matrix.Combination("head", "minion", "sles15sp7")
        self.render(ok, fake_renderer)
        self.render(ok, crashing_renderer)
        self.assertEqual(sorted(p.name for p in (self.out / "head/minion").iterdir()), ["sles15sp7.error"])
        self.render(ok, fake_renderer)
        self.assertEqual(sorted(p.name for p in (self.out / "head/minion").iterdir()), ["sles15sp7.json"])

    def write_stale_results(self):
        write_tree(self.out, {"head/minion/removed-os.json": "{}", "removed-version/minion/sles15sp7.error": "boom\n"})

    def test_pruning_render_removes_combinations_not_in_the_matrix(self):
        # Results of OSes or product versions removed from matrix.yaml would stay in the report
        self.write_stale_results()
        self.render(matrix.Combination("head", "minion", "sles15sp7"), fake_renderer, prune=True)
        files = sorted(p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file())
        self.assertEqual(files, ["head/minion/sles15sp7.json"])
        self.assertFalse((self.out / "removed-version").exists())

    def test_partial_render_keeps_other_results(self):
        self.write_stale_results()
        self.render(matrix.Combination("head", "minion", "sles15sp7"), fake_renderer)
        self.assertTrue((self.out / "head/minion/removed-os.json").exists())

    def test_cli_prunes_only_without_only(self):
        self.write_stale_results()
        self.run_main("--only", "head/minion/sles15sp7")
        self.assertTrue((self.out / "head/minion/removed-os.json").exists())
        self.run_main()
        self.assertFalse((self.out / "head/minion/removed-os.json").exists())
        self.assertEqual(len(list(self.out.rglob("*.json"))) + len(list(self.out.rglob("*.error"))),
                         len(matrix.combinations()))

    def test_render_reports_unexpected_exceptions(self):
        results = self.render(matrix.Combination("head", "minion", "sles15sp7"), crashing_renderer)
        self.assertEqual(results, {"head/minion/sles15sp7": "error"})
        self.assertIn("KeyError: 'pillar'", (self.out / "head/minion/sles15sp7.error").read_text())


def write_tree(root, files):
    for path, content in files.items():
        target = Path(root, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)


STATE_A = json.dumps({"repo": {"pkgrepo": ["managed", {"baseurl": "http://a"}]}}, indent=2) + "\n"
STATE_B = json.dumps({"repo": {"pkgrepo": ["managed", {"baseurl": "http://b"}]}}, indent=2) + "\n"


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.base, self.head = self.tmp / "base", self.tmp / "head"

    def run_report(self, cap=report.SUMMARY_CAP, refs=None):
        results = report.compare(self.base, self.head)
        total = report.count_combinations(self.head)
        return results, report.summary(results, total, cap, report.product_versions_in(self.head), refs)

    def run_main(self, *extra):
        """Run the CLI like CI does, capturing what it prints (annotations must not leak into CI logs)."""
        out = self.tmp / "summary.md"
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            code = report.main([str(self.base), str(self.head), "--summary", str(out),
                                "--diff", str(self.tmp / "full.diff"), *extra])
        return code, out.read_text(), stdout.getvalue()

    def test_no_changes_single_line(self):
        write_tree(self.base, {"head/minion/sles15sp7.json": STATE_A, "5.1-nightly/minion/sles15sp7.json": STATE_A})
        write_tree(self.head, {"head/minion/sles15sp7.json": STATE_A, "5.1-nightly/minion/sles15sp7.json": STATE_A})
        results, text = self.run_report()
        self.assertEqual(results, [])
        self.assertIn("✅ **No rendered changes** in 2 combinations", text)
        self.assertNotIn("<details>", text)

    def test_verdict_counts_and_affected_versions(self):
        write_tree(self.base, {f"{pv}/minion/sles15sp7.json": STATE_A for pv in ("5.1-nightly", "head", "5.2-released")})
        write_tree(self.head, {"5.1-nightly/minion/sles15sp7.json": STATE_B, "head/minion/sles15sp7.json": STATE_B,
                               "5.2-released/minion/sles15sp7.json": STATE_A})
        results, text = self.run_report()
        self.assertEqual([(r.path, r.status) for r in results],
                         [("5.1-nightly/minion/sles15sp7", "changed"), ("head/minion/sles15sp7", "changed")])
        self.assertIn("✏️ **2 changed** of 3 combinations, affecting 5.1-nightly, head", text)

    def test_grid_has_a_row_per_role_and_os_and_a_column_per_version(self):
        write_tree(self.base, {"5.1-nightly/minion/sles15sp7.json": STATE_A, "head/minion/sles15sp7.json": STATE_A})
        write_tree(self.head, {"5.1-nightly/minion/sles15sp7.json": STATE_B, "head/minion/sles15sp7.json": STATE_A})
        _, text = self.run_report()
        self.assertIn("| | 5.1-nightly | head |", text)
        self.assertIn("| minion sles15sp7 | ✏️ |  |", text)

    def test_diff_group_names_states_and_condenses_combinations(self):
        files = {f"5.1-nightly/minion/{os_name}.json": STATE_A for os_name in ("sles15sp6", "sles15sp7")}
        write_tree(self.base, files)
        write_tree(self.head, {path: STATE_B for path in files})
        _, text = self.run_report()
        self.assertEqual(text.count("<details>"), 1)
        self.assertIn("<code>repo</code>", text)
        self.assertIn("- 5.1-nightly: minion on sles15sp6, sles15sp7", text)
        self.assertIn("changed on 2 combinations", text)
        self.assertIn('-      "baseurl": "http://a"', text)
        self.assertIn('+      "baseurl": "http://b"', text)

    def test_condensed_combinations_say_all_product_versions(self):
        self.assertEqual(report.describe(["a/minion/sles15sp7", "b/minion/sles15sp7", "b/minion/sles15sp6"], ["a", "b"]),
                         ["all product versions: minion on sles15sp7", "b: minion on sles15sp6"])

    def test_condensed_combinations_merge_roles_of_the_same_versions(self):
        paths = ["a/minion/sles15sp7", "a/build_host/sles160", "b/minion/sles15sp7", "b/build_host/sles160"]
        self.assertEqual(report.describe(paths, ["a", "b", "c"]), ["a, b: minion on sles15sp7; build_host on sles160"])

    def test_newly_failing_sets_exit_code_and_shows_reason(self):
        write_tree(self.base, {"head/minion/sles15sp7.json": STATE_A})
        write_tree(self.head, {"head/minion/sles15sp7.error": "Rendering SLS 'base:repos.os' failed: boom\nmore\n"})
        code, text, stdout = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("❌ **1 no longer renders**", text)
        self.assertIn("| minion sles15sp7 | ❌ |", text)
        self.assertIn("Rendering SLS 'base:repos.os' failed: boom", text.split("<summary>")[1].split("</summary>")[0])
        self.assertIn("::error", stdout)

    def test_still_failing_does_not_fail_and_stays_out_of_the_grid(self):
        write_tree(self.base, {"head/minion/sles15sp7.error": "boom\n", "5.1-nightly/minion/sles15sp7.json": STATE_A})
        write_tree(self.head, {"head/minion/sles15sp7.error": "boom\n", "5.1-nightly/minion/sles15sp7.json": STATE_B})
        code, text, _ = self.run_main()
        self.assertEqual(code, 0)
        grid, failures = text.split("Already failing on the base branch")
        # Columns 5.1-nightly and head: the head cell stays empty
        self.assertIn("| minion sles15sp7 | ✏️ |  |", grid)
        self.assertIn("head: minion on sles15sp7", failures)

    def test_failing_differently_reported_with_both_errors(self):
        write_tree(self.base, {"head/minion/debian12.error": "error X\n"})
        write_tree(self.head, {"head/minion/debian12.error": "error X\nerror Y\n"})
        code, text, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("🔁 **1 fails differently**", text)
        self.assertIn("| minion debian12 | 🔁 |", text)
        self.assertIn("+error Y", text)

    def test_fixed_reported(self):
        write_tree(self.base, {"head/minion/sles15sp7.error": "boom\n"})
        write_tree(self.head, {"head/minion/sles15sp7.json": STATE_A})
        results, text = self.run_report()
        self.assertEqual([r.status for r in results], ["fixed"])
        self.assertIn("✅ **1 fixed**", text)
        self.assertIn("| minion sles15sp7 | ✅ |", text)

    def test_footer_names_compared_commits(self):
        write_tree(self.base, {"head/minion/sles15sp7.json": STATE_A})
        write_tree(self.head, {"head/minion/sles15sp7.json": STATE_B})
        _, text = self.run_report(refs=("abc1234", "def5678"))
        self.assertIn("changed on 1 combination (", text)
        self.assertIn("Compared `abc1234` (base) with `def5678` (pull request)", text)
        self.assertIn("`salt-render-diff` artifact", text)

    def test_summary_truncated_below_cap(self):
        files = {f"head/minion/os{i}.json": json.dumps({"s": list(range(i * 50, i * 50 + 50))}, indent=2)
                 for i in range(40)}
        write_tree(self.base, files)
        write_tree(self.head, {path: content.replace("1", "7") for path, content in files.items()})
        _, text = self.run_report(cap=20000)
        self.assertLessEqual(len(text.encode()), 20000)
        self.assertIn("truncated", text)

    def write_ordered(self, root, order, extra=None):
        states = {name: {"test": ["nop"]} for name in order}
        states.update(extra or {})
        write_tree(root, {"head/minion/sles15sp7.json": json.dumps({**states, "__execution_order__": order}, indent=2)})

    def test_swapped_states_reported_as_execution_order_change(self):
        self.write_ordered(self.base, ["install_dbus_uuidgen", "systemd_machine_id"])
        self.write_ordered(self.head, ["systemd_machine_id", "install_dbus_uuidgen"])
        results, text = self.run_report()
        self.assertEqual([r.status for r in results], ["changed"])
        self.assertIn("--- execution order (base)", results[0].diff)
        self.assertIn("<code>execution order</code>", text)

    def test_added_state_is_not_an_execution_order_change(self):
        self.write_ordered(self.base, ["a", "b"])
        self.write_ordered(self.head, ["a", "new", "b"])
        results, _ = self.run_report()
        self.assertIn("--- new (base)", results[0].diff)
        self.assertNotIn("execution order", results[0].diff)
        self.assertNotIn("__execution_order__", results[0].diff)

    def test_shared_state_change_shown_once(self):
        # Both combinations change repo the same way, only sles15sp7 also changes other
        def state(url, other):
            return json.dumps({"repo": {"pkgrepo": [{"baseurl": url}]}, "other": {"test": [other]}}, indent=2)
        write_tree(self.base, {"head/minion/sles15sp6.json": state("http://a", "x"),
                               "head/minion/sles15sp7.json": state("http://a", "x")})
        write_tree(self.head, {"head/minion/sles15sp6.json": state("http://b", "x"),
                               "head/minion/sles15sp7.json": state("http://b", "y")})
        _, text = self.run_report()
        self.assertEqual(text.count('+      "baseurl": "http://b"'), 1)
        self.assertIn("<code>repo</code> changed on 2 combinations", text)
        self.assertIn("<code>other</code> changed on 1 combination (", text)
        self.assertEqual(text.count("<details>"), 2)

    def test_diff_names_changed_state(self):
        before = json.dumps({"repo": {"pkgrepo": [{"baseurl": "http://a"}]}, "other": {"test": ["nop"]}}, indent=2)
        after = json.dumps({"repo": {"pkgrepo": [{"baseurl": "http://b"}]}, "other": {"test": ["nop"]}}, indent=2)
        write_tree(self.base, {"head/minion/sles15sp7.json": before})
        write_tree(self.head, {"head/minion/sles15sp7.json": after})
        results, _ = self.run_report()
        self.assertIn("--- repo (base)", results[0].diff)
        self.assertNotIn("other", results[0].diff)

    def test_identical_state_changes_grouped_despite_offsets(self):
        padding = {f"pad{i}": {"test": ["nop"]} for i in range(30)}
        base_small = {"repo": {"pkgrepo": [{"baseurl": "http://a"}]}}
        write_tree(self.base, {"head/minion/sles15sp6.json": json.dumps(base_small, indent=2),
                               "head/minion/sles15sp7.json": json.dumps({**padding, **base_small}, indent=2)})
        change = {"repo": {"pkgrepo": [{"baseurl": "http://b"}]}}
        write_tree(self.head, {"head/minion/sles15sp6.json": json.dumps(change, indent=2),
                               "head/minion/sles15sp7.json": json.dumps({**padding, **change}, indent=2)})
        _, text = self.run_report()
        self.assertEqual(text.count("<details>"), 1)

    def test_full_diff_written(self):
        write_tree(self.base, {"head/minion/sles15sp7.json": STATE_A})
        write_tree(self.head, {"head/minion/sles15sp7.json": STATE_B})
        self.run_main()
        full = (self.tmp / "full.diff").read_text()
        self.assertIn("### head/minion/sles15sp7", full)
        self.assertIn("+++ repo (pr)", full)


if __name__ == "__main__":
    unittest.main()
