# Run a governed CodeAct workflow

Call MCP `execute_operation` with `capabilityId: "execute_gis_code"`, a stable `operationKey`, and the current task's `authorizationScope`. In `arguments`, supply the Python `code`, the exact `inputPaths` and new `outputPaths`, and the `allowedTools` used by the script. The companion RPC also accepts `execute_gis_code` directly. `describe_capability` lists the installed interface, admitted tools, and budget options.

The compute interpreter supports literals, arithmetic, conditions, loops, comprehensions, selected pure standard-library operations and the typed `gis` proxy. For a staged workflow with `fixture.gdb/stations` and the new output `fixture.gdb/buffers`, grant `Buffer_analysis` and use:

```python
source = "fixture.gdb/stations"
target = "fixture.gdb/buffers"
gis.gp("Buffer_analysis", [source, target, "10 Meters"], target)
observed = gis.verify(target)
gis.emit_result({"features": observed["count"], "wkid": observed["wkid"]})
```

GIS observations carry untrusted-data provenance through calculations, indexing, formatting and report assembly. Keep tool names, dataset paths and authorization in the caller's declared task. The broker rejects tainted arguments or data-dependent control in authority-bearing GIS calls. Numerical summaries and text can be emitted as bounded JSON artifacts. Use the artifact URI to read back the report. The SQLite job receipt records the original scope and step outcomes independently of the report.

The AST check is the first shape defense. The interpreter evaluates a bounded Python subset in a separate process with an isolated standard library and only `SystemRoot` in its environment. The trusted Node broker owns mount admission, allowed tool signatures, output reservations, GP dispatch and persistence. Windows attaches the compute process to a one-process Job Object before resuming it, with a memory limit and kill-on-close. The launcher's wall-clock timer and the Job Object bound compute lifetime.

The preferred `windows_appcontainer` identity adds a Windows AppContainer token with zero capabilities. On a host where that token cannot launch, the `windows_restricted_job_object` fallback inherits the launcher token and depends on the interpreter and broker for file and network mediation. The receipt records the identity and the reason for falling back. Set `strictAppContainer: true` on the request or in the deployment's `codeAct` configuration when OS file and network isolation is required. Set `ARCGIS_PRO_AGENT_ENABLE_CODEACT=false` or `codeAct.enabled: false` to disable the capability.

An interrupted GP write can leave staged effects. Its job reports `outcome_unknown` and keeps the affected resources quarantined until the operator checks and reconciles them. A stable operation key returns the existing job receipt after a lost response.
