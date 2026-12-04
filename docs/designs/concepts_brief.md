  # Decompose `harness-pm` into a DI-Backed Layered Architecture

* **Author:** yithian
* **Date:** 2026-12-02

## Overview

`harness-pm` currently lives in a single 958-line reference script (`harness_pm.py`) supporting one AI harness (`AGY` — Antigravity), one command (`sync`), and zero external dependencies. The project is moving past the prototype stage toward supporting multiple AI harnesses, global plugins, and a future web interface, while staying on a pure Python `venv` workflow without Docker.

This brief defines the architectural decomposition of `harness_pm.py` into a typed, dependency-injected layered layout under `src/`, following the established `DIContainer` + `IInstaller` + `DefaultInstaller` convention used in `agent-pod`. The refactoring preserves functional and on-disk parity for the current `AGY` `sync` workflow while separating declarative configuration storage, git operations, harness-specific plugin handling, orchestration, and CLI delivery.

## Analysis

Seven independent review lenses audited the proposed decomposition against the existing codebase (`harness_pm.py`, `tests/test_harness_pm.py`, `README.md`, `AGENTS.md`), local Python guidelines (`~/.ai_context/python.md`), and the reference `agent-pod` DI setup (`src/core/container/`). After author review, the architecture resolves the identified technical contradictions as follows.

### 1. DI Wiring, Import Graph, and Strategy Resolution
* **Contradiction:** Mixing `python.md` (`@inject` required) with `dependency-injector`'s `wiring_config` creates rule ambiguity, and registering every harness strategy as an abstract DI provider hits a library gap (`dependency-injector` has no `AbstractDict`, and `AbstractSingleton` cannot be overridden with `providers.Dict`). Additionally, wiring `src.domain` globally requires strict import discipline and teardown hygiene in tests so module-level patched constructors do not leak across `pytest` runs.
* **Resolved Pattern (Proven `agent-pod` Convention):**
  * Place the composition root under `src/core/container/` (`DIContainer.py`, `IInstaller.py`, `DefaultInstaller.py`) alongside `src/core/Config.py`.
  * `DIContainer` imports **only** interfaces from `src/domain/interfaces/` (never concrete implementations), keeps `__init__.py` files free of barrel re-exports, and configures `WiringConfiguration(packages=["src.domain"])`. Domain classes use `Provide[DIContainer.xxx]` defaults without `@inject` decorators.
  * Keep the DI container focused on coarse collaborators: `config`, `logger`, `config_repository` (`IConfigRepository`), `git_service` (`IGitService`), and `plugin_service` (`IPluginService`).
  * Harness strategies (`src/domain/services/harnesses/AgyHarnessService.py`) are **not** registered as separate DI providers; `PluginService` resolves the `IHarnessService` strategy directly by harness name via an internal strategy map.
  * Ensure CLI execution and `pytest` fixtures always call `container.unwire()` on teardown so tests running against isolated `tmp_path` homes never share global wiring state.
* **Secondary Trade-off:** `src/domain/` depends on `DIContainer` symbols for default injection markers and requires `dependency-injector` in `venv`. Static type checking (`mypy` / IDE checks) must be validated against the pinned `dependency-injector` version for `Provide[...]` defaults and `AbstractFactory`/`AbstractSingleton` provider annotations.

### 2. Harness-Agnostic `IGitService` and Multi-Harness `.git/info/exclude` Ownership
* **Contradiction:** In `harness_pm.py`, `GitExcludeManager` hardcodes AGY's `.agents/plugins/{name}/` path and is called inside `AgyPluginDeployer`. Carrying that boundary into `IGitService` leaks AGY layout into Git infrastructure, causes a second harness to overwrite earlier entries in the single `# harness-pm start` / `# harness-pm end` block, and breaks Command-Query Separation (CQS) if `deploy_project` both mutates disk state and returns exclude paths. Iterating only over keys present in `project.plugins` also leaves orphaned managed plugins when a harness key is removed from `projects.json`.
* **Resolved Pattern (Inversion + Segmentation):**
  * `IHarnessService` has zero dependency on `IGitService` and exposes a pure query `get_exclude_paths(plugin_names: list[str]) -> list[str]` alongside `discover_repo_plugins(...)` and `deploy_project(...) -> None`.
  * `IGitService.update_exclude(project_path: Path, exclude_paths: list[str]) -> None` accepts harness-agnostic project-relative POSIX paths rather than bare plugin names.
  * `PluginService` iterates over **all** registered harness strategies for every project (passing `{}` for omitted harnesses so stale managed directories are removed), aggregates exclude paths across harnesses, and calls `IGitService.update_exclude(...)` once per project.
* **Secondary Trade-off:** `PluginService` performs one cross-harness aggregation step per project, and `IGitService` covers both git CLI cache sync (`subprocess`) and local `.git/info/exclude` marker-block editing (mitigated by extracting pure exclude-block text helpers into `src/utils/`).

### 3. Fail-Fast Validation Ownership (`IConfigRepository` vs. `PluginService`)
* **Contradiction:** Hardcoding `SUPPORTED_HARNESS = "AGY"` inside `IConfigRepository` duplicates the Strategy map in `PluginService`, whereas removing it without a pre-flight step delays `UnsupportedHarnessError` until after slow git network calls or partial project writes.
* **Resolved Pattern (Segmentation + Preliminary Action):**
  * `IConfigRepository` performs structural and referential config validation only (JSON shape, safe identifiers, absolute paths, duplicate repo/project paths, unknown repo references, per-harness plugin collisions) with zero knowledge of supported harnesses.
  * `PluginService` runs a fail-fast pre-flight check immediately after loading config and **before** `IGitService.sync_repos()`: validates every declared harness name against its Strategy map (`UnsupportedHarnessError`), verifies target project directories exist, and checks unmanaged conflicts before mutating disk state.
* **Secondary Trade-off:** `UnsupportedHarnessError` tests move from repository-level tests to `PluginService` tests.

### 4. Helper Extraction and Pragmatic Class Size Discipline
* **Contradiction:** Combining discovery + deployment into `AgyHarnessService` (~200 LOC), cache + exclude into `GitService` (~180 LOC), and repo + project parsing into `ConfigRepository` (~250 LOC) exceeds the 100-line guideline in `python.md`, while splitting into tiny single-method classes creates fragmented boilerplate.
* **Resolved Pattern (Extraction Without Over-Fragmentation):**
  * Treat the 100-line class guideline as an architectural checkpoint to catch responsibility leaks, not as a hard mechanical cap requiring artificial micro-classes.
  * Extract genuinely shared, stateless low-level helpers (Windows-safe directory removal, JSON reading, safe-name checks, exclude marker-block text patching, common plugin staging/marker file operations) into focused static utility classes or helper modules in `src/utils/` (keeping `src/utils/` free of upward imports into `src/domain/`).
  * This prevents copy-pasting staging, marker, and conflict-check code when the second harness is added while keeping the DI graph small.

### 5. Operational Hardening, Logging, and On-Disk Parity
* **Decoupled Observability:** Remove all `print()` calls from `src/domain/`. Inject or use stdlib `logging.Logger` for progress messages (`[repo]` / `[project]` events) so CLI and future `web/` control presentation independently; keep `stderr` error formatting and `sys.exit(1)` strictly in the CLI entrypoint (`src/instruments/`).
* **Subprocess & Filesystem Safety:** In `GitService`, pass `GIT_TERMINAL_PROMPT=0` and an explicit subprocess timeout so missing credentials never hang non-interactive or web runs, and verify cached repo remote URLs against `RepoConfig.url`. In plugin deployment, preserve same-volume staging inside `plugins_root`, `.git` copy exclusion, Windows read-only `shutil.rmtree` (`onexc`/`onerror`), and prefer backup-swap-rollback over delete-then-move so a Windows lock failure does not delete an installed plugin.
* **Future Global Plugins Seam:** Keep harness deployment methods centered on a target plugins root path (rather than hardcoding project-only git assumptions inside `IHarnessService`) so global user-home installs later fit without rewriting the interface.
* **Strict On-Disk Parity:** Preserve 100% compatibility with live `~/.harness-pm/{repos.json,projects.json,cache/<repo>}`, `.agents/plugins/<name>/.harness-pm-managed` marker files, `# harness-pm start` / `# harness-pm end` blocks in `.git/info/exclude`, git worktree `gitdir`/`commondir` resolution, AGY manifest discovery order, and unused-repo skipping. Add unit tests for currently untested worktree and malformed-marker edge cases.
* **Runtime `--home` Parameterization:** Parse `--home` in the simple CLI tool before container installation, build `Config(home_dir=..., cache_dir=...)`, and pass it into `DefaultInstaller(container, config)` so every CLI run and `pytest` case operates in complete isolation.

### Ideal Final Result (IFR)
`harness-pm` has a flat, strictly typed `src/domain/` layer backed by `src/core/container/` (`DIContainer` + `IInstaller` + `DefaultInstaller`), with one config repository, one `GitService`, one `PluginService` orchestrator, and pluggable `IHarnessService` strategies under `src/domain/services/harnesses/`. Domain services never write to `stdout`, run fail-fast pre-flight validation before any git or disk mutation, delegate shared low-level file/path/text operations to `src/utils/`, and coordinate harness-owned exclude paths into a single `.git/info/exclude` update per project. Adding a second harness later requires only adding one `IHarnessService` class and registering it in `PluginService`'s strategy map — with zero changes to `ConfigRepository`, `GitService`, or `AgyHarnessService`.

## Goals vs. Non-Goals

* **In-Scope Goals:**
  * Decompose `harness_pm.py` into `src/` (`core/`, `domain/`, `instruments/`, `utils/`) with a flat `src/domain/` (`entities/`, `interfaces/`, `repositories/`, `services/`, `services/harnesses/`, `exceptions.py`) and pure `venv` setup.
  * Wire `DIContainer` + `IInstaller` + `DefaultInstaller` (`dependency-injector` with `WiringConfiguration(packages=["src.domain"])`, no `@inject` decorators) for `IConfigRepository`, `IGitService`, `IPluginService`, `Config`, and `Logger`.
  * Implement `AgyHarnessService` behind `IHarnessService`, resolved via a Strategy mapping inside `PluginService` (without registering each harness strategy as a separate DI provider).
  * Preserve full functional and on-disk parity for the `AGY` `sync` workflow, including Windows read-only cleanup, same-volume staging, and git worktree exclude handling.
  * Replace domain `print()` calls with `logging`, harden git subprocess calls (`GIT_TERMINAL_PROMPT=0`, timeout), and enforce strict type annotations across all modules.
  * Migrate and expand the `pytest` suite (DI wiring smoke test with `container.unwire()`, unit tests, E2E parity tests, worktree and malformed-marker tests) and update `AGENTS.md` and `README.md`.
* **Out-of-Scope Non-Goals:**
  * Implementing additional AI harnesses beyond `AGY`.
  * Implementing global (user-level) plugin installation.
  * Implementing the `web/` interface or HTTP API.
  * Implementing write CRUD (`save`/`delete`) on `IConfigRepository`.
  * Docker / containerization.
  * Preserving code-level backward compatibility with legacy root `harness_pm.py` imports.

## Alternatives Weighed

* **Keep single-file `harness_pm.py` (stdlib-only):** Rejected by author — `harness_pm.py` was a reference script; the project is evolving toward multiple harnesses, global plugins, and a web UI that require separated data, storage, and services.
* **Separate `factories/` layer with `IFactory` interfaces:** Rejected by author — trivial `Entity(**data)` factories add boilerplate without value; entity construction stays inside the config repository.
* **Split `repos.json` and `projects.json` into two separate repositories:** Rejected by author — unnecessary fragmentation for two small declarative config files; one config repository covers both.
* **Dedicated Harness Factory class or DI container providers per harness strategy:** Rejected by author — resolving the `IHarnessService` strategy by harness name inside `PluginService` is simpler and avoids unnecessary DI container plumbing.
* **Resolving harness strategy inside `ConfigRepository` during entity assembly:** Rejected during ideation — couples the config repository and pure data entities to harness implementations, conflicting with keeping `IConfigRepository` harness-agnostic and moving `UnsupportedHarnessError` validation to `PluginService`.
* **Nested `src/domain/<subdomain>/` directory layout:** Rejected by author — the application has one domain (`harness_pm`), so flat `src/domain/` avoids redundant nesting.
* **Full `Launcher` / `IInstrument` / `importlib` CLI framework (from `cli_instruments.md`):** Rejected by author — unnecessary ceremony for a single simple CLI entrypoint.
* **Manual dependency wiring inside `DefaultInstaller` (dropping `Provide[DIContainer.xxx]` from `src/domain/`):** Rejected by author — author's established `agent-pod` convention uses `WiringConfiguration(packages=["src.domain"])` with `Provide[DIContainer.xxx]` and zero `@inject` decorators, with `DIContainer` importing only interfaces to keep the import graph acyclic.
* **Drop `dependency-injector` in favor of pure stdlib constructor injection:** Rejected by author — an IoC container is wanted up front to support planned growth including `web/`.
* **Strict mechanical enforcement of the 100-line class cap via micro-classes:** Rejected by author — the 100-line guideline is used as a review signal for responsibility leaks, not a mandatory rule that forces splitting cohesive services into tiny classes.
* **Dockerized runtime environment:** Rejected by author — project must stay on a pure Python `venv`.

## Key Decisions & Staging for Next Steps

Resolved architectural decisions to carry directly into `/egm-draft`:
1. **Directory layout:** `src/core/` (`Config.py`, `container/{DIContainer.py, IInstaller.py, DefaultInstaller.py}`), flat `src/domain/` (`entities/`, `interfaces/`, `repositories/`, `services/`, `services/harnesses/`, `exceptions.py`), `src/instruments/` (simple CLI tool, no `Launcher`/`IInstrument`), `src/utils/` (stateless file/path/text/staging helpers with zero domain imports).
2. **DI pattern:** `DIContainer(containers.DeclarativeContainer)` importing only interfaces, `WiringConfiguration(packages=["src.domain"])`, `Provide[DIContainer.xxx]` without `@inject`, overridden in `DefaultInstaller(container, config)`; `container.unwire()` enforced on CLI exit and pytest teardown.
3. **Component boundaries & interfaces:**
   * `IConfigRepository`: loads and structurally validates `repos.json` and `projects.json` into `RepoConfig`, `ProjectConfig` (with `PluginSource` also in `entities/`); no hardcoded harness names.
   * `IGitService`: manages cached repo clones (`get_repo_dir`, `sync_repos` with `GIT_TERMINAL_PROMPT=0` and timeout) and harness-agnostic `.git/info/exclude` updates (`update_exclude(project_path: Path, exclude_paths: list[str]) -> None`).
   * `IHarnessService` (`services/harnesses/AgyHarnessService.py`): encapsulates AGY plugin discovery, marker-safe deploy/remove, and pure CQS query `get_exclude_paths(plugin_names: list[str]) -> list[str]`; zero Git dependency; resolved via Strategy map inside `PluginService` (not a DI provider).
   * `IPluginService` (`PluginService.py`): orchestrates pre-flight harness/project validation, repo sync, discovery, per-project deployment across all registered harnesses, and single aggregated exclude update per project.
4. **Observability & Parity:** Stdlib `logging.Logger` replaces `print()` in `src/domain/`; 100% on-disk parity with existing `~/.harness-pm/` and deployed project markers/excludes; update `AGENTS.md` and `README.md`; delete legacy root `harness_pm.py`.

Minor implementation details to lock cleanly in `/egm-draft`:
1. **Entity base type:** `pydantic.BaseModel` (matching `agent-pod` and `pattern-entity.md`) vs. stdlib `@dataclass(frozen=True)` for `RepoConfig`, `ProjectConfig`, `PluginSource` (and `Config`).
2. **Packaging & test runner config:** Root `src/` package with `requirements.txt` + `pytest.ini` (matching `agent-pod`, invoked via `python -m src.instruments...`) vs. `pyproject.toml` with console script entrypoint.
3. **Exact type-checker config:** Pin `mypy` / `pyright` configuration in the repo and verify clean pass with `Provide[DIContainer.xxx]` defaults and `DIContainer` abstract providers.
