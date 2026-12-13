# 核心概念 / Core Concepts

本文件解释 dosforge 的设计取舍与工作机制。上手步骤见 [README](../README.md)，完整工作流见 [USER_GUIDE.md](USER_GUIDE.md)。

## 核心特性 / Features

| 特性 | 说明 |
|------|------|
| **现代平台原生开发** | 在 Windows/Linux/macOS 上用任意编辑器/IDE 写代码，一键构建 DOS 可执行文件 |
| **5 套工具链** | Turbo C 2.01 · QBX 7.1 · Open Watcom V2 · MASM 6.11+ · NASM 2.15+ |
| **配置即代码** | 单一 `crodev.toml` + JSON Schema，零硬编码，装载期一次性求值 |
| **哨兵协议** | 成败只看文件，不信退出码；构建产物与日志自动归档 |
| **诚实迁移** | 切换工具链/内存模型给出差异清单 + 骨架，不自动改你的汇编源码 |
| **无需虚拟机** | DOSBox-X 只做运行容器，构建全程在宿主侧完成 |

## 执行模型

### 汇编器在宿主侧，编译/链接在 DOS 里

ADR-001：汇编器（NASM）Windows 原生运行，产出 OMF 目标文件。
tcc / tlink / bc / wlink 是 16 位 DOS 程序，必须在 DOSBox-X 内执行。
这不是妥协，而是唯一能同时保证「现代编辑器体验」与「真实 DOS 语义」的组合。

### 装载期求值（ADR-012）

`crodev.toml` 里的 `{name}`、`{#name}`、`$BUILD`、`$DOSPATH` 在**配置装载时一次性展开**，
结果定稿。执行期只做纯文本替换，零解析开销。

`dosforge resolve` 输出全定稿配置，可直接替换原文件使用——这也是装载期求值的验收工具。

### 段收集顺序（三层规则）

定义命名空间按三层收集，不依赖配置文件的物理段顺序：

1. **强制在前**（按此顺序）：`[project]` `[toolchain]` `[model]` `[path]` `[tools]` `[sources]`
2. **强制在后**（按此顺序）：`[defines]` `[build]`
3. **其余段**按在文件中出现的顺序，写在中间

单遍展开只能引用更早收集的名字。模板引用 `{obj_dir}`/`{output}` 等 `[build]` 标量时，
定义必须放 `[build.defines]`。

### 内部定义（程序注入，不可在配置中写死）

| 定义 | 含义 |
|------|------|
| `{sdk_dir}` | SDK 根目录 |
| `{sdk_tools_dir}` | `sdk_dir/tools`（共享工具，挂 D:）|
| `{pkg_tools_dir}` | 包内 `tools`（cmder daemon，挂 E:）|
| `{project_dir}` | 项目根目录 |

### 哨兵协议

构建成功写 `build.ok`，失败写 `build.err`，退出码写 `exitcode.txt`——
**不信任任何进程退出码**。DOSBox 是 GUI 程序，崩溃与否无法从进程状态判断，
只有文件能作为可靠证据。

### 脚本协议 vs 直连

- **构建走脚本**：生成 `.bat`（命令 + `>> build.log` + 哨兵 + `exit 0`），
  因为 DOS 只有单流重定向，需要捕获输出就必须走脚本。
- **运行直连**：命令直接作为 DOSBox 的 `-c` 参数，无脚本、无哨兵、无超时。

### 命令级判定

phase 只是命令的容器：每条命令独立判定 kind、独立执行、独立返回结果。
相邻的同 kind DOS 命令合并进一个 dosbox 脚本（省启动开销）。

`[tools.X].type` 决定执行方式：`windows` 宿主直跑、`dos` 在 DOSBox 内跑、
`internal` 由 builder 内建（`write_file`、`cmder_ctrl`）。

**dosbox 形式只由首 token 认定**，绝不用「命令里有没有 `-c`」判断——
`-c` 也是 tcc/wcc 的「只编译」标志、ntvdm32 自己的参数。误判会把裸工具命令
按 `-c` 切碎，丢掉执行体本身。

### `$DOSPATH` / `$UNIXPATH`

路径分隔符转换宏，配合 `write_file` 自动归一化换行，生成 DOS 兼容的响应文件。

### `$SPLIT(text[, SEP])`

把一段文本转成 LIST，**拼接进**所在列表。默认按空白切分，第二个参数可指定分隔符：

```toml
[build.defines]
extra = "liba.asm libb.asm"
all_srcs = ["main.asm", "$SPLIT({extra})", "tail.asm"]
# → ["main.asm", "liba.asm", "libb.asm", "tail.asm"]
```

写 `$SPLIT("c d e")` 时外层引号会被剥掉（引号是书写方式，不是内容）。

调用必须**独占整个值**：嵌在更长的字符串里（`nasm $SPLIT(a b) -o x`）没有地方可拼接，会保留字面量，由可运行性检查报出来——这比静默产生一条坏命令好。

## 迁移与扩展 / Migration & Extension

```bash
# 切换内存模型
dosforge migrate-model --to large

# 切换工具链
dosforge migrate-toolchain --to openwatcom

# 新增工具链：只需在 sdk/toolchains/<new-id>/ 添加 toolchain.toml + models/
dosforge list-toolchains
```

迁移命令**不自动转换汇编源码**，只生成移植清单 + 骨架（旧文件保留为 `*.old`，
记录写入 `.crodev/migrations/`）。

## DOS 源文件必须 CRLF

DOS 工具链（tcc / wcc / ml / nasm / bc）不认裸 LF，而这些模板会被 `init`
原样拷进项目。`.gitattributes` 已把 `.asm`/`.c`/`.h`/`.bas`/`.bat` 钉成
`eol=crlf`（宿主侧 `.py`/`.toml`/`.md`/`.json`/`.sh` 保持 LF）。

## 致谢 / Acknowledgments

- DOSBox-X team for the excellent DOS emulator
- Open Watcom community for keeping the compiler alive
- Borland / Microsoft for the classic toolchains that shaped an era
