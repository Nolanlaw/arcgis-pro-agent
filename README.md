<div align="center">

# ArcGIS Pro Agent

**A transactional, sandboxed, four-lane spatial agent platform for ArcGIS Pro (`MCP 2026-07-28`)**

[![Visibility: Private Preview](https://img.shields.io/badge/Visibility-Private%20Preview-slate?style=flat-square)](#license--notices)
[![License: All Rights Reserved](https://img.shields.io/badge/License-All%20Rights%20Reserved-critical?style=flat-square)](LICENSE)
[![ArcGIS Pro 3.7 Verified](https://img.shields.io/badge/ArcGIS%20Pro-3.7%20Verified-0079C1?style=flat-square)](docs/BENCHMARK.md)
[![MCP 2026-07-28](https://img.shields.io/badge/MCP-2026--07--28-6E56CF?style=flat-square)](docs/SOTA-ARCHITECTURE.md)
[![Tests: 223 Node + 87 Python](https://img.shields.io/badge/Tests-223%20Node%20%2B%2087%20Python-2EA043?style=flat-square)](docs/BENCHMARK.md)

**English** | [简体中文](README.zh-CN.md)

[Why This](#-why-this-vs-naive-arcgis-mcp-wrappers) · [Benchmarks](#-verified-benchmarks-arcgis-pro-37) · [Architecture](#-architecture) · [Quickstart](#-quickstart-7-hosts) · [Capabilities](#-capability-matrix) · [Docs](#-documentation)

</div>

> **Private Repository Notice:** This repository is currently private and **not publicly released**. All original code is copyright-reserved ([LICENSE](LICENSE)); bundled open-source components retain their respective upstream licenses ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

---

## What It Is

**ArcGIS Pro Agent** turns ArcGIS Pro into a **production-grade, verifiable spatial operating surface** for AI agents (Antigravity, Claude Code, Claude Desktop, Codex, Cursor, VS Code Copilot, Windsurf).

Instead of wrapping `arcpy` in an unsafe `exec()` bridge or blocking the Pro UI on every tool call, it combines:
- **SQLite WAL durable job orchestration** with persistent `outcome_unknown` quarantine locks (never silently replays an uncertain write after crash/timeout);
- **4-Lane C# Pro Add-in (`v2.0.0`)** separating lock-free control, event-driven cached reads, non-blocking `GPThread` geoprocessing, and atomic writes;
- **Native WPF `Agent Companion` DockPane** inside ArcGIS Pro for live supervision, one-click human pause takeover, and same-field `CIM_CONFLICT` interception;
- **Split-privilege CaMeL CodeAct sandbox** (separate stdlib-only compute process with zero ArcPy/socket/credentials + explicit & implicit taint tracking);
- **Warm ArcPy worker pool** with Win32 Job Objects, **bilingual FTS5 search** over 2,028 GP tools, **CartoCritic** deterministic/visual QA, native editable **`.atbx` ModelBuilder** & **RFT raster fusion**, **Portal/Branch Versioning**, **DuckDB/GeoParquet**, and **OpenTelemetry** redacted diagnostics.

---

## Why This vs. Naive ArcGIS MCP Wrappers

| Real-World GIS Agent Failure Mode | Typical ArcPy / Add-in MCP Wrappers | ArcGIS Pro Agent |
| :--- | :--- | :--- |
| **Head-of-line UI & read blocking** | Single bridge lock stalls every read until a long GP finishes | **4-Lane C# Add-in**: Lane C/R bypasses `GPThread`; 5/5 live reads finish in **4–175 ms** during a 3 s GP |
| **100-layer project context latency** | Full CIM JSON dump on every turn + false `STALE_CONTEXT` | **14 Pro SDK events → lock-free `WorldSnapshot`** & resource-level ETags: **293.85 ms → 3.39 ms (-98.85%)**, 0 false stale on unrelated layers |
| **Crash / timeout double-write corruption** | Retries blind writes after pipe timeout or restart | **Single-Tx SQLite WAL + persistent Quarantine Lock** blocks overlapping writes until `reconcile_outcome` |
| **Prompt injection via attribute text** | Bare `execute_arcpy_code` with full OS/network/DB creds | **Split-privilege CaMeL CodeAct**: hermetic compute process + Windows Job Object + data/control taint (**18/18 blocked, 0/3 false rejects**) |
| **GP hallucination & `000464` infinite loops** | Flat 100+ tool dump, positional args, blind retries | **Bilingual FTS5 hybrid search (98/100 Top-5)** + named GP compiler + `diagnose_locks` + root-cause circuit breaker |
| **Silent bad maps / blank exports** | Exit code `0` reported as success despite overlapping labels/bad scale | **Deterministic CartoCritic (0/20 FP, 0/20 FN)** + independent GeoPDF/pixel audit + `patch_cim` RFC 6902 atomic diffs |
| **Human edits overwritten by agent** | Whole-tree `set_cim` clobbers concurrent Pro edits | **Native WPF DockPane pause gate (`HUMAN_PAUSED_IN_DOCKPANE`)** + atomic field comparison (`CIM_CONFLICT`) |

---

## Verified Benchmarks (ArcGIS Pro 3.7)

All numbers below are **measured on the same Windows x64 host with licensed ArcGIS Pro 3.7 (ArcInfo)** against the fixed `v0.9.1` tag (`5925442`). Full methodology, raw receipts, and reproduction commands live in [docs/BENCHMARK.md](docs/BENCHMARK.md).

| Benchmark | `v0.9.1` Baseline | Current (`v2` Branch) | Measured Gain / Evidence |
| :--- | ---: | ---: | :--- |
| **Warm ArcPy Pool (10 sequential calls)** | 325.65 s | **20.86 s** | **-93.59% total time** (steady-state P50 `479 ms`, 0 orphan PIDs) |
| **10-Step Spatial Workflow (End-to-End)** | 30 rounds · 200.89 s · 69.3 KB resp | **1 round · 7.23 s · 13.0 KB resp** | **27.8× faster**, **-81.2% response payload**, independent ArcPy readback matched |
| **Single Read (`GetCount`) / Short Write** | 3 rounds · 54.99 s / 12.66 s | **1 round · 0.56 s / 0.97 s** | Tier 0 `read_capability` & Tier 1 `execute_operation(waitMs)` |
| **100-Layer Live Pro GUI Context** | 293.85 ms (88.2 KB full CIM) | **3.39 ms median** (P95 9.52 ms) | **-98.85% latency** via event-driven cached context; Lane C snapshot `13.22 ms` |
| **Live Pro 4-Lane Concurrency** | Blocked until GP finishes | **5/5 reads finished pre-GP** | During 2,998.5 ms `CreateFishnet` (6,400 polys): `ping` 7.8 ms, snapshot 12.8 ms, `query_features` 174.8 ms |
| **Bilingual Tool Recall (100 fixed queries)** | 0 / 100 | **98 / 100 Top-5** | `zh` 34/34, `en` 32/33, `mixed` 32/33 across 2,028 installed Pro GP tools |
| **CaMeL Sandbox / CartoCritic / DST / MR** | — | **18/18 · 0/20 FP · 41/41 · 6/6** | 0/3 false rejects; 0/20 misses; 30 DST seeds with 0 silent corruptions; MR1–MR6 pass |
| **60,023-Row GeoParquet Pre-Filter (DuckDB)** | — | **35.9 ms** | Column-pruned bbox scan + FileGDB XYZ round-trip verified in Pro 3.7 |
| **Live Pro 7-Element Atlas & Visual Audit** | — | **GeoPDF 3.77 MB · `PASS_WITH_MINOR_NOTES`** | 4 embedded subset fonts (`SimSun`, `SegoeUI*`, `CourierNew`) + GeoPDF + OCG layers; 3-round independent pixel audit |

> **Honest Scope:** Items not yet externally measured are explicitly tracked as `NOT_MEASURED_YET` in [docs/BENCHMARK.md](docs/BENCHMARK.md): second physical machine cold install (`A032`), `ProTarget=net8` linking against Pro 3.3–3.6 assemblies, and head-to-head LLM-token / human-expert trials against Knight60 & muend.

---

## Architecture

```mermaid
flowchart TB
    Hosts["7 MCP Hosts (Antigravity / Claude / Codex / Cursor / VS Code / Windsurf)"]
    Dock["ArcGIS Pro Native WPF Agent Companion DockPane"]

    subgraph MCP["Protocol & Observability Layer (MCP 2026-07-28)"]
        GW["Stdio MCP & Managed Streamable HTTP Gateway"]
        OTel["W3C Trace Context + OTel SQLite + Redacted Diagnostics Bundle"]
    end

    subgraph Kernel["GeoOS Microkernel (Node 24 + SQLite WAL)"]
        Reg["CapabilityRegistry + Bilingual FTS5 Search + Named GP Compiler"]
        Tx["Single-Tx JournalStore + Persistent Quarantine Locks + Saga Restore"]
        Guard["Mount ACL + 3-Tier Evidence + Spatial EXPLAIN + Root-Cause Circuit"]
        QA["CartoCritic (CVD/OKLab/WCAG) + Semantic CIM Diff + Project Drift"]
    end

    subgraph Backends["Isolated Execution Backends"]
        Addin["C# Pro Add-in v2 (4-Lane C/R/G/E + 14 SDK Events + patch_cim)"]
        Pool["Warm ArcPy Pool (Win32 Job Objects + Per-Task Scratch Isolation)"]
        CaMeL["CaMeL CodeAct Sandbox (Hermetic Stdlib Process + Taint Proxy)"]
        Cloud["Portal / Branch Versioning + DuckDB / GeoParquet Coprocessor"]
        UIA["Isolated UIA / WGC Helper (.NET 10 / .NET 8 Dual-Target)"]
    end

    Hosts <--> GW
    GW <--> Kernel
    Kernel <--> OTel
    Kernel <--> Backends
    Dock <--> Addin
```

---

## Quickstart (One-Command Source Install or Offline ZIP)

### Option A — Clone & Let Your Agent Install Automatically (Recommended for Developers)
After cloning on Windows x64 with licensed ArcGIS Pro 3.7 and Node.js `>= 24`, run **one command** (or ask your AI agent to run it):

```powershell
npm ci
node scripts/install-from-source.mjs --host codex
```

Supported `--host` values: `all` | `antigravity` | `claude-code` | `claude-desktop` | `codex` | `cursor` | `vscode-copilot` | `windsurf`.

What `install-from-source.mjs` automates end-to-end (use `--dry-run` first to preview):
1. Auto-detects ArcGIS Pro 3.7 and verifies active ArcPy license; writes `config.local.json`;
2. Locates `.NET 10 SDK` (or installs a **user-local portable SDK** to `%LOCALAPPDATA%\dotnet-sdk-local` with zero admin rights or system pollution);
3. Compiles and verifies `LocalProConnector.esriAddinX` (`v2.0.0`, 0 warnings/0 errors), backs up any existing Add-in, and installs it for ArcGIS Pro 3.7;
4. Compiles and probes the isolated UIA/WGC helper (`runtime/uia/ArcGISAgentUIA.dll --probe`);
5. Generates ready-to-merge MCP config snippets under `state/host-configs/`.

### Option B — Full Offline Release ZIP (Zero Node / Zero .NET SDK Required)
For authorized private-repo collaborators who want everything bundled (including private Node 24 LTS runtime, prebuilt `v2.0.0` Add-in, UIA helper, and `LoopStructural 1.9.0` 3D geology `python_libs`):
1. Download the private Release archive `ArcGIS-Pro-Agent-2.0.0-preview-win-x64.zip` and extract to a writable directory;
2. Save and close ArcGIS Pro, then double-click **`安装.cmd`**;
3. Reopen ArcGIS Pro and run **`诊断.cmd`** (`CONNECTED` confirms the live `v2.0.0` bridge).

<details>
<summary>Advanced: Standalone Host Config Generator, Add-in Build, or Managed HTTP Gateway</summary>

```powershell
# Preview MCP config snippets for all 7 hosts without installing
node scripts/setup-hosts.mjs --dry-run

# Build & verify Pro 3.7 Add-in ZIP only (Config.daml + Install/ProConnector.dll, 0 PDBs, 0 Esri DLLs)
node scripts/build-addin.mjs --pro-root "C:/Program Files/ArcGIS/Pro" --output "work/addin-build/LocalProConnector.esriAddinX"

# Optional managed Streamable HTTP gateway (127.0.0.1 loopback by default, Bearer auth + Host/Origin checks)
node src/daemon.mjs
$env:ARCGIS_PRO_AGENT_HTTP_TOKEN = "<your-high-entropy-token>"
node src/http_gateway.mjs --port 8787
```

</details>

### 3. Example Prompts
> *"Inspect the active 100-layer project using the cached snapshot, diagnose any `.gdb` schema locks on `Parcels`, and don't mutate anything yet."*
>
> *"Run a 10-step buffer/clip/dissolve workflow in one `execute_gis_code` call, verify output geometry and counts, and export an A4 GeoPDF layout with embedded fonts, filtered legend, and metric scale bar."*
>
> *"Open the Agent Companion DockPane, publish our editing plan, and pause if I take over symbol adjustments in Pro."*

---

## Capability Matrix

| Domain | Highlights |
| :--- | :--- |
| **Live Pro SDK & Co-Authoring** | 4-Lane C/R/G/E dispatch, 14-event `WorldSnapshot`, recursive predicate + `SpatialQueryFilter` + Keyset pagination, single-cursor batch edits, `EditOperation.CreateChainedOperation()`, RFC 6902 `patch_cim`, `diagnose_locks`, native WPF `Agent Companion` DockPane |
| **Cartography & Visual QA** | Declarative cartography DSL, 7+ layout element factories (map frame `cameraExtent`, filtered legend `layerUris`, metric scale bar, north arrow, table frame, dynamic `<dyn>` text, picture), GeoPDF/PNG/SVG/JPEG/TIFF export, Machado CVD / OKLab / WCAG CartoCritic |
| **Geoprocessing & CodeAct** | Full 2,028 installed Pro GP catalog, bilingual FTS5 hybrid search, named GP parameter compiler, split-privilege CaMeL CodeAct sandbox, Warm ArcPy pool with Win32 Job Objects, `EXPLAIN` disk/pixel envelope guards |
| **Models & Raster Pipelines** | Native editable ModelBuilder `.atbx` (including multivalue `Intersect` & `MosaicToNewRaster` verified by reopen + `ImportToolbox`), zero-disk `.rft.json` Raster Function Template fusion |
| **Enterprise & Cloud-Native GIS** | Offline Portal `.sddraft`/`.sd` staging (`arcpy.sharing`), Branch Versioning conflict state machine, DuckDB/GeoParquet bbox/column-pruned coprocessor, STAC imagery & PostGIS query-layer flagship recipes |
| **Geoscience, 3D & UI Fallback** | Borehole trajectories (Z/M), section atlases, LoopStructural 3D geological models, voxels, 3D exploratory analysis, animations, parcel fabric, local knowledge graphs (openCypher), isolated UIA/WGC fallback |

---

## Testing & Verification

```powershell
# Run full Node suite (223 tests; --test-concurrency=4 avoids ArcPy single-use license contention)
node --test --test-concurrency=4 tests/*.test.mjs

# Run full Python suite against Pro 3.7 native ArcPy (87 tests)
$env:ARCGIS_REQUIRE_NATIVE = "1"
& "C:/Program Files/ArcGIS/Pro/bin/Python/envs/arcgispro-py3/python.exe" -m unittest discover -s tests -p "test_*.py"

# Reproduce head-to-head benchmark (add --software-only without Pro license)
node scripts/bench/arcgis_agent_bench.mjs

# Reproduce live ArcGIS Pro 3.7 GUI 100-layer + DockPane + GeoPDF E2E
node scripts/bench/live_pro_gui_e2e.mjs
```

---

## Documentation

- [SOTA Architecture & Telemetry Guide](docs/SOTA-ARCHITECTURE.md) — OTel tracing, diagnostics redaction, 7-host setup, HTTP gateway
- [Benchmark Report](docs/BENCHMARK.md) — Head-to-head numbers, live Pro GUI receipts, explicit `NOT_MEASURED_YET` scope
- [Master Architecture RFC (v2.1)](docs/RFC-v2.1-SOTA-Master-Plan.md) — Systems/STPA/FMEA analysis & design decisions
- [Capabilities & Limits](CAPABILITIES.md) · [Validation Record](VALIDATION.md) · [Build & Packaging](BUILD.md) · [Agent Usage Guide](AGENT_GUIDE.md)

---

## License & Notices

- **Original Code:** Proprietary — **All Rights Reserved** ([LICENSE](LICENSE)). Private repository; not authorized for public redistribution or commercial hosting without written consent.
- **Third-Party Open-Source Notices:** Preserved in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and each component's directory (`vendor/arcgis-pro-mcp/LICENSE`, `src/modelbuilder_reuse/LICENSE`, `vendor/wgcsharp/LICENSE`, `vendor/python-ags4-component`, `vendor/lasio-component`).
- **Affiliation Disclaimer:** Independent integration project; not affiliated with or endorsed by Esri. Users must independently hold valid ArcGIS Pro and extension licenses.
