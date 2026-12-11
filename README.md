# dosforge — Forge DOS programs on modern platforms

[![PyPI version](https://img.shields.io/pypi/v/dosforge.svg)](https://pypi.org/project/dosforge/)
[![Python versions](https://img.shields.io/pypi/pyversions/dosforge.svg)](https://pypi.org/project/dosforge/)
[![License](https://img.shields.io/pypi/l/dosforge.svg)](https://github.com/eotect/dosforge/blob/main/LICENSE)
[![CI](https://github.com/eotect/dosforge/actions/workflows/ci.yml/badge.svg)](https://github.com/eotect/dosforge/actions)

> ⚠️ **Project Status: Active Development / Early Alpha**
>
> This project is under **active development** and is **not yet feature-complete**.
> APIs, configuration formats, and CLI interfaces may change without notice.
> **Use at your own risk.** No warranty is provided — see [LICENSE](LICENSE).
>
> **免责声明 / Disclaimer**
>
> 本项目处于**积极开发 / 早期 Alpha 阶段**，功能尚未完备。
> API、配置格式、CLI 接口可能随时变更，不保证向后兼容。
> **使用风险自负**，不提供任何形式的担保 —— 详见 [LICENSE](LICENSE)。

**在现代平台上编译、链接、运行 DOS 程序。**  
**Cross-compile, link, and run 16/32-bit DOS executables from Windows/Linux/macOS.**

---

## 核心特性 / Features

| 特性 | 说明 |
|------|------|
| **现代平台原生开发** | 在 Windows/Linux/macOS 上用任意编辑器/IDE 写代码，一键构建 DOS 可执行文件 |
| **5 套工具链** | Turbo C 2.01 · QBX 7.1 · Open Watcom V2 · MASM 6.11+ · NASM 2.15+ |
| **配置即代码** | 单一 `dosforge.toml` + JSON Schema，零硬编码，装载期一次性求值 |
| **哨兵协议** | 成败只看文件，不信退出码；构建产物与日志自动归档 |
| **诚实迁移** | 切换工具链/内存模型给出差异清单 + 骨架，不自动改你的汇编源码 |
| **无需虚拟机** | DOSBox-X 只做运行容器，构建全程在宿主侧完成 |

---

## Quick Start / 快速开始

```bash
# 1. 安装
python -m venv .venv
.venv\Scripts\python -m pip install dosforge

# 2. 初始化项目（Turbo C 小内存模型）
dosforge init myproj --toolchain tc201 --model small
cd myproj

# 3. 校验配置
dosforge verify

# 4. 构建（汇编原生执行，编译/链接经 DOSBox-X）
dosforge build

# 5. 运行
dosforge run
```

输出示例：
```
Hello, World!
```

---

## 工具链对照表 / Supported Toolchains

| ID | 编译器/汇编器 | 链接器 | 运行环境 | 适用场景 |
|----|--------------|--------|----------|----------|
| `tc201` | Turbo C 2.01 (`tcc`) | Turbo Link (`tlink`) | DOSBox-X | 经典 16-bit C/汇编混编 |
| `qbx71` | QBX 7.1 (`bc`) | MS Link 5.10 | DOSBox-X | QuickBASIC 7.1 独立 EXE |
| `openwatcom` | Open Watcom (`wcc`/`wasm`) | `wlink` (指令文件) | DOSBox-X / NTVDM | 16/32-bit 保护模式 |
| `masm` | MASM 6.11+ (`ml`) | `link16` | DOSBox-X | 纯汇编 / MASM 语法 |
| `nasmtc` | NASM (`nasm`) + `tc201` | `tlink` | DOSBox-X | NASM 汇编 + TC 运行库 |

> 工具链二进制（Turbo C、QBX、Open Watcom、MASM、NASM、DOSBox-X）需用户自备，放入 `sdk/tools/<id>/` 或在 `dosforge.toml` 指定路径。详见 [Toolchain Guide](docs/TOOLCHAINS.md)。

---

## 核心概念 / Core Concepts

- **装载期求值**：`dosforge.toml` 里的 `{name}`、`{#name}`、`$BUILD`、`$DOSPATH` 等在配置装载时一次性展开，执行期纯文本替换，零解析开销。
- **哨兵协议**：构建成功写 `build.ok`，失败写 `build.err`，退出码写 `exitcode.txt`——不信任任何进程退出码。
- **脚本协议 vs 直连**：构建走 `.bat` 脚本（命令 + `>> build.log` + 哨兵 + `exit 0`），运行直连 DOSBox `-c` 参数，无超时、无脚本、无哨兵。
- **`$DOSPATH` / `$UNIXPATH`**：路径分隔符转换宏，配合 `write_file` 自动归一化换行，生成 DOS 兼容的响应文件。

---

## 文档 / Documentation

| 文档 | 说明 |
|------|------|
| [TOOLCHAINS.md](docs/TOOLCHAINS.md) | 工具链获取、目录布局、版本锁定、已知坑 |
| [USER_GUIDE.md](docs/USER_GUIDE.md) | 完整工作流：新建→配置→构建→运行→迁移→排错 |
| [CHANGELOG.md](CHANGELOG.md) | 版本历史 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 贡献指南：架构规则、提交规范、真机验证要求 |

---

## 安装工具链 / Install Toolchains

dosforge **不打包** 编译器/链接器/DOSBox（版权、体积、版本锁定）。你需要自行获取并放入 `sdk/tools/<id>/`：

```bash
# 推荐布局（init 后自动生成）
project/
├── sdk/
│   ├── toolchains/          # ← 随 dosforge 分发（工具链定义）
│   └── tools/               # ← 你放二进制的地方（.gitignore 忽略）
│       ├── tc201/           # tcc.exe, tlink.exe, lib/, include/
│       ├── qbx71/           # bc.exe, link.exe, lib.exe, bcl71enr.lib
│       ├── openwatcom/      # 完整 Open Watcom 安装目录
│       ├── masm/            # ml.exe, link16.exe, lib/
│       ├── nasm/            # nasm.exe
│       └── dosbox-x/        # dosbox-x.exe
```

快速获取（Windows 包管理器）：
```powershell
winget install DOSBox-X.DOSBox-X
winget install NASM.NASM
# Turbo C / QBX / Open Watcom / MASM 请从官网或 WinWorld 下载
```

详见 [docs/TOOLCHAINS.md](docs/TOOLCHAINS.md)。

---

## 迁移与扩展 / Migration & Extension

```bash
# 切换内存模型
dosforge migrate-model --to large

# 切换工具链
dosforge migrate-toolchain --to openwatcom

# 新增工具链：只需在 sdk/toolchains/<new-id>/ 添加 toolchain.toml + models/
dosforge list-toolchains
```

---

## 许可证 / License

MIT License — see [LICENSE](LICENSE).

---

## 致谢 / Acknowledgments

- DOSBox-X team for the excellent DOS emulator
- Open Watcom community for keeping the compiler alive
- Borland / Microsoft for the classic toolchains that shaped an era

---

> **dosforge** — Because 16-bit code deserves a modern forge.

> **dosforge** — 让 16 位代码在现代铸造厂重获新生.