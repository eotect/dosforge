# SDK Directory

This directory contains toolchain definitions and is the default kit root
(`--kit-root` points here).

## Structure

```
sdk/
├── toolchains/          # Toolchain definitions (shipped with crodev)
│   ├── tc201/
│   ├── qbx71/
│   ├── openwatcom/
│   ├── masm/
│   └── cmder/
└── tools/               # User-provided binaries (gitignored)
    ├── tc201/
    ├── qbx71/
    ├── openwatcom/
    ├── masm/
    ├── nasm/
    └── dosbox-x/
```

## Toolchain Definitions

Each `toolchains/<id>/` contains:
- `toolchain.toml` — `[tools]`, `[build.phases]`, `[defines]`, `[skeleton]`
- `models/` — memory model definitions (`.toml` + `template/asm_main.asm`)

See [docs/TOOLCHAINS.md](../docs/TOOLCHAINS.md) for acquiring and placing
the actual compiler/linker/DOSBox binaries under `tools/`.

