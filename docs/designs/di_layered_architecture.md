# Decompose `harness-pm` into a DI-Backed Layered Architecture

*   **Author:** yithian
*   **Status:** Proposed
*   **Date:** 2026-12-03

--------------------------------------------------------------------------------

## Overview

`harness-pm` is a declarative, project-oriented AI plugin manager that installs plugins from git source repositories into selected target projects without global installation and without modifying `git status`. Today the entire tool lives in a single 958-line reference script (`harness_pm.py`) supporting one AI harness (`AGY` — Antigravity), one command (`sync`), and zero external runtime dependencies.

This design decomposes `harness_pm.py` into a typed, dependency-injected layered layout under `src/harness_pm/` in a local Python `venv` (no Docker). The refactoring separates declarative configuration persistence, git operations, harness-specific plugin discovery and deployment, sync orchestration, and CLI delivery, while preserving functional and on-disk parity for existing `AGY` `sync` workflows.

## The Problem

The single-file reference script solved the initial need to deploy `AGY` plugins quickly, but its structure blocks the next phase of `harness-pm` development (additional AI harnesses, global user-level plugins, and a future local web UI):

1. **Coupled Responsibilities Across Layers:** Configuration loading (`ConfigLoader`) hardcodes `SUPPORTED_HARNESS = "AGY"`, `.git/info/exclude` editing (`GitExcludeManager`) hardcodes AGY's `.agents/plugins/{name}/` directory path, and `AgyPluginDeployer` calls `GitExcludeManager` directly. Adding a second harness would either duplicate registration logic across layers or overwrite the single `# harness-pm start` / `# harness-pm end` exclude block per project.
2. **CLI-Coupled Domain Logic:** Low-level classes (`RepoCacheManager`, `AgyPluginDeployer`) write directly to `stdout` via `print()`, preventing a future `web/` interface from reusing orchestration logic without terminal coupling.
3. **Late Failure and Non-Atomic Replacement Hazards:** Project existence, unmanaged-plugin conflict checks, and `.git/info/exclude` marker validation run inside the per-project apply loop rather than before mutations begin, so a failure on a later project leaves earlier projects modified. Plugin replacement deletes the existing target directory before moving the staged directory into place, risking plugin loss on Windows file-lock errors. Git subprocesses run without timeouts or `GIT_TERMINAL_PROMPT=0`, allowing missing credentials to hang non-interactive runs indefinitely.
4. **No Composition Root for Multi-Entrypoint Growth:** Wiring collaborators manually inside a monolithic script leaves no shared DI container (`DIContainer` + `IInstaller`) to serve both the CLI tool and a future web application consistently.

The proposed solution splits the script into typed layers under `src/harness_pm/` (`core/`, `domain/`, `instruments/`, `utils/`), isolates harness-specific discovery and deployment behind `IHarnessService`, moves exclude aggregation and pre-flight validation to `PluginService`, replaces domain `print()` calls with `logging`, and preserves exact on-disk format compatibility with live `~/.harness-pm/` state and deployed projects.

## Goals

*   **Layered Separation Under `src/harness_pm/`:** Decompose `harness_pm.py` into `core/`, flat `domain/`, `instruments/`, and `utils/` with acyclic imports, an installable `pyproject.toml` package (`harness-pm` console script), and a shared `dependency-injector` composition root.
*   **Multi-Harness Readiness:** Isolate `AGY` manifest discovery, target directory layout, and exclude-path computation behind `IHarnessService` wired into `PluginService` via `DefaultInstaller`, so adding a second harness later requires zero edits to `ConfigRepository`, `GitService`, `PluginService`, or `AgyHarnessService`.
*   **Fail-Fast Pre-Flight Validation:** Reject invalid schemas, unsupported harnesses, missing project directories, malformed `.git/info/exclude` markers, and unmanaged plugin conflicts in a single pre-flight pass before any git network command or target project disk write executes.
*   **Behavioral and On-Disk Parity:** Preserve exact formats and locations for `~/.harness-pm/{repos.json,projects.json,cache/<repo>}`, `.agents/plugins/<name>/.harness-pm-managed` ownership markers, `# harness-pm start` / `# harness-pm end` blocks in `.git/info/exclude` (including linked git worktrees), unused-repo skipping, and Windows read-only directory removal.
*   **UI-Agnostic Observability and Operational Safety:** Replace all `print()` calls inside `src/harness_pm/domain/` with stdlib `logging`, prevent interactive git credential hangs and credential leakage in logs/errors, detect cached remote URL drift, and use rollback-safe swap during plugin installation.
*   **Typed Verification and Documentation:** Enforce full type annotations verified by `mypy` (`pydantic.mypy` plugin), migrate and expand the `pytest` suite, delete legacy root `harness_pm.py`, and update `AGENTS.md` and `README.md`.

## Non-Goals

*   **Additional AI Harnesses:** Implementing Claude Code, Codex, Cursor, or any harness other than `AGY` is out of scope.
*   **Global (User-Level) Plugins:** Deploying plugins to user-home global directories is out of scope.
*   **Web Interface or HTTP API:** Building `src/harness_pm/web/`, `src/harness_pm/api/`, or FastAPI routes is out of scope.
*   **Config Write CRUD:** Adding `save` / `delete` mutations to `IConfigRepository` for editing `repos.json` or `projects.json` is out of scope.
*   **Docker / Containerization:** All execution and testing remain in a local Python `venv`.
*   **Code-Level Backward Compatibility with Root `harness_pm.py`:** Preserving legacy Python imports (`from harness_pm import ...`) or keeping the root monolith is out of scope.

## Open Questions

None (all open questions from [concepts_brief.md](concepts_brief.md) are resolved in the Technical Plan below).

## Critical User Journeys (CUJs)

### CUJ 1: Synchronizing AGY Plugins via CLI with On-Disk Parity

*   **Given:** A user has an existing `~/.harness-pm/` (or a custom `--home` directory) containing valid `repos.json`, `projects.json`, and optionally previously cloned `cache/<repo>` directories and projects with existing `.agents/plugins/<name>/.harness-pm-managed` folders and `# harness-pm start` / `# harness-pm end` blocks in `.git/info/exclude`.
*   **When:** The user invokes `harness-pm sync` (with default home or `--home <path>`).
*   **Then:** The CLI parses arguments, constructs `Config` and wires `DIContainer`, syncs only referenced git repositories (`clone` or `fetch --prune` + `pull --ff-only`), discovers native `AGY` plugins, deploys desired plugins with `.harness-pm-managed` markers, removes stale managed plugins without touching unmanaged local plugins, updates `.git/info/exclude` (including linked git worktrees), logs progress to stdout, unwires the container, and exits with code `0`.

### CUJ 2: Fail-Fast Rejection of Invalid Configuration or Unsupported Harness

*   **Given:** `projects.json` declares an unregistered harness name, an unknown repository name, colliding plugin names, a non-existent project directory, a malformed `.git/info/exclude` marker block, or a desired plugin colliding with an unmanaged local plugin directory.
*   **When:** The user runs `harness-pm sync`.
*   **Then:** Schema errors, unsupported harnesses, missing project directories, malformed exclude markers, and unmanaged plugin conflicts all fail in a single pre-flight pass before any git clone/fetch or project disk mutation runs; the CLI prints the `HarnessPmError` message (naming the failing field, path, or plugin) to `stderr`, unwires the container, and exits with code `1`.

### CUJ 3: Pruning Stale Plugins When Removing a Harness Section or Plugin

*   **Given:** A project previously had managed `AGY` plugins deployed and listed inside `# harness-pm start` / `# harness-pm end` in `.git/info/exclude`, and the user removes either individual plugins or the entire `"AGY"` key from that project in `projects.json`.
*   **When:** The user runs `harness-pm sync`.
*   **Then:** `PluginService` reconciles all registered harnesses for the project (passing an empty desired set for `"AGY"`), deletes the stale `.harness-pm-managed` directories, leaves any unmanaged local plugins untouched, and removes the managed marker block from `.git/info/exclude` while preserving unrelated user entries.

### CUJ 4: Extending `harness-pm` with a Future Second Harness

*   **Given:** A developer adds a new `IHarnessService` implementation under `src/harness_pm/domain/services/harnesses/` and registers it in `DefaultInstaller`'s harness strategy map.
*   **When:** A project in `projects.json` declares plugins for both `AGY` and the second harness and runs `harness-pm sync`.
*   **Then:** Both harnesses deploy their plugins independently without modifying `ConfigRepository`, `GitService`, `PluginService`, or `AgyHarnessService`, and `GitService.update_excludes(...)` writes the deduplicated union of exclude paths once per physical `.git/info/exclude` file without overwriting either harness's entries.

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### Package & Directory Layout

The codebase moves from root `harness_pm.py` into a standard `src`-layout Python package `src/harness_pm/` managed by `pyproject.toml` (`package-dir = {"" = "src"}`, `requires-python = ">=3.11"`). Single-class modules use PascalCase filenames matching the class name (`PluginService.py`, `DIContainer.py`, `IConfigRepository.py`); multi-function utility modules, `exceptions.py`, and the CLI entrypoint use `snake_case.py`. All `__init__.py` files remain empty (zero barrel re-exports) so `dependency-injector` package scanning cannot trigger circular imports.

```text
harness-pm/
├── pyproject.toml                       # Build metadata, deps, [project.scripts], pytest & mypy config
├── AGENTS.md                            # Updated project architecture and tooling rules
├── README.md                            # Updated venv setup, editable install, and harness-pm CLI docs
├── src/
│   └── harness_pm/
│       ├── __init__.py
│       ├── core/
│       │   ├── __init__.py
│       │   ├── Config.py                # Frozen Pydantic runtime settings (home_dir, timeout)
│       │   └── container/
│       │       ├── __init__.py
│       │       ├── DIContainer.py       # DeclarativeContainer (imports interfaces only)
│       │       ├── IInstaller.py        # Abstract installer interface
│       │       └── DefaultInstaller.py  # Wires concrete Config, Logger, Repository, and Services
│       ├── domain/
│       │   ├── __init__.py
│       │   ├── exceptions.py            # HarnessPmError hierarchy (7 domain exceptions)
│       │   ├── entities/
│       │   │   ├── __init__.py
│       │   │   ├── RepoConfig.py        # Frozen Pydantic entity (name, url)
│       │   │   ├── ProjectConfig.py     # Frozen Pydantic entity (path, plugins)
│       │   │   └── PluginSource.py      # Frozen Pydantic entity (repo_name, plugin_name, source_dir)
│       │   ├── interfaces/
│       │   │   ├── __init__.py
│       │   │   ├── IConfigRepository.py
│       │   │   ├── IGitService.py
│       │   │   ├── IHarnessService.py
│       │   │   └── IPluginService.py
│       │   ├── repositories/
│       │   │   ├── __init__.py
│       │   │   └── ConfigRepository.py  # Loads & structurally validates repos.json + projects.json
│       │   └── services/
│       │       ├── __init__.py
│       │       ├── GitService.py        # Git cache sync + harness-agnostic .git/info/exclude patching
│       │       ├── PluginService.py     # Orchestrator facade + internal harness Strategy map
│       │       └── harnesses/
│       │           ├── __init__.py
│       │           └── AgyHarnessService.py  # AGY discovery, marker-safe deploy, exclude paths
│       ├── instruments/
│       │   ├── __init__.py
│       │   └── cli.py                   # argparse CLI entrypoint (harness-pm)
│       └── utils/
│           ├── __init__.py
│           ├── filesystem.py            # Windows-safe rmtree, JSON read, rollback-safe swap
│           ├── git_exclude.py           # Worktree gitdir/commondir resolution, marker-block patcher
│           └── validation.py            # Safe identifier validation (path traversal & whitespace)
└── tests/
    ├── conftest.py                      # Shared git/config fixtures & DI container teardown helper
    ├── unit/                            # Unit tests (utils, repository, services, DI wiring)
    └── integration/                     # End-to-end sync, worktree, CLI, and on-disk parity tests
```

### Component Interactions & Data Flow

```text
CLI (instruments/cli.py: harness-pm sync [--home PATH])
  │
  ├─► Configures CLI stdout logger & builds immutable Config(home_dir=...)
  ├─► Instantiates DIContainer()
  └─► try:
        DefaultInstaller(container, config, logger=cli_logger).install()
        container.plugin_service().sync()
      finally:
        container.unwire()  &  detach CLI stdout handler
          │
          ▼
PluginService (IPluginService)  ──[injected harnesses map from DefaultInstaller: {"AGY": AgyHarnessService}]
  │
  ├──(1)──► ConfigRepository (IConfigRepository)
  │           Reads & validates repos.json / projects.json (Pydantic fields + cross-entity checks)
  │           Returns dict[str, RepoConfig] & list[ProjectConfig]
  │
  ├──(2)──► Unified Pre-Flight (before any network/git call or disk write)
  │           • Validates all declared harness names exist in harnesses map -> UnsupportedHarnessError
  │           • Validates every project.path.is_dir() -> ConfigError
  │           • Calls GitService.validate_exclude(project.path) for all projects -> ConfigError
  │           • Calls IHarnessService.validate_project_deploy(project.path, plugin_names) for non-empty harnesses -> UnmanagedPluginConflictError / ConfigError
  │           • Collects referenced (harness_name, repo_name) pairs (unused repos skipped)
  │
  ├──(3)──► GitService (IGitService)
  │           • Clones missing repos via temp sibling dir or runs fetch --prune + pull --ff-only
  │           • Enforces GIT_TERMINAL_PROMPT=0, timeout, URL sanitization, and raw origin URL match
  │
  ├──(4)──► IHarnessService.discover_repo_plugins(repo_name, repo_dir)
  │           • Scoped strictly to (harness_name, repo_name) pairs with non-empty plugin requests
  │           • Resolves desired plugins per (project, harness) -> PluginNotFoundError
  │
  └──(5)──► Apply Phase
              • For each project, iterates over ALL registered harnesses (passing {} when omitted)
              • Calls IHarnessService.deploy_project(project_path, desired)  [void Command-Query Separation (CQS) command]
              • Calls IHarnessService.get_exclude_paths(plugin_names)        [pure CQS query]
              • Passes project_excludes: dict[Path, list[str]] once to GitService.update_excludes(...)
              • GitService groups by physical info/exclude target (handling linked worktrees), deduplicates, and writes each file once
```

### Composition Root & DI Lifecycle (`src/harness_pm/core/`)

*   **`Config.py`**: Immutable Pydantic `BaseModel` (`ConfigDict(frozen=True)`) holding `home_dir: Path` and `git_timeout_seconds: int = 120` (validated `gt=0`). Exposes derived read-only properties `cache_dir -> Path` (`home_dir / "cache"`), `repos_config_path -> Path` (`home_dir / "repos.json"`), and `projects_config_path -> Path` (`home_dir / "projects.json"`). Constructed explicitly from CLI arguments or test `tmp_path` with no global `.env` dependency.
*   **`DIContainer.py`**: Subclass of `dependency_injector.containers.DeclarativeContainer`:
    *   Declares `wiring_config = containers.WiringConfiguration(packages=["harness_pm.domain"])`. In `dependency-injector>=4.45`, instantiating `DIContainer()` automatically scans the configured packages and patches constructors using `Provide[DIContainer.xxx]` default arguments without requiring `@inject` decorators or an explicit `container.wire()` call.
    *   Imports **only** `logging.Logger`, `Config`, and abstract interfaces from `harness_pm.domain.interfaces.*` — never concrete repositories or services — keeping the import graph acyclic.
    *   Declares typed providers compatible with `providers.Object(...)` and `providers.Factory(...)` overrides:
        *   `config: providers.Provider[Config] = providers.Dependency(instance_of=Config)`
        *   `logger: providers.Provider[Logger] = providers.Dependency(instance_of=Logger)`
        *   `config_repository: providers.Provider[IConfigRepository] = providers.AbstractFactory(IConfigRepository)`
        *   `git_service: providers.Provider[IGitService] = providers.AbstractFactory(IGitService)`
        *   `plugin_service: providers.Provider[IPluginService] = providers.AbstractFactory(IPluginService)`
*   **`IInstaller.py` & `DefaultInstaller.py`**: `DefaultInstaller(container: DIContainer, config: Config, logger: Logger | None = None)` overrides `config` and `logger` with `providers.Object(...)` (defaulting to a plain `logging.getLogger("harness_pm")` with `NullHandler` when `logger` is omitted, keeping CLI stdout formatting out of the composition root), overrides `config_repository` and `git_service` with `providers.Factory(...)`, and constructs the harness strategy dict (`{"AGY": AgyHarnessService(logger=resolved_logger)}`) to pass into `providers.Factory(PluginService, harnesses=harnesses)`.
*   **Container Teardown Contract**: Because `WiringConfiguration` patches constructor defaults at the module level, both `cli.main()` and `pytest` fixtures MUST wrap `DefaultInstaller(container, config).install()` and execution inside `try: ... finally: container.unwire()` so module-level wiring state is reset even if installation or sync fails.

### Domain Entities & Exceptions (`src/harness_pm/domain/`)

*   **Entities (`entities/`)**: All three domain entities inherit from `pydantic.BaseModel` with `ConfigDict(frozen=True)` and contain zero business methods:
    *   `RepoConfig(name: str, url: str)` — one entry in `repos.json` (`[{"name": "<repo>", "url": "<git-url>"}]`).
    *   `ProjectConfig(path: Path, plugins: dict[str, dict[str, list[str]]])` — one entry in `projects.json` (`[{"path": "<abs-path>", "plugins": {"<harness>": {"<repo>": ["<plugin>", ...]}}}]`).
    *   `PluginSource(repo_name: str, plugin_name: str, source_dir: Path)` — resolved plugin source location discovered inside a cached repository.
*   **Exceptions (`exceptions.py`)**: Retains the 7-class hierarchy rooted at `HarnessPmError`: `ConfigError`, `UnsupportedHarnessError`, `PluginCollisionError`, `PluginNotFoundError`, `UnmanagedPluginConflictError`, `GitError`. Domain components catch `pydantic.ValidationError` and stdlib `ValueError` / `OSError` from `utils/` and translate them into the matching `HarnessPmError` subclass (`ConfigError` for config/manifest/marker parsing, `GitError` for git subprocess and `.git/info/exclude` I/O failures, `HarnessPmError` for deployment filesystem I/O failures) so CLI error handling catches all operational errors under `HarnessPmError`.

### Domain Interfaces & Service Responsibilities (`src/harness_pm/domain/`)

1. **Repository (`IConfigRepository` / `ConfigRepository`)**:
   *   Auto-injects `config: Config = Provide[DIContainer.config]`.
   *   `load_repos() -> dict[str, RepoConfig]` and `load_projects(repos: dict[str, RepoConfig]) -> list[ProjectConfig]`.
   *   Delegates structural and field-level validation (JSON field types, safe names, non-empty URLs, expanded absolute paths) to Pydantic `model_validate` / field validators (wrapping `pydantic.ValidationError` into `ConfigError`), and enforces cross-entity referential checks in `ConfigRepository` (duplicate repo names, OS-normalized duplicate project paths, unknown repo references, and duplicate plugin names both within a single repo list and across repos within a harness raising `PluginCollisionError`).
   *   Contains **zero** hardcoded harness names (`SUPPORTED_HARNESS` is removed from the repository layer).
2. **Git Service (`IGitService` / `GitService`)**:
   *   Auto-injects `config: Config = Provide[DIContainer.config]` and `logger: Logger = Provide[DIContainer.logger]`.
   *   `get_repo_dir(repo_name: str) -> Path`: Returns `self._config.cache_dir / repo_name`.
   *   `sync_repos(repos: list[RepoConfig]) -> None`: Clones missing repositories into a temporary sibling directory inside `cache_dir` before renaming to `repo_dir` on success (removing the temp directory on failure or timeout so partial clones cannot corrupt cache). For existing repos, verifies `.git` exists and compares `git config --get remote.origin.url` (raw stored URL, avoiding `~/.gitconfig` `insteadOf` rewrites) against `repo.url`, raising `GitError` with the cache directory path on mismatch before running `git fetch --prune` and `git pull --ff-only`. Enforces `timeout=self._config.git_timeout_seconds`, `env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}`, and sanitizes URL userinfo (`user:pass@`) before logging or formatting `GitError`.
   *   `validate_exclude(project_path: Path) -> None`: Resolves `.git/info/exclude` (if the project is a git repo) and validates existing `# harness-pm start` / `# harness-pm end` markers without modifying disk, raising `ConfigError` on malformed or reversed markers.
   *   `update_excludes(project_excludes: dict[Path, list[str]]) -> None`: Accepts a mapping of `project_path -> relative POSIX exclude paths` (e.g., `".agents/plugins/rm/"`). Internally resolves each project's physical `info/exclude` path via `utils/git_exclude.py` (skipping non-git projects), groups and deduplicates paths across all projects sharing the same physical `commondir/info/exclude` file (linked worktrees), creates `.git/info/` if missing, writes each distinct exclude file at most once via `utils/filesystem.write_text_atomic` when content changes, and translates `OSError` to `GitError` and `ValueError` to `ConfigError`.
3. **Harness Service (`IHarnessService` / `services/harnesses/AgyHarnessService.py`)**:
   *   Has **zero** dependency on `IGitService` and is **not** registered as a DI container provider (instantiated by `DefaultInstaller` and passed into `PluginService`).
   *   `discover_repo_plugins(repo_name: str, repo_dir: Path) -> dict[str, PluginSource]`: Walks `repo_dir` top-down, checking native AGY manifests (`plugin.json` or `.antigravity-plugin/plugin.json`) on `current_dir` *before* filtering out hidden subdirectories so `.antigravity-plugin` is detected while `.git` and `.claude-plugin` are skipped. Prunes recursion inside discovered plugin roots, resolves name from manifest `"name"` (falling back to `plugin_dir.name` only when `"name"` is `None`), and rejects duplicates with `PluginCollisionError`.
   *   `validate_project_deploy(project_path: Path, plugin_names: Collection[str]) -> None`: Pure pre-flight check (run before git network sync) verifying `.agents` / `.agents/plugins` (when present) are directories rather than regular files (`ConfigError`), and ensuring no requested plugin target exists (`target_dir.exists() or target_dir.is_symlink()`) without `.harness-pm-managed` (`UnmanagedPluginConflictError`).
   *   `deploy_project(project_path: Path, desired: dict[str, PluginSource]) -> None`: Void CQS command. Removes stale managed directories (`managed - desired.keys()`) and installs each desired plugin via `utils/filesystem.install_directory_with_rollback`, translating `OSError` to `HarnessPmError`. Does not create `.agents/plugins` when `desired` is empty.
   *   `get_exclude_paths(plugin_names: list[str]) -> list[str]`: Pure CQS query returning `[f".agents/plugins/{name}/" for name in sorted(plugin_names)]`.
4. **Orchestrator Service (`IPluginService` / `PluginService`)**:
   *   Accepts `harnesses: dict[str, IHarnessService]` as an explicit constructor parameter (populated by `DefaultInstaller`, zero concrete harness imports in `PluginService.py`) and auto-injects `config_repository`, `git_service`, and `logger`.
   *   `sync() -> None`: Executes the 5-step fail-fast pipeline shown above — running one unified pre-flight pass (harnesses, project directories, `.git/info/exclude` markers, and unmanaged-plugin conflicts) before any git network call; scoping repo discovery strictly to referenced `(harness_name, repo_name)` pairs; deploying across all registered harnesses per project (passing `{}` when omitted so stale plugins are removed); and handing `{project.path: aggregated_exclude_paths}` once to `git_service.update_excludes(...)`.

### Stateless Utilities (`src/harness_pm/utils/`)

Utility modules have **zero imports from `harness_pm.domain` or `harness_pm.core`** and raise only stdlib exceptions (`ValueError`, `OSError`):

*   `filesystem.py`:
    *   `remove_directory(path: Path) -> None`: Cross-platform recursive deletion clearing Windows read-only bits (`onexc` on Python 3.12+, `onerror` on Python 3.11).
    *   `read_json_file(file_path: Path) -> Any`: UTF-8 JSON reader.
    *   `install_directory_with_rollback(source_dir: Path, target_dir: Path, marker_filename: str, marker_payload: dict[str, str]) -> None`: Copies `source_dir` into a temp staging dir inside `target_dir.parent` (same volume, `symlinks=False`, ignoring `.git`, using `shutil.copy2`), writes the ownership marker JSON, moves an existing `target_dir` aside to a temporary backup via `os.rename()`, moves staged dir into `target_dir` via `os.rename()`, deletes the backup directory **only** after the swap succeeds, attempts rollback via `os.rename()` if the swap raises `OSError` (preserving the backup if rollback also fails), and removes only the temp staging dir in `finally:`.
    *   `write_text_atomic(file_path: Path, content: str) -> None`: Writes UTF-8 content to a temp file inside `file_path.parent` and replaces `file_path` via `os.replace()`.
*   `git_exclude.py`:
    *   Co-locates `EXCLUDE_START_MARKER = "# harness-pm start"` and `EXCLUDE_END_MARKER = "# harness-pm end"`.
    *   `resolve_exclude_path(project_path: Path) -> Path | None`: Resolves `.git/info/exclude` for standard repos and linked worktrees (`gitdir:` + `commondir`).
    *   `build_updated_exclude_content(existing: str, exclude_paths: list[str]) -> str`: Pure marker-block patcher using the co-located markers, raising `ValueError` on missing pair or reversed markers.
*   `validation.py`:
    *   `validate_safe_name(value: Any, field_name: str) -> str`: Rejects non-strings, empty/padded strings, `.`, `..`, `/`, `\`, and `\x00` with `ValueError`.
    *   `sanitize_url(url: str) -> str`: Strips embedded userinfo (`user:pass@`) from HTTP/HTTPS/SSH URLs before logging or error formatting.

### CLI Delivery, Logging, and Static Typing (`src/harness_pm/instruments/cli.py` & `pyproject.toml`)

*   **CLI Entrypoint (`instruments/cli.py`)**: `argparse` CLI registered in `pyproject.toml` as `harness-pm = "harness_pm.instruments.cli:main"`. Accepts optional positional `command` (`"sync"`, default `"sync"`) and `--home` (default `Path.home() / ".harness-pm"`). Configures a `logging.Logger("harness_pm")` with `propagate = False` and a `StreamHandler(sys.stdout)` (`"%(message)s"`) at `INFO` level, builds `Config(home_dir=args.home.expanduser())`, instantiates `DIContainer()`, wraps `DefaultInstaller(container, config, logger=cli_logger).install()` and `container.plugin_service().sync()` inside `try: ... finally:` (calling `container.unwire()` and detaching the CLI stdout handler), catches `HarnessPmError` to print `Error: {exc}` to `stderr`, and exits with code `1`.
*   **Logging**: Zero `print()` calls inside `src/harness_pm/domain/`. Delivery layers (`instruments/cli.py`, future `web/`) own log handler configuration and teardown; when `DefaultInstaller` receives `logger=None`, it provides a plain logger with `NullHandler` so tests and non-CLI callers experience zero stdout side effects.
*   **Static Type Checking (`mypy`)**: Configured in `pyproject.toml` under `[tool.mypy]` with `plugins = ["pydantic.mypy"]`, `python_version = "3.11"`, `files = ["src", "tests"]`, `disallow_untyped_defs = true`, `disallow_incomplete_defs = true`, `check_untyped_defs = true`, `no_implicit_optional = true`, `warn_return_any = true`, and `warn_unused_ignores = true`. Narrow `# type: ignore[assignment]` on `Provide[DIContainer.xxx]` defaults and `# type: ignore[type-abstract]` on `AbstractFactory(ABC)` providers keep full strict checking active across all method bodies and call sites.

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: Keep Single-File `harness_pm.py` (Stdlib-Only)

*   **Pros:** Zero external dependencies, zero installation steps (`python harness_pm.py sync`), minimal file count (~958 lines total), and no container wiring overhead.
*   **Cons:** Mixes configuration parsing, git subprocess execution, AGY manifest discovery, filesystem deployment, `.git/info/exclude` editing, and CLI argument handling in one file; blocks adding additional harnesses, global plugins, and a future web interface.
*   **Reason for Rejection:** `harness_pm.py` was a temporary reference script; supporting multiple harnesses, global plugins, and a future web UI requires separated entities, storage, services, and a shared composition root.

### Alternative B: Pure Stdlib Constructor Injection Without `dependency-injector`

*   **Pros:** Zero compiled Cython runtime dependencies, zero `mypy` friction with `Provide[...]` defaults, no global `wiring_config` state requiring `container.unwire()`, and direct pure-Python assembly.
*   **Cons:** Provides no standardized DI container (`DIContainer` + `IInstaller`) when wiring expands to cover a future `web/` delivery layer alongside CLI tools.
*   **Reason for Rejection:** Introducing `dependency-injector` in `venv` now establishes a consistent composition root before `web/` and additional harnesses increase collaborator graph complexity.

### Alternative C: Manual Dependency Wiring Inside `DefaultInstaller` (No `Provide[DIContainer.xxx]` in `domain/`)

*   **Pros:** Keeps `src/harness_pm/domain/` free of `dependency-injector` and `DIContainer` imports and eliminates `# type: ignore[assignment]` comments on constructor defaults.
*   **Cons:** Requires updating explicit constructor wiring in `DefaultInstaller` whenever a service adds or changes a collaborator.
*   **Reason for Rejection:** `WiringConfiguration(packages=["harness_pm.domain"])` with `Provide[DIContainer.xxx]` and zero `@inject` decorators automates collaborator wiring across domain classes while keeping imports acyclic by restricting `DIContainer` to interface imports only.

### Alternative D: Separate `factories/` Layer and Split Config Repositories

*   **Pros:** Mirrors full enterprise DDD templates (`IRepoConfigRepository`, `IProjectConfigRepository`, `IFactory` implementations per entity).
*   **Cons:** Adds trivial one-line factories (`return Entity(**data)`) and splits two small coupled JSON files (`repos.json` and `projects.json`) across extra files and interfaces.
*   **Reason for Rejection:** One-line entity factories and splitting two small declarative JSON config files add indirection and boilerplate without solving a concrete maintenance or scaling problem; a single `ConfigRepository` builds both entities directly.

### Alternative E: DI-Managed Harness Factory or Harness Resolution Inside `ConfigRepository`

*   **Pros:** Registering each harness in `DIContainer` via a dedicated factory makes harness lookup container-driven; resolving harness types inside `ConfigRepository` attaches behavior immediately during load.
*   **Cons:** `dependency-injector` lacks an `AbstractDict` provider (requiring extra container boilerplate for strategy maps), and resolving harness services inside `ConfigRepository` couples the repository and pure data entities to concrete harness implementations while splitting the source of truth for `UnsupportedHarnessError`.
*   **Reason for Rejection:** Assembling the `harnesses` dict inside `DefaultInstaller` and passing it into `PluginService` avoids container-level factory boilerplate, keeps both `ConfigRepository` and `PluginService` decoupled from concrete harness classes, and centralizes pre-flight harness validation.

### Alternative F: Dynamic `Launcher` / `IInstrument` / `importlib` CLI Framework and Nested Subdomains

*   **Pros:** Supports dynamic discovery of many independent CLI tools (`instruments/<Tool>/__init__.py` loaded via `importlib`) and multi-subdomain isolation (`domain/<subdomain>/`).
*   **Cons:** Adds dynamic module dispatch, abstract instrument boilerplate, and extra directory nesting for an application with one domain (`harness_pm`) and one CLI entrypoint.
*   **Reason for Rejection:** Dynamic CLI discovery and extra subdomain nesting add file indirection with no benefit for a single-domain package with one CLI command.

### Alternative G: Stdlib `@dataclass(frozen=True)` Instead of `pydantic.BaseModel`

*   **Pros:** Avoids adding `pydantic` (`pydantic-core`) as a runtime dependency and requires no `ValidationError` -> `ConfigError` translation.
*   **Cons:** Requires separate Pydantic schema models or later entity migration when adding a FastAPI `web/` layer.
*   **Reason for Rejection:** `pydantic.BaseModel` (`frozen=True`) provides runtime schema validation out of the box and allows direct reuse of domain entities in future FastAPI `web/` endpoints.

### Alternative H: Root `src/` Package Layout (`requirements.txt` + `pytest.ini` or Top-Level `src` Install)

*   **Pros:** Avoids `pip install -e .` when invoked only from the repository root via `python -m src.instruments.cli`.
*   **Cons:** Without editable install, `python -m src.instruments.cli` fails with `ModuleNotFoundError` outside the repo root; installing a top-level package named `src` into `site-packages` is non-standard and risks name collisions.
*   **Reason for Rejection:** Standard `pyproject.toml` with `src/harness_pm/` provides `harness-pm` console script invocation from any working directory without `site-packages` name collisions or `sys.path` modifications.

### Alternative I: `pyright` or IDE-Only Type Checking Instead of `mypy`

*   **Pros:** `pyright` runs faster and handles Pydantic v2 without a plugin; IDE-only checking avoids `# type: ignore` annotations around `Provide[...]`.
*   **Cons:** `pyright` introduces Node.js/`nodeenv` tooling and is not natively integrated into PyCharm; IDE-only checking provides no automated CLI gate alongside `pytest`.
*   **Reason for Rejection:** `mypy` with the `pydantic.mypy` plugin runs purely in Python `venv`, integrates with PyCharm, and provides an automated CLI verification gate alongside `pytest`.

### Alternative J: Mechanical 100-Line Class Splitting and Dockerized Runtime

*   **Pros:** Strictly satisfies a literal 100-line ceiling per class and isolates OS/Python versions inside containers.
*   **Cons:** Mechanical splitting fragments related methods into tiny single-purpose classes; Docker adds container volume-mounting overhead to a local tool that edits host project directories and `~/.harness-pm/`.
*   **Reason for Rejection:** A 100-line class size serves as a design review checkpoint to spot responsibility leaks rather than a hard split trigger, and running directly in a local Python `venv` avoids Docker overhead on host filesystem operations.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **On-Disk Format Parity & Rollback Safety:** Preserve exact compatibility for `~/.harness-pm/{repos.json,projects.json,cache/<repo>}`, `.agents/plugins/<name>/.harness-pm-managed` JSON marker contents, and `# harness-pm start` / `# harness-pm end` blocks in `.git/info/exclude` (including linked git worktrees via `commondir`). Plugin replacement stages inside `target_dir.parent` (same volume on Windows) and uses `os.rename()` backup-swap rollback; `.git/info/exclude` writes use temp-file + `os.replace()`. Recursive cleanup clears Windows read-only attributes on both Python 3.11 (`onerror`) and 3.12+ (`onexc`).
*   **Operational Reliability & Security:** Git subprocess calls enforce `GIT_TERMINAL_PROMPT=0` and `config.git_timeout_seconds`, clone into temporary sibling directories before renaming, verify raw `remote.origin.url` against `RepoConfig.url`, and strip URL userinfo (`user:pass@`) before logging or formatting `GitError`. Safe-name validation rejects path traversal tokens (`/`, `\`, `\x00`, `.`, `..`) and leading/trailing whitespace.
*   **Future Concurrency Readiness (`web/`):** Services hold no mutable cross-call state, each CLI run resets module wiring via `container.unwire()`, and sync orchestration stays centralized in `PluginService.sync()` so an exclusive `home_dir` lock (in-process + file lock) can be added in one place before multi-request `web/` concurrency is enabled.

--------------------------------------------------------------------------------

## Risks & Mitigations

*   **Process-Global `WiringConfiguration` State:** `dependency-injector` patches module-level `__init__` defaults globally, so two active `DIContainer` instances with different `Config` objects cannot coexist concurrently in one process. *Mitigation:* CLI runs and `pytest` fixtures unconditionally invoke `container.unwire()` inside `finally:` / fixture teardown; any future `web/` server must instantiate and wire one long-lived app-scoped container at process startup rather than per request.
*   **Shared `commondir/info/exclude` Across Linked Git Worktrees:** Two `projects.json` entries pointing to a main repository and its linked worktree have distinct paths yet share one physical `commondir/info/exclude` file. *Mitigation:* `GitService.update_excludes(project_excludes)` resolves physical `info/exclude` paths internally, unions deduplicated paths across all projects sharing a `commondir`, and writes each file once (inherent Git boundary: unioned paths are ignored in sibling worktrees sharing that `commondir`).
*   **Missing `"harness"` Field in `.harness-pm-managed`:** Existing on-disk marker JSON stores `{"managed_by", "repo", "plugin"}` without a `"harness"` key. *Mitigation:* Retained verbatim for on-disk parity with existing AGY deployments; if a future harness ever shares `.agents/plugins/`, add an optional `"harness"` field (defaulting to `"AGY"` for legacy markers) before onboarding that harness.
*   **No Cross-Project Rollback:** A mid-apply I/O failure on project N leaves projects 1..N-1 already deployed. *Mitigation:* All schema, harness, project-directory, `.git/info/exclude` marker, and unmanaged-plugin conflict checks execute in the single unified pre-flight pass before any git call or project directory mutation; per-plugin swaps preserve backups on double-fault.
*   **Compiled Dependency Wheels and `# type: ignore` Scope:** `dependency-injector` (Cython) and `pydantic-core` (Rust) require prebuilt wheels on Windows, and `# type: ignore[assignment]` on `Provide[...]` defaults could hide type drift if applied broadly. *Mitigation:* Pin wheel-compatible versions (`dependency-injector>=4.45`, `pydantic>=2.7`), enable `warn_unused_ignores = true` in `mypy`, restrict ignores strictly to DI marker lines, and verify real wiring in `tests/unit/test_di_container.py`.

--------------------------------------------------------------------------------

## Additional Resources

*   Predecessor ideation brief: [concepts_brief.md](concepts_brief.md)
*   Pre-refactor baseline script and tests (scheduled for deletion): [harness_pm.py](../../harness_pm.py), [test_harness_pm.py](../../tests/test_harness_pm.py)
*   Project guidelines and user docs: [AGENTS.md](../../AGENTS.md), [README.md](../../README.md)
*   Local Python coding conventions (`~/.ai_context/python.md`) and an internal reference `DeclarativeContainer` / `IInstaller` layout.

## Future Improvements

*   **Additional AI Harnesses:** Add concrete `IHarnessService` implementations (e.g., Claude Code, Codex, Cursor) under `src/harness_pm/domain/services/harnesses/` and register them in `DefaultInstaller`.
*   **Global User-Level Plugins:** Extend `IHarnessService` targets beyond project roots to harness-specific user-home directories without invoking `.git/info/exclude`.
*   **Web Interface (`src/harness_pm/web/`):** Reuse a single app-scoped `DIContainer` and `IPluginService` behind FastAPI routes, adding config write CRUD (`save`/`delete`) to `IConfigRepository` and an exclusive `home_dir` sync lock.
*   **Dry-Run / Sync Plan Preview:** Expose a read-only `plan_sync()` query returning planned installs/removals for CLI `--dry-run` and web preview UIs.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create, Modify, or Delete

#### 1. `pyproject.toml` (Create)

*   **Type / Scope:** Build, packaging, dependency, pytest, and mypy configuration.
*   **Proposed Changes:**
    *   Configure `[build-system]` using `setuptools>=68`, `[project]` with `name = "harness-pm"`, `version = "0.2.0"`, `requires-python = ">=3.11"`, dependencies `dependency-injector>=4.45` and `pydantic>=2.7`, and optional `dev = ["pytest>=8.0", "mypy>=1.10"]`.
    *   Register `[project.scripts]` entrypoint `harness-pm = "harness_pm.instruments.cli:main"` and `[tool.setuptools.packages.find]` with `where = ["src"]`.
    *   Configure `[tool.pytest.ini_options]` (`testpaths = ["tests"]`) and `[tool.mypy]` as specified in `Technical Plan -> CLI Delivery, Logging, and Static Typing`.
*   **Rationale:** Enables editable installation (`pip install -e ".[dev]"`), provides `harness-pm` from any directory without `sys.path` modifications, and centralizes `pytest` and `mypy` configuration.

#### 2. `.gitignore` (Modify)

*   **Type / Scope:** Repository ignore rules.
*   **Proposed Changes:** Append `*.egg-info/`, `build/`, and `dist/`.
*   **Rationale:** Keeps editable-install build artifacts out of `git status`.

#### 3. `harness_pm.py` (Delete)

*   **Type / Scope:** Legacy monolith removal.
*   **Proposed Changes:** Delete root `harness_pm.py` after migrating behavior into `src/harness_pm/`.
*   **Rationale:** Prevents root module shadowing against the installed `harness_pm` package.

#### 4. `AGENTS.md` (Modify)

*   **Type / Scope:** Project engineering guidelines.
*   **Proposed Changes:** Replace stdlib-only and single-file constraints with the new package rules: Python 3.11+ in local `venv` (no Docker), `src/harness_pm/` layout, `DIContainer`/`IInstaller`/`DefaultInstaller` wiring (`WiringConfiguration(packages=["harness_pm.domain"])`, no `@inject`, interface-only `DIContainer` imports, empty `__init__.py`, `container.unwire()` teardown), frozen `pydantic.BaseModel` entities, PascalCase single-class filenames, 100-line class size as a review checkpoint, zero `print()` in `domain/`, and `pytest` / `mypy` verification commands.
*   **Rationale:** Keeps repository rules aligned with the decomposed architecture.

#### 5. `README.md` (Modify)

*   **Type / Scope:** User documentation.
*   **Proposed Changes:** Update requirements (Python 3.11+, `venv`, `pip install -e .`) and CLI examples (`harness-pm sync`, `harness-pm sync --home <path>`); preserve `repos.json`, `projects.json`, and `sync` behavior docs.
*   **Rationale:** Reflects the new installable package and CLI entrypoint.

#### 6. Package Marker `__init__.py` Files (Create — 11 Empty Files)

*   **Type / Scope:** Empty package markers for `src/harness_pm/`, `core/`, `core/container/`, `domain/`, `domain/entities/`, `domain/interfaces/`, `domain/repositories/`, `domain/services/`, `domain/services/harnesses/`, `instruments/`, and `utils/`.
*   **Proposed Changes:** Create each file empty (trailing newline only, zero barrel re-exports).
*   **Rationale:** Required for `pkgutil.walk_packages` inside `WiringConfiguration` while preventing circular imports.

#### 7. `src/harness_pm/core/Config.py` (Create)

*   **Type / Scope:** Runtime configuration value object (`pydantic.BaseModel`).
*   **Proposed Changes:** Define `Config(BaseModel)` with `ConfigDict(frozen=True)`, fields `home_dir: Path` and `git_timeout_seconds: int = Field(default=120, gt=0)`, and derived read-only properties `cache_dir -> Path`, `repos_config_path -> Path`, and `projects_config_path -> Path`.
*   **Rationale:** Encapsulates runtime paths and git timeout per invocation without global `.env` coupling or unused settings.

#### 8. `src/harness_pm/core/container/DIContainer.py` (Create)

*   **Type / Scope:** DI container (`DeclarativeContainer`).
*   **Proposed Changes:** Implement the interface-only container specified in `Technical Plan -> Composition Root & DI Lifecycle`: `WiringConfiguration(packages=["harness_pm.domain"])`, `providers.Dependency(instance_of=Config)` / `providers.Dependency(instance_of=Logger)`, and `providers.AbstractFactory` providers for `IConfigRepository`, `IGitService`, and `IPluginService` (with `# type: ignore[type-abstract]` on all three `ABC` factory declarations as required by `mypy`).
*   **Rationale:** Single acyclic composition root compatible with `providers.Object` and `providers.Factory` overrides.

#### 9. `src/harness_pm/core/container/IInstaller.py` (Create)

*   **Type / Scope:** Abstract installer interface (`ABC`).
*   **Proposed Changes:** Define `IInstaller(ABC)` with abstract `install(self) -> None`.
*   **Rationale:** Decouples container setup from concrete installer implementations.

#### 10. `src/harness_pm/core/container/DefaultInstaller.py` (Create)

*   **Type / Scope:** Concrete `IInstaller` implementation.
*   **Proposed Changes:** Implement `__init__(self, container: DIContainer, config: Config, logger: Logger | None = None) -> None` and `install(self) -> None` overriding `config`, `logger` (defaulting to a plain logger with `NullHandler` when `logger` is `None`), `config_repository`, `git_service`, and `plugin_service` (`providers.Factory(PluginService, harnesses={"AGY": AgyHarnessService(logger=resolved_logger)})`).
*   **Rationale:** Centralizes concrete provider and harness strategy registration while keeping CLI stdout formatting out of the composition root.

#### 11. `src/harness_pm/domain/exceptions.py` (Create)

*   **Type / Scope:** Domain exception hierarchy.
*   **Proposed Changes:** Define `HarnessPmError` and its six subclasses (`ConfigError`, `UnsupportedHarnessError`, `PluginCollisionError`, `PluginNotFoundError`, `UnmanagedPluginConflictError`, `GitError`).
*   **Rationale:** Shared dependency-free error hierarchy caught uniformly at the CLI boundary.

#### 12. `src/harness_pm/domain/entities/RepoConfig.py` (Create)

*   **Type / Scope:** Domain entity (`pydantic.BaseModel`).
*   **Proposed Changes:** Define frozen `RepoConfig(name: str, url: str)` with zero business methods.
*   **Rationale:** Typed representation of one `repos.json` entry.

#### 13. `src/harness_pm/domain/entities/ProjectConfig.py` (Create)

*   **Type / Scope:** Domain entity (`pydantic.BaseModel`).
*   **Proposed Changes:** Define frozen `ProjectConfig(path: Path, plugins: dict[str, dict[str, list[str]]])` with zero business methods.
*   **Rationale:** Typed representation of one `projects.json` entry.

#### 14. `src/harness_pm/domain/entities/PluginSource.py` (Create)

*   **Type / Scope:** Domain entity (`pydantic.BaseModel`).
*   **Proposed Changes:** Define frozen `PluginSource(repo_name: str, plugin_name: str, source_dir: Path)` with zero business methods.
*   **Rationale:** Typed discovery-to-deployment plugin descriptor.

#### 15. `src/harness_pm/domain/interfaces/IConfigRepository.py` (Create)

*   **Type / Scope:** Abstract repository contract (`ABC`).
*   **Proposed Changes:** Define `load_repos(self) -> dict[str, RepoConfig]` and `load_projects(self, repos: dict[str, RepoConfig]) -> list[ProjectConfig]`.
*   **Rationale:** Abstracts config loading for DIP and unit testing.

#### 16. `src/harness_pm/domain/interfaces/IGitService.py` (Create)

*   **Type / Scope:** Abstract git service contract (`ABC`).
*   **Proposed Changes:** Define `get_repo_dir(self, repo_name: str) -> Path`, `sync_repos(self, repos: list[RepoConfig]) -> None`, `validate_exclude(self, project_path: Path) -> None`, and `update_excludes(self, project_excludes: dict[Path, list[str]]) -> None`.
*   **Rationale:** Decouples git cache sync and worktree-aware, harness-agnostic exclude updates from orchestration without leaking `commondir` internals.

#### 17. `src/harness_pm/domain/interfaces/IHarnessService.py` (Create)

*   **Type / Scope:** Abstract harness strategy contract (`ABC`).
*   **Proposed Changes:** Define `discover_repo_plugins(self, repo_name: str, repo_dir: Path) -> dict[str, PluginSource]`, `validate_project_deploy(self, project_path: Path, plugin_names: Collection[str]) -> None`, `deploy_project(self, project_path: Path, desired: dict[str, PluginSource]) -> None`, and `get_exclude_paths(self, plugin_names: list[str]) -> list[str]`.
*   **Rationale:** Isolates harness-specific plugin mechanics behind a CQS-compliant strategy interface with zero Git dependency and single-phase pre-flight validation.

#### 18. `src/harness_pm/domain/interfaces/IPluginService.py` (Create)

*   **Type / Scope:** Abstract orchestrator facade contract (`ABC`).
*   **Proposed Changes:** Define `sync(self) -> None`.
*   **Rationale:** Single domain facade for CLI and future `web/` delivery layers.

#### 19. `src/harness_pm/domain/repositories/ConfigRepository.py` (Create)

*   **Type / Scope:** Concrete `IConfigRepository` implementation.
*   **Proposed Changes:** Auto-inject `config: Config = Provide[DIContainer.config]`; implement `load_repos()` and `load_projects(repos)` per `Technical Plan -> Domain Interfaces & Service Responsibilities` (using Pydantic `model_validate` / field validators for structural and field checks, enforcing cross-entity duplicate/reference/collision rules, translating `FileNotFoundError`/`OSError`/`JSONDecodeError`/`ValueError`/`pydantic.ValidationError` into `ConfigError`, with zero hardcoded harness names).
*   **Rationale:** Harness-agnostic config loading returning frozen Pydantic entities without duplicating Pydantic's built-in validation.

#### 20. `src/harness_pm/domain/services/GitService.py` (Create)

*   **Type / Scope:** Concrete `IGitService` implementation.
*   **Proposed Changes:** Auto-inject `config` and `logger`; implement `get_repo_dir` (`self._config.cache_dir / repo_name`), `sync_repos` (temp-sibling clone, raw `git config --get remote.origin.url` check, `GIT_TERMINAL_PROMPT=0`, timeout, URL sanitization in logs/`GitError`), `validate_exclude` (raising `ConfigError` on bad markers), and `update_excludes(project_excludes)` (grouping and deduplicating paths by resolved physical `info/exclude` target via `utils.git_exclude`, creating `.git/info/` if absent, writing each file once via `utils.filesystem.write_text_atomic`, translating `OSError` -> `GitError` and `ValueError` -> `ConfigError`).
*   **Rationale:** Implements non-interactive git cache sync and atomic, worktree-safe, harness-agnostic exclude patching without stdout coupling.

#### 21. `src/harness_pm/domain/services/harnesses/AgyHarnessService.py` (Create)

*   **Type / Scope:** Concrete `IHarnessService` strategy for `AGY`.
*   **Proposed Changes:** Co-locate AGY constants (`MARKER_FILE_NAME`, `NATIVE_MANIFEST_PATHS`, `PLUGINS_REL_DIR`); accept `logger: Logger` in `__init__`; implement `discover_repo_plugins`, `validate_project_deploy(project_path, plugin_names)` (checking non-file `.agents`/`plugins_root` and `target_dir.exists() or target_dir.is_symlink()` without marker), `deploy_project` (using `install_directory_with_rollback`, skipping `.agents/plugins` creation when `desired` is empty, translating `OSError` -> `HarnessPmError`), and `get_exclude_paths`.
*   **Rationale:** Encapsulates AGY-specific discovery, deployment, and ignore-path conventions.

#### 22. `src/harness_pm/domain/services/PluginService.py` (Create)

*   **Type / Scope:** Concrete `IPluginService` orchestrator facade.
*   **Proposed Changes:** Accept explicit `harnesses: dict[str, IHarnessService]` (wired by `DefaultInstaller`, zero concrete harness imports in `PluginService.py`) and auto-inject `config_repository`, `git_service`, and `logger`; implement the 5-step `sync()` pipeline specified in `Technical Plan -> Component Interactions & Data Flow` (single unified pre-flight pass including `validate_exclude` and `validate_project_deploy` before `sync_repos`, scoped `(harness, repo)` discovery, deployment across all registered harnesses, and one batch `git_service.update_excludes(project_excludes)` call).
*   **Rationale:** Centralizes pre-flight validation, strategy dispatch, stale pruning, and exclude aggregation without concrete harness or Git worktree coupling.

#### 23. `src/harness_pm/instruments/cli.py` (Create)

*   **Type / Scope:** CLI entrypoint (`harness-pm`).
*   **Proposed Changes:** Implement `parse_args(argv)` (`sync` default command, `--home` defaulting to `~/.harness-pm`) and `main(argv)` configuring a stdout `StreamHandler` (`propagate = False`) on `logging.getLogger("harness_pm")`, wrapping `DefaultInstaller(container, config, logger=cli_logger).install()` and `container.plugin_service().sync()` in `try: ... finally:` (unwiring container and detaching the CLI handler), and printing `Error: {exc}` to `stderr` + `sys.exit(1)` on `HarnessPmError`.
*   **Rationale:** Keeps CLI stdout presentation strictly in the delivery layer with guaranteed container and handler teardown.

#### 24. `src/harness_pm/utils/filesystem.py` (Create)

*   **Type / Scope:** Stateless filesystem utilities (zero domain/core imports).
*   **Proposed Changes:** Implement `remove_directory`, `read_json_file`, `install_directory_with_rollback` (temp staging inside `target_dir.parent`, `symlinks=False`, `.git` ignore, `os.rename()` backup-swap deleting backup only after swap succeeds), and `write_text_atomic` (temp file + `os.replace()`).
*   **Rationale:** Reusable cross-platform filesystem primitives shared across future harnesses.

#### 25. `src/harness_pm/utils/git_exclude.py` (Create)

*   **Type / Scope:** Stateless `.git/info/exclude` utilities (zero domain/core imports).
*   **Proposed Changes:** Co-locate `EXCLUDE_START_MARKER = "# harness-pm start"` and `EXCLUDE_END_MARKER = "# harness-pm end"`; implement `resolve_exclude_path` (`.git` dir and worktree `gitdir:`/`commondir`) and `build_updated_exclude_content(existing, exclude_paths)` (raising `ValueError` on malformed/reversed markers).
*   **Rationale:** Pure unit-testable exclude resolution and marker-block patching with co-located marker constants.

#### 26. `src/harness_pm/utils/validation.py` (Create)

*   **Type / Scope:** Stateless validation and URL sanitization helpers (zero domain/core imports).
*   **Proposed Changes:** Implement `validate_safe_name` (raising `ValueError`) and `sanitize_url` (stripping `user:pass@` userinfo from URLs).
*   **Rationale:** Shared identifier validation and credential-safe URL formatting.

#### 27. `tests/test_harness_pm.py` (Delete)

*   **Type / Scope:** Legacy monolithic test file removal.
*   **Proposed Changes:** Replace with `tests/conftest.py`, `tests/unit/`, and `tests/integration/` covering all 14 original test functions plus new unit, DI, worktree, rollback, and pre-flight coverage.
*   **Rationale:** Aligns test layout with the modular `src/harness_pm/` package.

#### 28. `tests/conftest.py` (Create)

*   **Type / Scope:** Shared pytest helpers and DI fixtures.
*   **Proposed Changes:** Provide git/JSON/sample-repo helpers and a `make_app` / `di_container` fixture that runs `container.unwire()` in teardown.
*   **Rationale:** Eliminates fixture duplication and prevents global container wiring leaks between tests.

#### 29. `tests/unit/test_utils.py` (Create)

*   **Type / Scope:** Unit tests for `utils/`.
*   **Proposed Changes:** Cover `validate_safe_name`, `sanitize_url`, `remove_directory` on read-only files, `install_directory_with_rollback` (normal swap, rollback on `OSError`, backup preservation on double-fault), `write_text_atomic`, `resolve_exclude_path` (regular repo, non-git dir, linked worktree), and `build_updated_exclude_content` (in-place update, empty cleanup, malformed/reversed markers).
*   **Rationale:** Verifies low-level utilities and edge cases directly.

#### 30. `tests/unit/test_config_repository.py` (Create)

*   **Type / Scope:** Unit tests for `ConfigRepository`.
*   **Proposed Changes:** Migrate config validation tests (duplicate repo names, unknown repo refs, same-repo and cross-repo plugin collisions, relative and OS-normalized duplicate project paths), add malformed JSON / `pydantic.ValidationError` -> `ConfigError` tests, and verify arbitrary structurally valid harness keys are accepted.
*   **Rationale:** Verifies structural/referential validation and harness decoupling.

#### 31. `tests/unit/test_agy_harness_service.py` (Create)

*   **Type / Scope:** Unit tests for `AgyHarnessService`.
*   **Proposed Changes:** Migrate AGY discovery tests (nested `plugin.json` and `.antigravity-plugin/plugin.json`, skipping `.claude-plugin`, duplicate plugin ID rejection, folder-name fallback only on `None`), plus unit tests for `get_exclude_paths`, `validate_project_deploy` (unmanaged dir, dangling symlink, regular-file `.agents`), and `deploy_project` (staging, marker payload, stale removal, no empty `.agents/plugins` creation on empty desired set, `OSError` -> `HarnessPmError`).
*   **Rationale:** Verifies AGY strategy behavior independently of Git and DI.

#### 32. `tests/unit/test_plugin_service.py` (Create)

*   **Type / Scope:** Unit tests for `PluginService` with fake collaborators.
*   **Proposed Changes:** Verify `UnsupportedHarnessError`, missing project dir, malformed exclude markers, and unmanaged conflicts (including on project #2) all fail in pre-flight before `sync_repos` or any `deploy_project` runs; Step 4 discovery queries only `(harness, repo)` pairs with non-empty requests; omitting a harness key still prunes stale plugins; multiple harnesses aggregate deduplicated paths per project passed in one batch `git_service.update_excludes(project_excludes)` call.
*   **Rationale:** Validates orchestration invariants and multi-harness exclude aggregation without disk/git I/O or worktree internals.

#### 33. `tests/unit/test_di_container.py` (Create)

*   **Type / Scope:** DI wiring and isolation tests.
*   **Proposed Changes:** Verify `DIContainer` + `DefaultInstaller` resolves all providers (including `harnesses` injected into `PluginService`) to concrete instances with zero leaked `Provide` markers, verify consecutive runs with distinct `Config(home_dir=...)` remain isolated after `unwire()`, and verify `cli.main()` stdout handler setup/teardown works cleanly across consecutive `capsys` tests without duplicate handlers.
*   **Rationale:** Catches container provider mismatches, leaked global wiring, and stale CLI logger streams.

#### 34. `tests/integration/test_sync_e2e.py` (Create)

*   **Type / Scope:** End-to-end integration and CLI parity tests.
*   **Proposed Changes:** Migrate all E2E tests from legacy `test_harness_pm.py` (initial sync + clean `git status` + manual plugin preservation + unused repo skipping; upstream pull + deleted file cleanup + stale removal; unmanaged conflict; `PluginNotFoundError`; multi-repo non-git project via `cli.main`; CLI exit code `1` on error) and add integration tests for linked git worktree sync (single and sibling worktrees), cached `origin` URL drift (`git config --get remote.origin.url` unaffected by `insteadOf`), credential redaction in `GitError`, and `GIT_TERMINAL_PROMPT=0` / timeout cleanup of partial clones.
*   **Rationale:** Verifies specified functional and on-disk parity plus operational hardening.

### Verification Plan

*   **Environment & Editable Install:** Inside local `.venv`, run `pip install -e ".[dev]"` and verify `harness-pm --help` exits `0` from both the repo root and an unrelated working directory.
*   **Unit & Integration Tests:** Run `pytest` (must exit `0` with zero test failures across all migrated parity tests and new unit, DI wiring, rollback, pre-flight, and worktree tests).
*   **Static Type Analysis:** Run `mypy` (using `[tool.mypy]` in `pyproject.toml` with `pydantic.mypy` across `src` and `tests`; must exit `0` with zero errors).
*   **On-Disk Parity Verification:** Integration tests assert exact `.agents/plugins/<name>/.harness-pm-managed` JSON contents, `# harness-pm start` / `# harness-pm end` blocks in `.git/info/exclude` (regular repo and linked worktrees), untouched `.gitignore`, and clean `git status --porcelain`.

--------------------------------------------------------------------------------

*Drafted with EGM*
