# crodev — DOS 汇编开发工作台（cross developing）

Windows 端 DOS 汇编开发工作台：统一 CLI 完成汇编（Windows 原生）与编译/链接/运行（DOSBox-X 内）。**配置装载期求值**——crodev.toml 里的一切占位符（`{name}`、`{#name}`、`{xxx}`）与宏（`$BUILD`、`$DOSPATH`）在配置装载时一次展开定稿，phase 命令随后只做纯文本替换。架构契约见 [软件架构.md](软件架构.md)。

## 安装

```bash
# Windows 10/11 x64，Python 3.10+
python -m venv .venv
.venv\Scripts\python -m pip install pytest   # 开发/测试依赖
# 工具本体（NASM / Turbo C / OpenWatcom / DOSBox-X）用户自备，
# 路径写进 crodev.toml 的 [tools]（见 sdk/README.md）
```

## 快速开始（10 分钟验收路径）

```bash
# 1. 初始化项目（SDK 默认在 crodev.py 同级的 sdk/；也可 --kit-root 显式指定）
.venv\Scripts\python crodev.py init myproj --toolchain tc201 --model small
cd myproj

# 2. 校验配置/资产/模板/路径（不构建）；空输出 = 健康
.venv\Scripts\python ..\crodev.py verify

# 3. 构建（assemble 原生执行，compile/link 经 DOSBox-X，成败只看哨兵文件）
.venv\Scripts\python ..\crodev.py build

# 4. 运行（build + [build.phases].run）
.venv\Scripts\python ..\crodev.py run

# 5. 清理（不写 crodev.toml）
.venv\Scripts\python ..\crodev.py clean
```

## 项目结构（init 产物）

```
myproj/
├── crodev.toml          # 唯一配置源（schema v2.0，JSON Schema 校验，init 后用户全权）
├── asm_main.asm         # 汇编入口（模板复制，头部含 MODEL 标记）
├── main.c               # C 启动桩源（工具链自带时复制；编译进 build/）
├── build/               # 中间产物 + build.log + 哨兵文件（build 时按需创建）
├── out/                 # 最终产物（build 时按需创建）
└── .crodev/
    ├── backups/         # 每次写 crodev.toml 前的自动备份
    └── migrations/      # 迁移记录 + 移植清单
```

## 配置模型（新架构）

crodev.toml 是**用户全权**的项目配置，核心表：

- `[tools]` — 工具实例表（`[tools.nasm]` type/path/args）**兼定义空间**（`tcc_dir` 等标量可被引用）。`type = "windows"` host 直跑、`"dos"` DOSBox 内跑、`"internal"` builder 内建（`write_file`/`cmder_ctrl`）。每个 `[tools.X].path` 隐式注册定义 `X = path`。
- `[build.defines]` / `[sources]` — 定义空间（`asm_objects = "$BUILD({asm_sources},+,{obj_dir},/\.asm$/,.obj)"`）。
- `[build.phases]` — phase 命令数组（`[["nasm", "-f", "obj", "{#asm_sources}", ...]]`），init 从 toolchain.toml 播种，用户可自由改写。

**装载期求值**（一次、自上而下、结果定稿）：

| 语法 | 含义 |
|------|------|
| `{name}` | 定义替换（列表值空格连接） |
| `{+name}` | '+' 连接（tlink 目标列表） |
| `{#name}` | repeat：整条命令按列表展开，`{item}`/`{item_stem}` 取当前项 |
| `{xxx}` | 随机名（长度 = x 个数；write_file 与引用自动同名） |
| `$BUILD(LISTORSTRING, SEP, PREFIX, FIND, REPLACE)` | 列表变换：join + 目录前缀 + 正则替换（尾参可省） |
| `$DOSPATH(text)` | 斜杠转 DOS 形态 |

phase 执行期的 `render_command` 只做纯文本替换——没有宏、没有 repeat、没有递归。

## 解析输出：crodev resolve / export

查看/固化装载期求值的全部结果：

```bash
# 输出解析后的完整 crodev.toml（所有 {…}/$BUILD/$DOSPATH 已定稿），
# 重定向保存即可替换原文件使用（自含、可直接跑）
.venv\Scripts\python ..\crodev.py resolve > crodev.resolved.toml

# 或直接导出为新文件（写后 schema 校验）
.venv\Scripts\python ..\crodev.py export new_crodev.toml
```

## run：工具启动器与 --dryrun

```bash
# 运行一个 [tools.X] 实例（path + args + CLI args；CLI args 里的
# 占位符按同一引擎求值一次）
.venv\Scripts\python ..\crodev.py run bc {entry}
# 运行单个 phase
.venv\Scripts\python ..\crodev.py run phase:link
# 干跑：打印最终执行形态（argv 逐元素 / 脚本内容），不执行
.venv\Scripts\python ..\crodev.py --dryrun run dosbox -c "dir"
```

build 与 run 的分工：**build 走脚本**（.bat：命令 + `>> build.log` + sentinel + `exit 0` 自动退出；DOS 只有单流重定向，无 `2>&1`）；**run 直连**（dos 工具的命令直接作为 dosbox `-c` 参数，无脚本、无 sentinel、无 timeout）。

## 迁移（诚实迁移）

```bash
# 切换模型：备份 -> ABI 差异清单 -> 新模板骨架（旧文件保留 *.old）-> 更新字段 -> 迁移记录
.venv\Scripts\python ..\crodev.py migrate-model --to large
# 切换工具链同理
.venv\Scripts\python ..\crodev.py migrate-toolchain --to openwatcom
```

迁移**不会**自动转换汇编源码（§15）：工具只生成移植清单与骨架，完成移植并通过冒烟构建才算完成。

## 扩展新 toolchain（零代码）

新增 toolchain 只需在 kit 中添加配置与资产目录（§17 验收）：

```
sdk/toolchains/<new-id>/toolchain.toml     # [tools] 表 + [phases].commands + [defines]
sdk/toolchains/<new-id>/models/<m>.toml    # abi/template/assets/phase_overrides
sdk/tools/<new-id>/lib/…                   # 资产 + sha256 哈希
```

验证：`list-toolchains` 可见 + init/build 走通（测试 T-10 即此场景）。

## 错误码（§12）

`CRODEV-<CATEGORY>-<NNN>`，类别：CFG（配置）、ASSET（资产）、PATH（路径）、BUILD（构建）、DOSBOX（执行器）、MIGRATE（迁移）。每条错误含涉及文件/字段与建议操作；构建失败会打印 build.log。

## 使用指南

以"NASM Hello World + Turbo C printf"为例的完整工作流（新配置形态、C 桩、三个混编坑、排错速查、cmder daemon）：见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)。

## 开发

```bash
.venv\Scripts\python -m pytest tests/ -q          # 全部测试（T-01~T-12，mock kit 驱动）
.venv\Scripts\python scripts/check_no_hardcode.py # T-12 零硬编码检查（exit 0 = 通过）
```

测试用 mock kit（假 dosbox/asm 批处理 + 占位资产哈希）全链路驱动，无需真实 DOSBox-X/Turbo C。

## 状态

- 已实现：装载期求值引擎（定义/宏/repeat/随机名一次定稿，resolve_config 单一装载链）、`resolve`/`export` 命令、新布局配置（[tools] 表 + [build.phases]）、sdk 五套 toolchain 定义（tc201/cmder/masm/openwatcom/qbx71）、哨兵协议、DOS 脚本生成（命令输出 `>> build.log` 捕获）、DOSBox-X 调用器（build=脚本协议；run=direct argv 直连、无 timeout）、`run <tool>`/`run phase:<name>`/`--dryrun`、cmder daemon 文件 IPC（execute/send）、build/run/clean/verify/init/set/upgrade/migrate/resolve/export + --json、T-01~T-12 测试矩阵。
- 待办：openwatcom/masm 真机验收（tc201/cmder/qbx71 已真机验证）。
