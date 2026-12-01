# Salt render diff

On every pull request, the `Salt render diff across product versions` job in
[ci-validation.yml](../../ci-validation.yml) renders the Salt highstate for every
product version × role × OS combination, on the pull request and on `master`, and
shows the differences in the job summary.

The report lists the affected product versions, the changed combinations per product
version, and the diff per Salt state (identical changes are shown once). The job fails
only when a combination does not render anymore; the full renders are in the
`salt-render-diff` artifact.

Pull requests that do not change `salt/` or this tooling skip the rendering.

The required `Validate Salt states` job renders the whole matrix of the pull request with
`--strict`: it fails on any render error, also an already existing one.

## Adding or removing an OS, a product version or a role

Everything is in [matrix.yaml](matrix.yaml):

- **Add an OS**: add a line under `os_profiles`. It is rendered as a minion automatically
  (`minion: all`); to also render it as a build host, server or proxy, add its name to
  that role under `roles`.

  ```yaml
  sles162: {os: SUSE, os_family: Suse, osfullname: SLES, osrelease: "16.2", oscodename: SUSE Linux Enterprise Server 16.2}
  ```

  Use the grains Salt reports on a real system (`salt-call --local grains.items`),
  as the states branch on them. Grains the matrix does not set come from the system
  rendering the states (the CI runner), so add the ones the states branch on. `osrelease` must be quoted. Optional: `cpuarch`
  (default `x86_64`) and `transactional` (default `false`, `true` for the Micro OSes).
- **Remove an OS**: delete its line, and its name under `roles`.
- **Add or remove a product version**: edit `product_versions`.
- **Add a role**: add it under `roles` and its grains under `role_grains`. When it is a
  variant of a Salt role (like `evil_minion`, a minion with `evil_minion_count`), set the
  Salt roles with `roles` in its grains.

Mistakes such as an unquoted release, a missing grain or a role using an unknown OS are
reported when loading the matrix, so the job fails with a clear message.

## Running it locally

The tooling is tested with Python 3.12 (also pinned in the workflow) and the Salt version
pinned in `requirements.txt`. Salt depends on `timelib`, which has no wheels and is compiled
during installation, so a compiler is needed: the easiest is a container with the full
Python image. From the repository root, to compare your branch with `master`:

```bash
git worktree add ../sumaform-base master
mkdir -p ../sumaform-rendered
podman run --rm -v "$PWD":/pr:ro -v "$PWD/../sumaform-base":/base:ro -v "$PWD/../sumaform-rendered":/rendered \
  -w /pr/.github/workflows/ci-validation docker.io/library/python:3.12 sh -c '
    pip install -q --root-user-action=ignore -r salt_render/requirements.txt &&
    python -m salt_render.render /pr/salt /rendered/pr &&
    python -m salt_render.render /base/salt /rendered/base &&
    python -m salt_render.report /rendered/base /rendered/pr --summary /rendered/summary.md --diff /rendered/full.diff'
```

`../sumaform-rendered/summary.md` then contains the same report as the CI job (on macOS,
the paths must be below your home directory to be mounted). `--only head/minion/sles15sp7`
renders a single combination, `--strict` exits with 1 when a combination does not render.
A render of the whole matrix replaces the previous results in the output directory, a render
with `--only` updates them.

The unit tests do not need Salt: `python3 -m unittest discover -s .github/workflows/ci-validation`
(PyYAML required).

## Files

- `matrix.yaml`: the combinations and their grains
- `matrix.py`: loads and validates the matrix
- `render.py`: renders the combinations with the Salt Python API, in parallel
- `report.py`: compares two renders and writes the summary
- `stubs/`: commands some states run while rendering, missing on CI runners (`nmcli`)
- `requirements.txt`: Salt and PyYAML versions, in CI and locally. To bump Salt, render with
  the old and the new version and check the output is identical or the changes are expected
