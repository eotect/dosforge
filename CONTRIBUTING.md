# Contributing to dosforge

Thank you for your interest in contributing!

## Development Setup

```bash
# Windows 10/11 x64, Python 3.10+
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
```

## Running Tests

```bash
# Full test suite (mock kit, no real DOSBox/Turbo C needed)
.venv\Scripts\python -m pytest tests/ -q

# T-12 zero-hardcode check
.venv\Scripts\python scripts/check_no_hardcode.py
```

## Code Style

- Python 3.10+, stdlib only (no external deps in runtime)
- Zero hardcoded literals (T-12 check enforces this)
- Type hints where practical
- English commit messages + `Co-Authored-By: glm-5.3-flash` trailer

## Architecture Rules (Non-negotiable)

1. **Load-time evaluation only** — all expansion happens in `resolve_config`; phase execution is pure text substitution
2. **Zero hardcoded project literals** — toolchain names, memory models, paths, filenames all come from config
3. **Configuration is the single source of truth** — `dosforge.toml` + JSON Schema validation
4. **Sentinel protocol** — success/failure judged by sentinel files only, never by exit codes
4. **Build = script protocol, Run = direct argv** — no mixing

## Adding a New Toolchain

See [ARCHITECTURE.md](软件架构.md) §17 and README "Extending new toolchain":

```
sdk/toolchains/<new-id>/toolchain.toml     # [tools] + [build.phases] + [defines]
sdk/toolchains/<new-id>/models/<m>.toml    # abi/template/assets/phase_overrides
sdk/tools/<new-id>/lib/...                 # assets + sha256 hashes
```

Run `dosforge list-toolchains` to verify discovery, then `init` + `build` with the new toolchain.

## Submitting Changes

1. Fork, branch from `main`
2. Write tests for new behavior (mock kit drives full pipeline)
3. `pytest tests/ -q` + `python scripts/check_no_hardcode.py` must pass
4. English commit message + `Co-Authored-By: glm-5.3-flash` trailer
5. Open PR against `main`

## Real-Hardware Validation

If you change toolchain definitions (compiler/linker flags, phases), you **must** validate on real DOSBox-X with the actual toolchain binaries. Mock tests only cover the orchestration logic.

## Reporting Issues

Use the issue templates. Include:
- `dosforge.toml` (sanitized)
- `build.log` (from `build/` directory)
- Toolchain versions (`tcc --version`, `link /?`, `dosbox-x --version`)
- Windows version (`ver`)

