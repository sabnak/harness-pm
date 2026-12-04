# harness-pm

A declarative, project-oriented AI plugin manager. It installs selected plugins from git repositories directly into your projects—no global installs and no changes to `git status`.

- Installs plugins per project from a single config in `~/.harness-pm/`.
- Automatically removes outdated plugins when you drop them from config, while leaving manual project plugins untouched.
- Keeps git repositories clean by managing entries in `.git/info/exclude` instead of `.gitignore`.

## Installation

Requires Python 3.11+ and `git` in `PATH`.

```bash
git clone https://github.com/sabnak/harness-pm.git
cd harness-pm

python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -e .
```

## Usage

Create two config files in `~/.harness-pm/`:

### 1. Define plugin repositories (`~/.harness-pm/repos.json`)

```json
[
  {
    "name": "team-plugins",
    "url": "git@example.com:org/ai-agent-plugins.git"
  }
]
```

### 2. Assign plugins to projects (`~/.harness-pm/projects.json`)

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

- `path` must be an absolute path (`~` is supported; on Windows, forward slashes like `"C:/work/my-project"` work cleanly in JSON).
- A single project can pull plugins from multiple repositories.

### 3. Run sync

```bash
harness-pm sync
```

Use a custom config/cache directory instead of `~/.harness-pm`:

```bash
harness-pm sync --home /path/to/custom-home
```

## Supported Harnesses & Plugin Sources

### Harnesses

- **`AGY` (Antigravity)** — discovers native plugins containing `plugin.json` or `.antigravity-plugin/plugin.json` and installs them into `<project>/.agents/plugins/<plugin_name>/`. If `"name"` is omitted from the manifest, the plugin's folder name is used.

### Plugin Sources

- **Git repositories** — SSH URLs, HTTPS URLs, or local git repository paths. Repositories not referenced by any project are skipped during sync.
