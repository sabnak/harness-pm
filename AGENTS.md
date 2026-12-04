# harness-pm

Universal declarative, project-oriented AI plugin manager.

## Development Guidelines

Before Python work, read `~/.ai_context/python.md` and follow its development guidelines.

## Architecture & Constraints

- Python 3.11+ in a local `venv` (no Docker), cross-platform (Windows/Linux/macOS).
- Editable development install: `pip install -e ".[dev]"`.
- Package layout under `src/harness_pm/`:
  - `core/` (`Config.py`, `container/DIContainer.py`, `container/IInstaller.py`, `container/DefaultInstaller.py`)
  - `domain/` (`exceptions.py`, `entities/`, `interfaces/`, `repositories/`, `services/`, `services/harnesses/`)
  - `instruments/cli.py` (`harness-pm` console script)
  - `utils/` (stateless helpers with zero imports from `domain/` or `core/`)
- DI container: `DIContainer` uses `WiringConfiguration(packages=["harness_pm.domain"])` and imports interfaces only (`Config`, `Logger`, `domain.interfaces.*`); inject dependencies via `Provide[DIContainer.xxx]` without `@inject` decorators; keep all `__init__.py` files empty (no barrel re-exports); always tear down with `container.unwire()` in `finally:` blocks and test teardown fixtures.
- Domain entities are frozen `pydantic.BaseModel` classes with zero business methods; single-class modules use `PascalCase.py` filenames.
- The 100-line class limit serves as a responsibility review checkpoint (not a trigger for mechanical splitting).
- Do not call `print()` inside `src/harness_pm/domain/` — use the injected `logging.Logger`.
- Strict YAGNI: do not add unsupported harnesses, a web UI, global plugins, lockfiles, or other unrequested features.
- Verification: `pytest` (unit and integration tests in `tests/unit/` and `tests/integration/`) and `mypy` (with the `pydantic.mypy` plugin across `src` and `tests`).
