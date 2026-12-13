# dosforge

**English** | [中文](README.zh-CN.md)

**Compile, link, and run DOS programs on modern platforms.**
**在现代平台上编译、链接、运行 DOS 程序。**

[![PyPI version](https://img.shields.io/pypi/v/dosforge.svg)](https://pypi.org/project/dosforge/)
[![Python versions](https://img.shields.io/pypi/pyversions/dosforge.svg)](https://pypi.org/project/dosforge/)
[![License](https://img.shields.io/pypi/l/dosforge.svg)](https://github.com/eotect/dosforge/blob/main/LICENSE)
[![CI](https://github.com/eotect/dosforge/actions/workflows/ci.yml/badge.svg)](https://github.com/eotect/dosforge/actions)

> ⚠️ **Early Alpha** — not feature-complete. APIs, config format, and CLI
> may change without notice. Use at your own risk; see [LICENSE](LICENSE).

---

## What it is

Write 16/32-bit DOS code in your favourite editor on Windows, then build and
run it with one command. The assembler runs natively; compilers and linkers
run inside DOSBox-X — so you keep real DOS semantics without putting up with
a DOS editor.

Five toolchains: Turbo C 2.01, QBX 7.1, Open Watcom V2, MASM 6.11+, NASM 2.15+.

---

## Install

```bash
python -m venv .venv
.venv\Scripts\python -m pip install dosforge
```

**Toolchain binaries are not bundled** (licensing): Turbo C / QBX / Open
Watcom / MASM / NASM / DOSBox-X are yours to supply. Drop them under
`sdk/tools/<id>/` — see [docs/TOOLCHAINS.md](docs/TOOLCHAINS.md).

```powershell
winget install DOSBox-X.DOSBox-X
winget install NASM.NASM
# Turbo C / QBX / Open Watcom / MASM: download from the vendor or WinWorld
```

---

## Usage

```bash
# Create a project (Turbo C, small memory model)
dosforge init myproj --toolchain tc201 --model small
cd myproj

# Validate the configuration
dosforge verify

# Build (assembly native, compile/link through DOSBox-X)
dosforge build

# Run
dosforge run
```

Output:

```
Hello, World!
```

Switching toolchain or memory model:

```bash
dosforge migrate-model --to large           # different memory model
dosforge migrate-toolchain --to openwatcom  # different toolchain
```

`--sdk <path>` is a global flag that overrides the default SDK location.
`dosforge --version` (or `-V`) prints the version.

---

## Documentation

| Document | Contents |
|----------|----------|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Full workflow: config walkthrough, multi-source, troubleshooting (Chinese) |
| [docs/TOOLCHAINS.md](docs/TOOLCHAINS.md) | Toolchain acquisition, layout, version pinning, gotchas |
| [docs/CONCEPTS.md](docs/CONCEPTS.md) | Design rationale: load-time evaluation, sentinel protocol, command routing (Chinese) |
| [CHANGELOG.md](CHANGELOG.md) | Version history |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contributor guide |

---

## License

MIT License — see [LICENSE](LICENSE).
