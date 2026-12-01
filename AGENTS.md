# crodev — DOS 汇编开发工作台（cross developing）

Windows 端 DOS 汇编开发工作台：Python 3.10+ CLI 编排 NASM 汇编（Windows 原生运行）与链接/运行（DOSBox-X 内），支持多 toolchain（turbo-c / openwatcom）× 多内存模型（small/large/huge/flat）。当前为绿地仓库：尚未有任何代码，唯一文件是架构契约 软件架构.md。

## 架构契约

- 软件架构.md（v1.1）是唯一架构契约，实现与之冲突时以它为准；遇未覆盖情况选"配置化、零硬编码、显式迁移"方向的方案，并补充 ADR。
- 软件架构.md 是 **GBK 编码**，按 UTF-8 读取会得到乱码；用 `encoding='gbk'` 读取。
- 任何配置字段变更必须同步更新 JSON Schema 与 软件架构.md（三者一致是验收标准）。

## 核心决策（ADR，不得违反）

- 汇编器 Windows 原生运行；链接与运行固定走 DOSBox-X（`-c` 注入 mount/脚本，`exit` 收尾，超时强杀判失败），DOS 侧脚本由 Python 生成。
- 成败判定只看哨兵文件（build.ok / build.err / exitcode.txt），绝不依赖 DOSBox 退出码或 stdout。
- main.c 固定为只 `call asm_main` 的启动桩，由 SDK 预编译；用户项目不写 C。
- Toolchain × Model 双维正交 TOML 配置；model 在 init 时固化，构建只读；每个 toolchain×model 有独立模板目录。
- crodev.toml 是项目唯一配置源，所有路径相对项目根，未知字段保留但忽略。

## 硬性约束（§15）

- 零硬编码：工具源码不得出现 "small"、"large"、"turbo-c"、"c0l.obj"、"dist/app.exe" 等字面量，一律来自配置；验收含 grep 检查（T-12）。
- build / run / verify / clean 不得写 crodev.toml；只有 init、upgrade-model-config、migrate-model、migrate-toolchain、set 可写，写前备份到 .crodev/backups/，写后校验 schema 并打印 diff。
- 行为差异必须通过配置表达，不得在代码中分支。
- 迁移命令不自动转换汇编源码，只生成移植清单 + 骨架（旧文件保留为 *.old，记录写入 .crodev/migrations/）。
- 所有配置文件必须有 JSON Schema（schema/），加载时校验；hashes 均为 `sha256:<hex>`。
- 错误信息必须可操作：错误码 `CRODEV-<CATEGORY>-<NNN>`（CFG/ASSET/PATH/BUILD/DOSBOX/MIGRATE）+ 涉及文件/字段 + 建议操作；构建失败打印 build.log 内容或路径。

## 计划中的代码结构（§16）

- 入口 `crodev.py`，建议内部模块：config、phase、dosbox、sentinel、migrate、cli。
- `schema/`（crodev-2.0 / toolchain-1.0 / model-1.0 JSON Schema）、`sdk/toolchains/{turbo-c,openwatcom}/`（配置+资产，资产可占位+哈希说明）、`templates/project/` 骨架。
- CLI（全部可脚本化，支持 `--json`）：`crodev init <dir> --toolchain <id> --model <id>`、`build`、`run`、`clean`、`verify`、`upgrade-model-config`、`migrate-model --to <id>`、`migrate-toolchain --to <id>`、`list-toolchains`、`list-models --toolchain <id>`、`set <key> <value>`。

## 构建与测试

- 尚无构建系统与测试配置；实现完成后必须实现并通过 §14 全部测试 T-01~T-12，要点：turbo-c/large 下 build 产出 dist/app.exe（T-02）、model_marker 篡改即失败（T-03）、资产缺失（T-04）、路径含空格（T-05）、DOS 脚本失败读 build.err（T-06）、DOSBox 超时（T-07）、config_hash 不匹配（T-08）、migrate 产物齐全（T-09）、mock toolchain 扩展（T-10）、--json 可解析（T-11）、零硬编码 grep（T-12）。
- 新增 toolchain 只允许添加配置与资产目录，不得改 crodev.py。
- 验收目标：干净 Windows 环境 10 分钟内完成 init + build + run。

## 环境注意

- 仅支持 Windows 10/11 x64；路径策略默认 ASCII / 8.3 短路径 / 无空格。
- Python 3.10+；Turbo C / OpenWatcom / NASM / DOSBox-X 由用户自备，工具只读其路径，不分发本体。
