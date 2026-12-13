# dosforge

[English](README.md) | **中文**

**在现代平台上编译、链接、运行 DOS 程序。**
**Cross-compile, link, and run 16/32-bit DOS executables from modern platforms.**

[![PyPI version](https://img.shields.io/pypi/v/dosforge.svg)](https://pypi.org/project/dosforge/)
[![Python versions](https://img.shields.io/pypi/pyversions/dosforge.svg)](https://pypi.org/project/dosforge/)
[![License](https://img.shields.io/pypi/l/dosforge.svg)](https://github.com/eotect/dosforge/blob/main/LICENSE)
[![CI](https://github.com/eotect/dosforge/actions/workflows/ci.yml/badge.svg)](https://github.com/eotect/dosforge/actions)

> ⚠️ **早期 Alpha / Early Alpha** —— 功能尚未完备，API、配置格式与 CLI 接口可能随时变更。
> 使用风险自负，详见 [LICENSE](LICENSE)。

---

## 它是什么

在 Windows 上用你惯用的编辑器写 16/32 位 DOS 代码，一条命令完成汇编、编译、链接、运行。
汇编器原生执行，编译器/链接器在 DOSBox-X 里跑——你看到的仍是真实 DOS 语义，但不必忍受 DOS 编辑器。

支持 5 套工具链：Turbo C 2.01、QBX 7.1、Open Watcom V2、MASM 6.11+、NASM 2.15+。

---

## 安装

```bash
python -m venv .venv
.venv\Scripts\python -m pip install dosforge
```

**工具链需自备**（版权原因不分发）：Turbo C / QBX / Open Watcom / MASM / NASM / DOSBox-X。
放到 `sdk/tools/<id>/` 即可，获取方式见 [docs/TOOLCHAINS.md](docs/TOOLCHAINS.md)。

```powershell
winget install DOSBox-X.DOSBox-X
winget install NASM.NASM
# Turbo C / QBX / Open Watcom / MASM 从官网或 WinWorld 下载
```

---

## 使用

```bash
# 初始化项目（Turbo C 小内存模型）
dosforge init myproj --toolchain tc201 --model small
cd myproj

# 校验配置
dosforge verify

# 构建（汇编原生执行，编译/链接经 DOSBox-X）
dosforge build

# 运行
dosforge run
```

输出：

```
Hello, World!
```

切换工具链或内存模型：

```bash
dosforge migrate-model --to large          # 换内存模型
dosforge migrate-toolchain --to openwatcom # 换工具链
```

`--sdk <path>` 是全局参数，可覆盖默认 SDK 位置。
`dosforge --version`（或 `-V`）打印版本号。

---

## 文档

| 文档 | 内容 |
|------|------|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | 完整工作流：配置解读、多源扩展、排错 |
| [docs/TOOLCHAINS.md](docs/TOOLCHAINS.md) | 工具链获取、目录布局、版本锁定、已知坑 |
| [docs/CONCEPTS.md](docs/CONCEPTS.md) | 设计取舍：装载期求值、哨兵协议、命令级判定 |
| [CHANGELOG.md](CHANGELOG.md) | 版本历史 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 贡献指南 |

---

## 许可证

MIT License — see [LICENSE](LICENSE).
