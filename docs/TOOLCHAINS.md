# Toolchain Acquisition Guide

dosforge does **not** bundle compiler/linker/DOSBox binaries (licensing, size, version pinning).  
You must obtain them separately and place them under `sdk/tools/<toolchain-id>/` (or configure custom paths in `crodev.toml`).

## Required per Toolchain

| Toolchain | Components | Minimum Version | Official Source |
|-----------|------------|-----------------|-----------------|
| **tc201** | Turbo C 2.01 (`tcc.exe`, `tlink.exe`, `lib`, `include`, `c0?.obj`, `cs.lib`) | 2.01 | Borland Museum / WinWorld |
| **qbx71** | QBX 7.1 (`bc.exe`, `link.exe`, `lib.exe`, `bcl71enr.lib`, `include`) | 7.1 | Microsoft BASIC PDS 7.1 / WinWorld |
| **openwatcom** | Open Watcom V2 (`wcc.exe`, `wlink.exe`, `wasm.exe`, `lib286`, `h`, `dos4gw.exe`) | 2.0 | https://openwatcom.org/ |
| **masm** | MASM 6.11+ (`ml.exe`, `link16.exe`, `lib`) | 6.11 | Microsoft MASM SDK / WinWorld |
| **cmder** | Turbo C 2.01 (same as tc201) + `cmder.exe` (self-built daemon, see `utils/cmder/`) | 2.01 | — |
| **nasm** | NASM 2.15+ (`nasm.exe`) | 2.15 | https://www.nasm.us/ |
| **dosbox-x** | DOSBox-X (`dosbox-x.exe`) | 2023.01+ | https://github.com/joncampbell123/dosbox-x/releases |

## Quick Start (Windows Package Managers)

```powershell
# DOSBox-X
winget install DOSBox-X.DOSBox-X
# or
scoop install dosbox-x

# NASM
winget install NASM.NASM
# or
scoop install nasm

# Open Watcom (no winget/scoop official yet — download from openwatcom.org)
```

## Recommended Layout (after `dosforge init`)

```
project-root/
├── sdk/
│   ├── toolchains/          # ← dosforge 内置定义（随源码分发）
│   │   ├── tc201/
│   │   ├── qbx71/
│   │   ├── openwatcom/
│   │   ├── masm/
│   │   └── cmder/
│   └── tools/               # ← 你放二进制的地方（.gitignore 忽略）
│       ├── tc201/
│       │   ├── tcc.exe
│       │   ├── tlink.exe
│       │   ├── lib/
│       │   └── include/
│       ├── qbx71/
│       │   ├── bc.exe
│       │   ├── link.exe
│       │   ├── lib.exe
│       │   ├── bcl71enr.lib
│       │   └── include/
│       ├── openwatcom/      # ← 完整 Open Watcom 安装目录
│       │   ├── binnt64/     # host tools (wcc, wlink, wasm)
│       │   ├── binw/        # DOS tools (wcc, wlink)
│       │   ├── lib286/
│       │   ├── h/
│       │   └── dos4gw.exe
│       ├── masm/
│       │   ├── ml.exe
│       │   ├── link16.exe
│       │   └── lib/
│       ├── nasm/
│       │   └── nasm.exe
│       └── dosbox-x/
│           └── dosbox-x.exe
```

## Configuration

After placing binaries, run `dosforge verify` — it checks existence of all `[tools.X].path` declared in your `crodev.toml`.  
If you use the recommended layout above, the default `crodev.toml` from `init` works out of the box (paths like `{dos_sdk_path}/tools/tc201/tcc.exe` resolve to `d:/tools/tc201/...` via DOSBox mount `d: = sdk/`).

## Version Pinning

Each toolchain's `toolchain.toml` declares `config_version`. When you upgrade a toolchain binary, bump this and run `dosforge upgrade-model-config` to refresh your project's `[model]` fields.

## Known Gotchas

- **Turbo C 2.01**: `tcc -ms` (small model) requires `c0s.obj` + `cs.lib` from `lib/`; standalone exe needs `/O` (BC) or `-O` (TC) + proper startup object
- **QBX 7.1**: Near-strings = default (no flag), far-strings = `/Fs`; no `/Ff`. `bcl71enr.lib` is the standalone runtime
- **Open Watcom**: `wlink` uses **directive files** (`.lnk`), NOT Microsoft rsp format. Host tools in `binnt64/`, DOS tools in `binw/`. `dos4gw.exe` must be alongside DOS exe or in PATH
- **DOSBox-X**: GUI program, no stdout. Build uses script protocol (`.bat` + `>> build.log`), run uses direct `-c` argv. Multiple `-c` = sequential commands
- **Drive letters**: Default mount `d: = sdk/`, `c: = project/`. Change via `[path].dos_sdk_drive` / `dos_work_drive`

## Verification Checklist

After placing tools, run:

```bash
# Verify all declared tools exist
dosforge verify

# Smoke test each toolchain (mock kit, no real binaries needed for CI)
dosforge init test-tc201 --toolchain tc201 --model small
cd test-tc201 && dosforge build && dosforge run
```

