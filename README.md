# harness-pm

Declarative AI plugin manager: installs selected plugins from git repositories directly into target projects without global installation and without polluting `git status`.

Currently supports the **`AGY`** harness (native AGY plugins with a `plugin.json` or `.antigravity-plugin/plugin.json` manifest).

## Requirements

- Python 3.11+ (local `venv`)
- `git` available in `PATH`

## Installation

Create and activate a virtual environment, then install the package in editable mode:

```bash
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -e .
```

For development and running checks (`pytest`, `mypy`):

```bash
pip install -e ".[dev]"
```

## Configuration

By default, configuration files and cached git repositories live in `~/.harness-pm/`:

```text
~/.harness-pm/
├── repos.json          # Plugin source git repositories
├── projects.json       # Which plugins to install into which projects
└── cache/
    └── <repo_name>/    # Local git clones (created automatically)
```

### `~/.harness-pm/repos.json`

List of git repositories containing plugins:

```json
[
  {
    "name": "team-plugins",
    "url": "git@example.com:org/ai-agent-plugins.git"
  }
]
```

- `name` — unique source name (filesystem-safe identifier; used as a key in `projects.json` and as the directory name under `cache/`).
- `url` — SSH/HTTPS URL or local path to a git repository. Unused repositories (not referenced by any project) are skipped during `sync`.

### `~/.harness-pm/projects.json`

List of target projects and their declared plugins:

```json
[
  {
    "path": "/path/to/your/project",
    "plugins": {
      "AGY": {
        "team-plugins": ["rm", "prod"]
      }
    }
  }
]
```

- `path` — absolute path to the project root (`~` expansion is supported; on Windows, forward slashes like `"C:/work/my-project"` avoid JSON escaping).
- `plugins` — mapping of `<harness> -> { <repo_name>: [<plugin_name>, ...] }`. A single project can pull plugins from multiple repositories; plugin names within the same harness in a project must be unique.
- For `AGY`, a plugin's identifier is taken from the `"name"` field in `plugin.json` / `.antigravity-plugin/plugin.json`, falling back to the plugin directory name when `"name"` is omitted or `null`. Foreign manifests (such as `.claude-plugin`) are ignored.

## Usage

Synchronize all configured projects (the `harness-pm` command is available from any working directory once installed; `sync` is the default command):

```bash
harness-pm sync
```

Use an alternative configuration and cache directory instead of `~/.harness-pm`:

```bash
harness-pm sync --home /path/to/custom-home
```

Show CLI help:

```bash
harness-pm --help
```

## How `sync` Works

1. **Unified pre-flight (fail-fast):** Validates `repos.json` and `projects.json`, checks that declared harnesses are supported, verifies project directories exist, validates `.git/info/exclude` marker blocks, and checks for conflicts with unmanaged local plugins (including symlinks) **before** running any git commands or mutating target projects.
2. **Git cache synchronization:** Clones missing referenced repositories into a temporary sibling directory before renaming to `~/.harness-pm/cache/<repo_name>`, or updates existing clones (`git fetch --prune` + `git pull --ff-only`). Verifies `remote.origin.url` matches `repos.json` (prompting you to remove the cached repo on URL drift), enforces `GIT_TERMINAL_PROMPT=0` and a command timeout (120s default), and redacts URL credentials from logs and error messages.
3. **Plugin discovery and deployment:** Copies each plugin into `<project_path>/.agents/plugins/<plugin_name>/` using a rollback-safe swap and writes a `.harness-pm-managed` ownership marker.
4. **Stale plugin cleanup:** Removes `.harness-pm-managed` plugins that were removed from `projects.json` (including removing an entire harness section) **without touching** manual/project-owned plugins that lack the marker.
5. **`.git/info/exclude` updates:** For git repositories and linked git worktrees, atomically updates the `# harness-pm start` / `# harness-pm end` block (coalescing exclude paths across projects sharing the same `commondir`) without modifying `.gitignore` or leaving changes in `git status`.

## Architecture

The codebase is structured as an installable Python package backed by a `dependency-injector` container and strict static typing (`pydantic`, `mypy`):

```text
src/harness_pm/
├── core/
│   ├── Config.py                       # Immutable runtime settings (home_dir, git_timeout_seconds)
│   └── container/
│       ├── DIContainer.py              # DeclarativeContainer (imports interfaces only)
│       ├── IInstaller.py               # Abstract container installer interface
│       └── DefaultInstaller.py         # Wires concrete services and harness strategy map
├── domain/
│   ├── exceptions.py                   # HarnessPmError exception hierarchy
│   ├── entities/                       # Frozen Pydantic entities (RepoConfig, ProjectConfig, PluginSource)
│   ├── interfaces/                     # Abstract contracts (IConfigRepository, IGitService, IHarnessService, IPluginService)
│   ├── repositories/
│   │   └── ConfigRepository.py         # Loads and validates repos.json / projects.json
│   └── services/
│       ├── GitService.py               # Git cache sync and .git/info/exclude patching
│       ├── PluginService.py            # sync() orchestrator and pre-flight validation
│       └── harnesses/
│           └── AgyHarnessService.py    # Concrete IHarnessService implementation for AGY
├── instruments/
│   └── cli.py                          # CLI entrypoint (harness-pm)
└── utils/                              # Stateless helpers (filesystem, git_exclude, validation)
```

To add support for another harness later, implement `IHarnessService` under `src/harness_pm/domain/services/harnesses/` and register it in `DefaultInstaller` — no edits to `ConfigRepository`, `GitService`, `PluginService`, or `AgyHarnessService` are required.

## Development & Verification

After installing dev dependencies (`pip install -e ".[dev]"`):

```bash
# Unit and integration tests (tests/unit/, tests/integration/)
pytest

# Static type checking (src/ and tests/, using the pydantic.mypy plugin)
mypy
```
