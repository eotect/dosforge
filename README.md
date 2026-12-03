# crodev — DOS 汇编开发工作台（cross developing）

Windows 端 DOS 汇编开发工作台：统一 CLI 完成汇编（Windows 原生）与链接/运行（DOSBox-X 内），通过纯文本 TOML 配置支持多 toolchain（如 Turbo C、OpenWatcom）与多内存模型。架构契约见 [软件架构.md](软件架构.md)。

## 安装

```bash
# Windows 10/11 x64，Python 3.10+
python -m venv .venv
.venv\Scripts\python -m pip install pytest   # 开发/测试依赖
# 工具本体（NASM / Turbo C / OpenWatcom / DOSBox-X）用户自备，路径写进 kit 配置
```

## 快速开始（10 分钟验收路径）

```bash
# 1. 用 kit 初始化项目（kit_root 在 crodev.toml 顶层记录）
.venv\Scripts\python -c "from crodev.init import run_init; run_init('myproj', kit_root='path/to/crodev-kit', toolchain='turbo-c', model='large')"

# 2. 校验配置/资产/模板/路径（不构建）
.venv\Scripts\python -c "from crodev.cli import run_verify; print(run_verify('myproj'))"   # [] = 健康

# 3. 构建（assemble 原生执行，link 经 DOSBox-X，成败看哨兵文件）
.venv\Scripts\python -c "from crodev.builder import run_build; run_build('myproj')"

# 4. 运行（build + 冻结的 run phase）
.venv\Scripts\python -c "from crodev.cli import run_command; run_command('myproj')"

# 5. 清理（不写 crodev.toml）
.venv\Scripts\python -c "from crodev.cli import run_clean; run_clean('myproj')"
```

## 项目结构（init 产物，§5.2）

```
myproj/
├── crodev.toml          # 唯一配置源（schema v2.0，JSON Schema 校验）
├── asm_main.asm         # 汇编入口（模板复制，头部含 MODEL 标记）
├── build/               # 中间产物 + build.log + 哨兵文件
├── out/                 # 最终产物（dist/app.exe 等）
└── .crodev/
    ├── backups/         # 每次写 crodev.toml 前的自动备份
    └── migrations/      # 迁移记录 + 移植清单
```

## 配置合并（§7）

三层：`crodev.toml`（项目，唯一配置源）← `sdk/toolchains/<id>/toolchain.toml`（默认 phases/tools）← `sdk/toolchains/<id>/models/<id>.toml`（`[phase_overrides]` 覆盖）。合并结果与 crodev.toml 固化的 `[model.phases]` 比对，漂移时报 `CRODEV-CFG-007` 并提示 `upgrade-model-config`。

## 迁移（§10.2，诚实迁移）

```bash
# 切换模型：备份 -> ABI 差异清单 -> 新模板骨架（旧文件保留 *.old）-> 更新固化字段 -> 迁移记录
.venv\Scripts\python -c "from crodev.migrate import migrate_model; migrate_model('myproj', kit_root='...', to_model='huge')"
# 切换工具链同理
.venv\Scripts\python -c "from crodev.migrate import migrate_toolchain; migrate_toolchain('myproj', kit_root='...', to_toolchain='openwatcom')"
```

迁移**不会**自动转换汇编源码（§15）：工具只生成移植清单与骨架，完成移植并通过冒烟构建才算完成。

## 扩展新 toolchain（零代码）

新增 toolchain 只需在 kit 中添加配置与资产目录（§17 验收）：

```
sdk/toolchains/<new-id>/toolchain.toml     # phases/tools/model_discovery
sdk/toolchains/<new-id>/models/<m>.toml    # abi/template/assets
sdk/<new-id>/<m>/lib/…                     # 资产 + sha256 哈希
sdk/<new-id>/<m>/template/asm_main.asm     # 头部含 model_marker
```

验证：`list-toolchains` 可见 + init/build 走通（测试 T-10 即此场景）。

## 错误码（§12）

`CRODEV-<CATEGORY>-<NNN>`，类别：CFG（配置）、ASSET（资产）、PATH（路径）、BUILD（构建）、DOSBOX（执行器）、MIGRATE（迁移）。每条错误含涉及文件/字段与建议操作；构建失败会打印 build.log。

## 使用指南

以“NASM Hello World + Turbo C printf”为例的完整工作流（搭 kit、C 桩、三个混编坑、排错速查）：见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)。

## 开发

```bash
.venv\Scripts\python -m pytest tests/ -q          # 全部测试（T-01~T-12，mock kit 驱动）
.venv\Scripts\python scripts/check_no_hardcode.py # T-12 零硬编码检查（exit 0 = 通过）
```

测试用 mock kit（假 dosbox/asm 批处理 + 占位资产哈希）全链路驱动，无需真实 DOSBox-X/Turbo C。真实工具链验收（T-02 turbo-c/large 产出 dist/app.exe）待资产就位后在真机执行。

## 状态

- 已实现：配置层（三层合并/哈希校验/Schema）、哨兵协议、DOS 脚本生成、DOSBox-X 调用器（超时杀树）、build/run/clean/verify、init/set/upgrade/migrate、list + --json、T-01~T-12 测试矩阵。
- 待办：真实 Turbo C/OpenWatcom 资产接入（T-02 真机验收）、ADR 文档目录、VS Code 任务集成（非目标内暂缓）。
