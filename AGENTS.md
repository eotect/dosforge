# crodev — DOS 汇编开发工作台（cross developing）

Windows 端 DOS 汇编开发工作台：Python 3.10+ CLI 编排 NASM 汇编（Windows 原生运行）与编译/链接/运行（DOSBox-X 内），支持多 toolchain（tc201 / cmder / openwatcom / masm / qbx71）× 多内存模型。**架构已实现并通过全量测试**（pytest 47+ / T-01~T-12 / nasmtc 5678B、nasmtc2 2344B、qbhello 4956B（近串）/ cmder.exe 15752B 真机构建）。

## 架构契约

- 软件架构.md（v2.0）是唯一架构契约，实现与之冲突时以它为准；遇未覆盖情况选"配置化、零硬编码、显式迁移"方向的方案，并补充 ADR。
- 任何配置字段变更必须同步更新 JSON Schema 与 软件架构.md（三者一致是验收标准）。
- 当前生效的 ADR 增补：ADR-012（装载期求值）——所有展开（{name}/{+name}/{#name}/{xxx}/$BUILD/$DOSPATH/$SPLIT）在配置装载时一次定稿；ADR-013（preprocess 唯一求值点）——resolve/build/run 共享 resolve_config 单一装载链，执行路径零解析（CLI args 在 run_target 一次求值）；list argv 全链（shell=False，CRT 处理引号，无手工折叠）；run 无 timeout（用户指令）。

## 核心决策（ADR，不得违反）

- 汇编器 Windows 原生运行；编译/链接固定走 DOSBox-X。**build 走脚本**（Python 生成 .bat：命令 + `>> build.log` 输出捕获 + sentinel + `exit 0` 自动退出；DOS 只有单流重定向，无 `2>&1`）；**run 直连**（dos 工具 direct argv：命令直接作为 dosbox `-c` 参数，无脚本、无 sentinel、**无 timeout**）。
- 成败判定只看哨兵文件（build.ok / build.err / exitcode.txt），绝不依赖 DOSBox 退出码或 stdout。
- **命令级判定**：phase 里启动 dosbox / dos 工具的命令走脚本；write_file / cmder_ctrl（internal）builder 内建执行不进脚本；windows 工具 host 直跑。dosbox 是容器——无论声明什么 type，build 里启动它 = DOS 语义。
- main.c 固定为只 `call asm_main` 的启动桩；新架构下由 compile phase 在 build 时现编（不再预编译进 sdk）。
- **装载期求值**：crodev.toml 的定义自上而下依次展开、一次定稿；`dosforge resolve` 输出全定稿配置（可替换原文件）。
- **段顺序（三层规则，user directive 2026-12-13）**：定义命名空间按以下三层顺序收集，不依赖配置文件的物理段顺序——
  1. **强制在前**（按此顺序）：`[project]` `[toolchain]` `[model]` `[path]` `[tools]` `[sources]`——基础标量与工具/源清单，被后续段的模板引用。
  2. **强制在后**（按此顺序）：`[defines]` `[build]`——定义段与构建段消费前面所有段的值；`[build]` 最后（其 `[build.phases]` 引用 `[defines]` 的模板）。
  3. **其余段**（`[library]`/`[assets]`/`[abi]`/`[template]`/`[model_discovery]`/`[phase_overrides]` 等）按在文件中出现的顺序，写在中间。

  单遍展开只能引用更早收集的名字；模板引用 `{obj_dir}`/`{output}` 等 `[build]` 标量时，定义必须放 `[build.defines]`（在 `[build]` 标量之后收集）。
- **[tools] = 工具实例表兼定义空间**：type = windows/dos/internal 决定执行方式与路径转换；[tools.X].path 隐式注册定义 X。
- crodev.toml 是项目唯一配置源，init 播种新布局后**用户全权**；upgrade-model-config 只刷新 [tools]/[model] 的 sdk 来源字段。

## 硬性约束（§15）

- 零硬编码：工具源码不得出现 "small"、"large"、"tc201"、"c0l.obj"、"out/app.exe" 等字面量，一律来自配置；验收含 grep 检查（T-12，注释也算）。
- build / run / verify / clean / resolve 不得写 crodev.toml；只有 init、upgrade-model-config、migrate-model、migrate-toolchain、set 可写，写前备份到 .crodev/backups/，写后校验 schema。
- 行为差异必须通过配置表达，不得在代码中分支。
- 迁移命令不自动转换汇编源码，只生成移植清单 + 骨架（旧文件保留为 *.old，记录写入 .crodev/migrations/）。
- 所有配置文件必须有 JSON Schema（`dosforge/schema/`），加载时校验；hashes 均为 `sha256:<hex>`（可选——无 hashes 表只查存在性）。
- 错误信息必须可操作：错误码 `CRODEV-<CATEGORY>-<NNN>`（CFG/ASSET/PATH/BUILD/DOSBOX/MIGRATE）+ 涉及文件/字段 + 建议操作；构建失败打印 build.log 内容或路径。

## 代码结构（已实现）

- 入口 `crodev.py`（argparse：init/build/run/clean/verify/upgrade-model-config/migrate-model/migrate-toolchain/list-toolchains/list-models/set/resolve/export，全部支持 --json；全局 --dryrun）。`run <tool> [args...]`（工具实例启动器，dos 工具 direct argv）、`run phase:<name>`（单 phase）、`run`（原 build+run）、`export <file>`（preprocess 全展开导出为新 toml）、`--dryrun run ...`（打印最终 argv/脚本，与真实执行单一来源）。
- `crodev/`：config（加载/schema/合并/播种）、phase（装载期求值引擎 evaluate/expand_defines + 纯文本 render_command）、builder（run_build/resolve_config/_run_phase/cmder IPC）、dosbox、sentinel、migrate、init、writer、assets、template、pathpolicy、errors、schema、cli。
- `dosforge/schema/`（crodev-2.0 / toolchain-1.0 / model-1.0，支持 [tools.X] 表与 [defines]）。
- `sdk/toolchains/{tc201,cmder,openwatcom,masm,qbx71}/`（新布局定义；qbx71 = QuickBASIC Extended 7.1，near = BC 默认无旗标、far = /Fs far-strings support，**无 /Ff**）；`sdk/tools/`（用户自备工具 + cmder daemon + dosbox-x.conf；[tools.X] `file = false` 声明非二进制 path，跳过存在性 precheck）。
- `examples/nasmtc`（单源基线 5678B）、`examples/nasmtc2`（多源 $BUILD 演示 2344B）、`examples/qbhello`（qbx71 近串 4956B）、`utils/cmder`（daemon 自举 15752B）。

## 构建与测试

```bash
.venv\Scripts\python -m pytest tests/ -q          # T-01~T-12 全绿（mock sdk 驱动）
.venv\Scripts\python scripts/check_no_hardcode.py # T-12（exit 0 = 通过；注释里的字面量也算）
```

- 新增 toolchain 只允许添加配置与资产目录，不得改 crodev.py（T-10）。
- 真机验收：nasmtc/nasmtc2/cmder/qbhello（qbx71 编译+链接+run）已通过；openwatcom/masm 待真机。
- 验收目标：干净 Windows 环境 10 分钟内完成 init + build + run（已达成）。

## 环境注意

- 仅支持 Windows 10/11 x64；DOS 侧路径策略默认 ASCII / 无空格（[path.dos]）。
- **DOS 源文件必须是 CRLF**（`.asm`/`.c`/`.h`/`.bas`/`.bat`）：DOS 工具链（tcc/wcc/ml/nasm/bc）不认裸 LF，且这些模板会被 `init` 原样拷进项目。`.gitattributes` 已把这几类钉成 `eol=crlf`（host 侧 `.py`/`.toml`/`.md`/`.json`/`.sh` 保持 LF）。批量改文件时不要用会写 LF 的工具覆盖它们。
- Python 3.10+（标准库 only + pytest）；Turbo C / OpenWatcom / NASM / DOSBox-X 由用户自备，工具只读其路径，不分发本体。
- 宿主 shell 的 `-c` 内层命令必须加引号 + 反斜杠（cmd 的 copy 拒绝正斜杠路径、bat 的 %~2 会拆散无引号参数）。
