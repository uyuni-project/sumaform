# deploy_report

Reports where the time of a `tofu apply` (or `terraform apply`) went: the critical path, the slowest resources, how long the parallelism limit was reached, which resources waited for a free slot, and the slowest Salt states and retries of the hosts.

It needs the `python3` of SLES 15 (3.6) or newer, and no module.

## Inputs

| Option | What | How to get it |
|---|---|---|
| `--timings FILE` | the start and the end of the operation on each resource, with the time they were received | `terracumber-cli --timings-file FILE ...` (uyuni-project/terracumber#77) |
| `--log FILE` | the output of the apply, with a timestamp in front of each line | the console of Jenkins, or `tofu apply ... \| awk '{ print strftime("[%Y-%m-%dT%H:%M:%S%z]"), $0; fflush() }' \| tee FILE` |
| `--folder DIR` | the folder of a build: a report for each `<name>-timings.jsonl` in it, with `<name>.log` (the Salt output) and `<name>-graph.dot.gz` or else `<name>-graph.dot` (the graph) next to it, when they are there | written next to it as `<name>-deploy-report.txt` and printed; the Jenkins pipelines run it at the end of a job |
| `--graph FILE` | the dependencies between the resources, plain or compressed with gzip (known by its content, not by its name) | `tofu graph > FILE` in the folder of the configuration (optional); with Terraform, `terraform graph -type=plan > FILE` (its default output, a simplified graph, is read too, but `-type=plan` is the one that all versions print the same way). A graph that cannot be read, or without a dependency, is a `NOTE` in the report, which goes on without it |
| `--parallelism N` | the limit given to `tofu apply` (default of tofu: 10) | `--parallelism` of `terracumber-cli`, `deploy_parallelism` in Jenkins |

Give `--timings`, `--log` or `--folder`. With `--log`, the Salt output printed by the provisioning of the hosts is read too. With `--timings` and `--log`, or with `--folder` (the log of the deployment next to the timings file, `sumaform.log` for `sumaform-timings.jsonl`), the log is read for its Salt output only: its times, its plan and its end are not used, the ones of the timings file are. This holds when the timings file has no event as well: the report is then `No resource operation found.` (and the Salt section), not the operations of the log.

## Example

```
tools/deploy_report/deploy_report.py --log deploy.log --graph graph.dot --parallelism 10
```
```
Apply report
  Resources: 24 created
  First resource start to last resource end: 7m0s
  From the plan to "Apply complete": 7m0s

Slowest resources (duration reported by terraform):
     5m24s  created    cucumber_testsuite.server_containerized[0].terraform_data.provisioning[0]
     4m22s  created    cucumber_testsuite.controller.terraform_data.provisioning[0]
       ...

Operations in flight:
  at most 8 at the same time
  the limit of 10 was reached 0% of the time

Critical path (each one starts after its latest dependency (from the graph)):
     0s -   22s       22s  created    cucumber_testsuite.base.base_backend.libvirt_volume.volumes["opensuse160o"]
    22s -   23s        1s  created    cucumber_testsuite.server_containerized[0].libvirt_cloudinit_disk.cloudinit_disk[0]
    23s -   57s       34s  created    cucumber_testsuite.server_containerized[0].libvirt_domain.domain[0]
    57s - 6m21s     5m24s  created    cucumber_testsuite.server_containerized[0].terraform_data.provisioning[0]
  6m21s -  7m0s       39s  created    cucumber_testsuite.proxy_containerized[0].terraform_data.provisioning[0]

Waits after the dependencies were done: none over 1 s

Salt highstates (5 hosts, the slowest 2 shown):
  cucumber_testsuite.server_containerized[0]: 141 states, 5m2s, 1 highstate; provisioning 5m24s, of which 22s outside Salt
         2m41s  mgradm_install
         1m29s  scc_data_refresh
           ...
  ...
```

## How to read it

- **The action:** a resource that is replaced (a taint, or `create_before_destroy`) has two operations, the destruction and the creation. Each line says which one it is: `created`, `destroyed`, `modified`.
- **Critical path:** the chain of operations that decided the end of the apply. Shorten what is on it, the rest does not matter. With `--graph`, each one starts after its latest dependency. Without it, after the operation which ended right before it started, which is a dependency or the one that freed a slot, and the report cannot tell which. The predecessor of an operation always started before it: operations with the same time (the times of an output that was buffered) are not predecessors of each other.
- **What is destroyed:** with `--graph`, the dependencies are the other way round than for a creation: a resource is destroyed after the resources that depend on it, destroyed or modified to stop using it (the domain, then the volume it uses), so that wait is not shown as a wait for a free slot. A replacement destroys the object, then creates the new one; with `create_before_destroy` the old object (`(deposed object ...)`) is destroyed last, after the new one and after what depends on it was changed or destroyed, and what depends on the resource waits for the new object, not for the old one.
- **Waited after all its dependencies were done:** with `--graph`, resources that started long after everything they depend on had ended: they waited for a free slot, so `--parallelism` is too low for them. A resource that depends on no other resource of the apply is compared with the start of the apply (two independent volumes with `--parallelism 1`: the second one waited for the first). A resource that is not applied (a count of 0) is skipped over, what it depends on counts.
- **Operations in flight:** the times of a log have a resolution of one second, so a fast resource starts and ends at the same time. It counts as in flight with what lasts, when there is a free slot for it (not above the limit), but not with the other fast ones of the same second. What ends at the time another starts is not in flight with it.
- **Module instances:** the graph has no index, so its dependencies are those of every instance of a module (`count`, `for_each`). The report keeps only the dependencies that are in the same instance of the modules the two resources share: `module.h["a"]` does not wait for `module.h["b"]`. The key can have a `]`, dots, spaces or escaped quotes. A resource that is applied only in another instance is skipped over like one that is not applied (what it depends on counts), in both directions (what is created, what is destroyed). A dependency in another module is as the graph says.
- **The limit was reached N% of the time:** a high value, together with waits, means that raising the parallelism would shorten the apply.
- **Start lines:** terraform prints the id in the start of what it modifies or destroys, or else its name or its tag Name (`Modifying... [id=abc]`, `[name=abc]`, `[tags.Name=abc]`): all of them are starts.
- **PARTIAL:** an apply that failed or was interrupted has operations that started and never ended. They are kept, not dropped: the line `Resources:` counts them as `not finished`, the section `Not finished` lists them with the time they ran until the last line of the input, and they count in the time from the first start, in the operations in flight and in the critical path (marked `(not finished)`: it is usually the failed one). The numbers are those of a partial apply, not of a whole one. An input without timestamps lists them without a time.
- **The provisioning of a host, with or without an index:** the backends without a `count` on the provisioning (feilong, ssh) print `...terraform_data.provisioning (remote-exec)` with no `[0]`: their Salt output is read, and the host has no index in its name. A log cut during a provisioning, with Salt states and no line of terraform about an operation, still gives the Salt section (after `No resource operation found.`).
- **NOTE about retries:** a resource that starts again before the first attempt ended was retried (the salt-shaker pipeline retries the provisioning against the same timings file, which is appended to). The first attempt is not replaced: it is listed in the section `Retried attempts` with the time it ran until the new start, counted as `retried` in `Resources:`, in the time, in the operations in flight and in the critical path (`(not finished: started again)`). With `--graph`, a retry follows the attempt before it, also for a destruction and for the old object of a replacement (not a wait for a free slot). The Salt output of all the attempts is in the log and cannot be told apart: for a retried provisioning, or a host with a run that did not finish (appended inputs), the report gives the time of the runs that ended and says why, but not the time outside Salt.
- **NOTE about an input that begins in the middle:** a log captured partway through an apply has completions whose start is not in it. They are listed with their durations and counted in `Resources:`, but not in the operations in flight (it is not known when they were), so the peak and the time at the limit are those of the operations whose start is known.
- **WARNING about the times:** when the times of the log differ from the durations terraform reports, the output was buffered on its way (a pipe, a filter, a console that stamps the lines when it receives them) and the times, and so the critical path, cannot be trusted. The durations of the slowest resources and of the Salt states still can. Use `--timings` or a log produced as above.
- **Salt:** for the slowest hosts, the time of their highstates, how much of the provisioning is outside Salt (connecting, copying files, the scripts run by terraform: the provisioning minus the time of the highstates, from their summaries `Total run time`, so also when the log begins in the middle of one; when the inputs were appended to (the same deployment run again), the runs are added (`provisioning 3m20s in 2 runs`); when the log ends before the summary of the last highstate (also right after the start of the next one), or has none, the report says it does not tell), and their slowest states (`--states`, 5 by default). A state that runs in several highstates of a host (a first one to prepare it, then the real one) is listed once, with the sum of its times and `(N runs)`. Then the states whose first attempt failed and was retried (each retry waits its interval). A host is one instance of a provisioning: a module with a quantity of 2 gives two hosts, shown with the index of their provisioning (`name[0]`, `name[1]`), and so do the modules with a count or a key (the dots of a key, `module.m["api.example"]`, are not separators of the name).

## Tests

```
cd tools/deploy_report && python3 -m unittest
```
