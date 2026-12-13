# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-13

### Added
- Initial open-source release preparation
- MIT License
- PyPI packaging configuration (pyproject.toml)
- GitHub Actions CI (Windows 3.10/3.11/3.12)
- CONTRIBUTING.md
- CHANGELOG.md
- Issue templates
- Load-time evaluation architecture (ADR-012, ADR-013)
- `resolve_config` single loading chain with full expansion
- `dosforge resolve` / `export` commands for resolved config output
- Three-tier section ordering: forced-first / in-file order / forced-last
- `dosforge --version` / `-V`
- Version has a single source (`dosforge.__version__`): pyproject reads it
  via `dynamic`, `init` seeds it as `tool_version`, the CLI prints it
- `.gitattributes` pins DOS sources to CRLF and host sources to LF
- New layout configuration: `[tools]` table + `[build.phases]` + `[defines]`
- Five toolchain definitions: tc201, cmder, masm, openwatcom, qbx71
- Sentinel protocol (build.ok/build.err/exitcode.txt)
- DOS script generation with `>> build.log` capture
- DOSBox-X invoker: build = script protocol, run = direct argv
- `run <tool>` / `run phase:<name>` / `--dryrun` modes
- cmder daemon file IPC (execute/send/status/exit)
- Full command set: init/build/run/clean/verify/set/upgrade/migrate/resolve/export
- JSON output support for all commands
- T-01~T-12 test matrix (mock kit driven)
- Zero hardcoded literals enforcement (T-12)
- Migration commands with honest migration (ABI diff + skeleton only)

### Fixed
- `$DOSPATH` newline handling: pure slash conversion, no escaping
- `write_file` line-split contract: verbatim tokens, true newlines normalized to CRLF
- `kit_root` slash preservation (user's original slashes kept)
- `$ENV` / `$UNIXPATH` macros
- Generic join separators `{<sep>name}`
- `$BUILD` comma escaping `\,`
- Open Watcom wlink directive file format (not MS rsp)

### Known Limitations
- openwatcom/masm real-hardware validation pending
- Windows-only (DOSBox-X dependency)
- Toolchains (NASM, Turbo C, OpenWatcom, QBX) must be user-provided

