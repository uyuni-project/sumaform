"""Render the Salt highstate of every matrix combination.

Usage: python3 -m salt_render.render <salt dir> <output dir> [--jobs N] [--only PV/ROLE/OS ...]

Writes <output dir>/<product version>/<role>/<os>.json with the normalized highstate,
or <...>.error with the error when rendering fails.

The states are rendered with the Salt Python API, in worker processes that load Salt
only once: the same result as 'salt-call state.show_highstate', several times faster.
"""
import argparse
import json
import os
import signal
import sys
import tempfile
import traceback
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from salt_render import matrix

# Commands some states run while rendering, missing on CI runners (e.g. nmcli)
STUBS_DIR = Path(__file__).resolve().parent / "stubs"
# Salt numbers the states in their file order from this value on (state_auto_order)
AUTO_ORDER_START = 10000
# Seconds a single render may take, rendering normally takes less than a second
RENDER_TIMEOUT = 300


class RenderError(Exception):
    """The states do not render, e.g. because of a Jinja error."""


def _is_auto_order(item):
    """True for the order Salt adds itself, which changes whenever a state is added before."""
    return (isinstance(item, dict) and list(item) == ["order"]
            and isinstance(item["order"], int) and item["order"] >= AUTO_ORDER_START)


# Key of the execution sequence in a rendered combination, not a state ID
EXECUTION_ORDER = "__execution_order__"


def normalize(highstate):
    """Drop what does not come from the states themselves, to keep diffs readable.

    Salt numbers each function of each state in definition order, and runs them in that order
    unless requisites say otherwise. The numbers shift whenever a state is added before, so they
    are replaced by the sequence of "<state ID>: <module>.<function>" entries, under EXECUTION_ORDER.
    """
    normalized = {}
    auto_orders = {}
    for state_id, state in highstate.items():
        normalized[state_id] = {}
        for key, value in state.items():
            if key == "__env__":
                continue
            if isinstance(value, list):
                function = next((item for item in value if isinstance(item, str)), "")
                for item in value:
                    if _is_auto_order(item):
                        auto_orders[f"{state_id}: {key}.{function}"] = item["order"]
                value = [item for item in value if not _is_auto_order(item)]
            normalized[state_id][key] = value
    normalized[EXECUTION_ORDER] = sorted(auto_orders, key=lambda entry: (auto_orders[entry], entry))
    return normalized


_SYSTEM_GRAINS = None


def render_with_salt(salt_dir, grains):
    """Compile the highstate like 'salt-call --local state.show_highstate' with these grains on top."""
    global _SYSTEM_GRAINS
    import salt.config
    import salt.loader
    import salt.state
    # Salt sets its own warning filters on import, its deprecation warnings would flood the output
    warnings.filterwarnings("ignore", category=DeprecationWarning)

    with tempfile.TemporaryDirectory(prefix="salt-render-") as root_dir:
        Path(root_dir, "minion").write_text(f"root_dir: {root_dir}\nid: sumaform-test\nfile_client: local\n")
        opts = salt.config.minion_config(f"{root_dir}/minion")
        opts["file_roots"] = {"base": [salt_dir]}
        if _SYSTEM_GRAINS is None:
            _SYSTEM_GRAINS = salt.loader.grains(opts)
        opts["grains"] = {**_SYSTEM_GRAINS, **grains}
        highstate = salt.state.HighState(opts)
        try:
            compiled = highstate.compile_highstate()
        finally:
            highstate.destroy()
    # Rendering errors come back as a list of messages instead of a dict of states
    if not isinstance(compiled, dict):
        raise RenderError("\n".join(str(error) for error in compiled))
    return compiled


def _timeout(signum, frame):
    raise TimeoutError


def _init_worker():
    os.environ["PATH"] = f"{STUBS_DIR}{os.pathsep}{os.environ.get('PATH', '')}"
    signal.signal(signal.SIGALRM, _timeout)


def _render_one(salt_dir, out_dir, combo, renderer, timeout):
    target = Path(out_dir, combo.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # A previous result left next to the new one would mislead the report
    for suffix in (".json", ".error"):
        target.with_suffix(suffix).unlink(missing_ok=True)
    signal.alarm(timeout)
    try:
        highstate = normalize(renderer(salt_dir, matrix.grains_for(combo)))
    except RenderError as error:
        message = str(error)
    except TimeoutError:
        # e.g. a command run while rendering that waits forever
        message = f"Rendering timed out after {timeout} seconds"
    except Exception:
        message = traceback.format_exc()
    else:
        target.with_suffix(".json").write_text(json.dumps(highstate, indent=2, sort_keys=True) + "\n")
        return combo.path, "ok"
    finally:
        signal.alarm(0)
    target.with_suffix(".error").write_text(message.rstrip() + "\n")
    return combo.path, "error"


def _prune(out_dir, combos):
    """Remove the results of combinations not rendered anymore, e.g. an OS removed from the matrix."""
    expected = {combo.path for combo in combos}
    for result in Path(out_dir).rglob("*"):
        if result.suffix in (".json", ".error") and result.relative_to(out_dir).with_suffix("").as_posix() not in expected:
            result.unlink()
    for directory in sorted(Path(out_dir).rglob("*"), reverse=True):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


def render(salt_dir, out_dir, combos=None, jobs=None, renderer=render_with_salt, timeout=RENDER_TIMEOUT,
           prune=False):
    """Render the given combinations (all by default), return {path: "ok" | "error"}.

    With prune, results of other combinations already in out_dir are removed, so that out_dir only
    holds the given combinations: use it when rendering the whole matrix into a reused directory.
    """
    salt_dir = str(Path(salt_dir).resolve())
    out_dir = str(Path(out_dir).resolve())
    combos = matrix.combinations() if combos is None else combos
    if prune and Path(out_dir).is_dir():
        _prune(out_dir, combos)
    with ProcessPoolExecutor(max_workers=jobs or os.cpu_count(), initializer=_init_worker) as pool:
        futures = [pool.submit(_render_one, salt_dir, out_dir, combo, renderer, timeout) for combo in combos]
        return dict(future.result() for future in futures)


def main(argv=None, renderer=render_with_salt):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("salt_dir")
    parser.add_argument("out_dir")
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--only", nargs="*", metavar="PV/ROLE/OS", help="render only these combinations")
    parser.add_argument("--strict", action="store_true", help="exit with 1 when a combination does not render")
    args = parser.parse_args(argv)

    combos = matrix.combinations()
    if args.only:
        unknown = sorted(set(args.only) - {combo.path for combo in combos})
        if unknown:
            parser.error(f"unknown combinations (see matrix.yaml): {', '.join(unknown)}")
        combos = [combo for combo in combos if combo.path in args.only]
    # A full render replaces the previous one, a partial one updates it
    results = render(args.salt_dir, args.out_dir, combos, args.jobs, renderer, prune=not args.only)
    errors = sorted(path for path, status in results.items() if status == "error")
    print(f"Rendered {len(results)} combinations into {args.out_dir}, {len(errors)} failed")
    for path in errors:
        if args.strict:
            print(f"::error title=Salt render failed::{path}")
            print(Path(args.out_dir, path).with_suffix(".error").read_text())
        else:
            print(f"  failed: {path}")
    return 1 if args.strict and errors else 0


if __name__ == "__main__":
    sys.exit(main())
