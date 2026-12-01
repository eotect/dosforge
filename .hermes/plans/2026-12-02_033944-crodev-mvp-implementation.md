# crodev MVP 实现计划

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** 按 软件架构.md（v1.1，唯一架构契约）实现 crodev MVP：Python CLI 编排 NASM（Windows 原生）+ 链接/运行（DOSBox-X），零硬编码，通过 §14 全部测试 T-01~T-12。

**Architecture:** 单包 Python 3.10+（入口 crodev.py，模块 config/phase/dosbox/sentinel/migrate/cli）；配置三层合并（toolchain.toml + model.toml + crodev.toml），JSON Schema 加载时校验；DOS 侧脚本由 Python 生成，成败只看哨兵文件（build.ok/build.err/exitcode.txt），不依赖 DOSBox 退出码。资产用占位文件 + 哈希说明，Turbo C/OpenWatcom 本体用户自备。

**Tech Stack:** Python 3.10+ 标准库（tomllib/jsonlib-json/schema 手写校验或 jsonschema）、tomli-w（写 TOML，可选）、pytest（测试）、NASM + DOSBox-X（用户自备，测试可用 mock toolchain 驱动）。

**契约约束（每个任务都必须遵守，违反即返工）：**
- 零硬编码：源码不得出现 "small"/"large"/"turbo-c"/"c0l.obj"/"dist/app.exe" 等字面量，全部来自配置（T-12 grep 检查）。
- build/run/verify/clean 只读 crodev.toml；写操作仅限 init/upgrade-model-config/migrate-*/set，写前备份 .crodev/backups/，写后校验 schema 并打印 diff。
- 成败判定只看哨兵文件；DOSBox 超时强杀判失败。
- 错误统一 CRODEV-<CATEGORY>-<NNN>（CFG/ASSET/PATH/BUILD/DOSBOX/MIGRATE）+ 文件/字段 + 建议操作。
- 所有配置必须有 JSON Schema，加载时校验；hashes 为 sha256:<hex>。
- 每个 task 完成即 commit（feat:/test:/docs: 前缀），不 push。

---

## Phase 0：项目骨架与测试基建

### Task 1: 包骨架 + pytest 基建
**Objective:** 建立目录结构与可运行的空测试套件。
**Files:**
- Create: `crodev.py`（入口，暂只有 `main()` 占位 + argparse 骨架）、`crodev/__init__.py`
- Create: `crodev/errors.py`（CrodevError 基类：code/message/file/hint + CRODEV-<CATEGORY>-<NNN> 格式化）
- Create: `tests/conftest.py`、`tests/test_errors.py`
- Create: `pyproject.toml`（project 元数据 + `[tool.pytest.ini_options] testpaths=["tests"]`）、`requirements-dev.txt`（pytest）
- Create: `README.md`（占位：安装/初始化/构建/迁移/扩展，随实现回填）、`docs/adr/`（空目录 + .gitkeep）
**Steps:**
1. 写 `tests/test_errors.py`：断言 `CrodevError("CFG", 1, "msg", file=..., hint=...)` 渲染为 `CRODEV-CFG-001` 且 str 含 hint。
2. Run: `python -m pytest tests/test_errors.py -v` → 预期 FAIL（模块不存在）。
3. 实现 `crodev/errors.py` 最小版本；`crodev.py` 仅含 `def main(argv=None): ...` 与 `if __name__ == "__main__"`。
4. Run: `python -m pytest -v` → 预期 PASS。
5. Commit: `git add -A && git commit -m "feat: project skeleton with error-code base"`

### Task 2: JSON Schema 校验基建
**Objective:** 加载时 schema 校验的统一入口。
**Files:**
- Create: `crodev/schema.py`（load_schema(name) + validate(obj, schema) -> list[str]）
- Create: `schema/crodev-2.0.json`、`schema/toolchain-1.0.json`、`schema/model-1.0.json`（按契约 §4.2/§9.1/§9.2 写字段：type/required/enum/pattern，未知字段允许——additionalProperties 不设 false）
- Test: `tests/test_schema.py`
**Steps:**
1. 写失败测试：合法 crodev.toml dict 通过；缺 schema_version 报错；model.toolchain 与目录 toolchain id 不一致由调用方校验（先测 schema 层 enum/pattern）。
2. Run pytest → FAIL。实现 schema.py（优先用 jsonschema 库；若不引依赖则手写子集校验器，仅支持 type/required/enum/pattern/items/properties）。
3. Run pytest → PASS。Commit: `feat: schema validation infrastructure`

---

## Phase 1：配置层（config 模块，ADR-008/009/010）

### Task 3: TOML 加载 + crodev.toml 解析
**Objective:** 加载并校验项目文件，未知字段保留忽略。
**Files:**
- Create: `crodev/config.py`（load_toml、ProjectConfig dataclass、load_project(root)）
- Test: `tests/test_config.py`
**Steps:**
1. 写失败测试：合法 crodev.toml（含 §4.2 全部表）解析成功；未知字段不报错且保留；schema_version 不兼容报 CRODEV-CFG-001。
2. Run pytest → FAIL；实现（tomllib 只读；路径字段全部相对 root 存储）。
3. Run pytest → PASS。Commit: `feat: project config loading with schema validation`

### Task 4: toolchain.toml / model.toml 加载与三层合并
**Objective:** 实现契约 §7 合并顺序：toolchain 默认 phases → model phase_overrides 覆盖 → 与 crodev.toml 固化 [model.phases] 比对。
**Files:**
- Modify: `crodev/config.py`（load_toolchain、load_model、merge(toolchain, model) -> EffectiveConfig）
- Test: `tests/test_config_merge.py`（fixture：tests/fixtures/mock-kit/sdk/toolchains/mock/models/default.toml）
**Steps:**
1. 写失败测试：合并结果 = toolchain phases 被 model phase_overrides 覆盖；与固化 phases 不一致报错并提示运行 crodev upgrade-model-config（CRODEV-CFG-002）；占位符集合从合并结果可枚举。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: three-layer config merge with drift detection`

### Task 5: 哈希与资产校验
**Objective:** config_hash 与 SDK 一致性校验（每次 build 必查）。
**Files:**
- Create: `crodev/assets.py`（sha256_file、verify_hashes(assets: dict) -> None，缺失/不匹配抛 CRODEV-ASSET-001/002）
- Test: `tests/test_assets.py`
**Steps:**
1. 写失败测试：占位文件哈希匹配通过；删文件 → CRODEV-ASSET-001；内容篡改 → CRODEV-ASSET-002。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: asset existence and sha256 verification`

---

## Phase 2：DOS 执行层（dosbox + sentinel，ADR-001/002/003）

### Task 6: 哨兵协议
**Objective:** 实现 §6.4 判定逻辑（Windows 侧唯一成败依据）。
**Files:**
- Create: `crodev/sentinel.py`（SentinelSet 清理/等待/判定：ok+无err=成功；err=失败读 log；都不存在=失败"脚本未完成，可能超时或崩溃"；都存在=失败"哨兵冲突"）
- Test: `tests/test_sentinel.py`
**Steps:**
1. 写失败测试覆盖四种组合 + 等待轮询（poll interval 0.05s，注入 fake clock）。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: sentinel file protocol`

### Task 7: DOS 脚本生成器
**Objective:** Python 生成符合哨兵协议的 .bat（脚本头删旧哨兵、输出重定向 build.log 追加、末尾 exit）。
**Files:**
- Create: `crodev/dosbox.py` 中的 render_script(commands, sentinels, log) -> str
- Test: `tests/test_dosbox_script.py`
**Steps:**
1. 写失败测试：生成的脚本首行删除三个哨兵；每条命令输出 `>> {log}`；成功分支写 build.ok + exitcode 0；失败分支写 build.err + exitcode 非 0；脚本以 exit 结束。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: dos batch script renderer`

### Task 8: DOSBox-X 调用器 + 超时强杀
**Objective:** §6.3 调用规范：-c 注入、超时 terminate 判失败。
**Files:**
- Modify: `crodev/dosbox.py`（run_dosbox(mounts, script, timeout) -> SentinelResult；subprocess.Popen + wait(timeout) → kill）
- Test: `tests/test_dosbox_run.py`（用 mock toolchain：dosbox 路径指向一个假 exe/批处理，可测超时与哨兵回写）
**Steps:**
1. 写失败测试：正常回写哨兵 → 成功；超时 → 进程被杀且判失败（CRODEV-DOSBOX-001，提示 timeout_seconds）；脚本未写哨兵 → 失败。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: dosbox-x runner with timeout and sentinel verdict`

---

## Phase 3：构建编排（phase + cli build）

### Task 9: Phase 引擎 + 占位符渲染
**Objective:** §7.3 占位符（{entry}/{obj}/{output}/{map}/{log}/{start_obj}/{main_obj}/{runtime_lib}/{user_lib}）渲染命令数组，按 [model.phases] 顺序执行。
**Files:**
- Create: `crodev/phase.py`（render_phase(cmds, mapping) -> list[str]，缺失占位符加载时报 CRODEV-CFG-003，运行时未知占位符默认替换为空）
- Test: `tests/test_phase.py`
**Steps:**
1. 写失败测试：全占位符渲染正确；缺失占位符在配置加载时报错；extra 占位符运行时替换空串。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: phase engine with placeholder rendering`

### Task 10: build 命令（校验链 + 执行）
**Objective:** §10.1 完整行为：加载校验 → 哈希 → 展开字段比对 → model_marker → 路径策略 → 清理哨兵 → 逐 phase（assemble 原生 / link DOSBox）→ 哨兵判定 → 产物收集。
**Files:**
- Create: `crodev/builder.py`（run_build(root, json_output=False)；assemble 在 Windows 直接 subprocess，link/run 走 dosbox）
- Create: `crodev/pathpolicy.py`（ASCII/8.3/无空格校验，违例 CRODEV-PATH-001）
- Create: `crodev/template.py`（model_marker 头部校验，CRODEV-CFG-004）
- Modify: `crodev/cli.py`（子命令 build，支持 --json）
- Test: `tests/test_build.py`、`tests/test_pathpolicy.py`、`tests/test_template.py`
**Steps:**
1. 先写 pathpolicy/template 失败测试并实现（小步）。
2. 写 build 失败测试（mock toolchain 全链路）：成功路径产出 dist/ 产物；model_marker 篡改失败（T-03）；删资产失败（T-04）；路径含空格失败（T-05）；DOS 脚本失败读 build.err（T-06，假 dosbox 写 build.err）；超时判失败（T-07）；config_hash 不匹配失败（T-08）。
3. Run pytest → FAIL；实现 builder 直到全绿。
4. Run pytest → PASS。Commit: `feat: build orchestration with full validation chain`

### Task 11: run / clean / verify
**Objective:** run = build + 运行产物（DOSBox）；clean 删 build/dist（不写 toml）；verify 只校验不构建（§11 全项）。
**Files:**
- Modify: `crodev/cli.py`、`crodev/builder.py`
- Test: `tests/test_cli_commands.py`（CliRunner 或 subprocess 调 crodev.py）
**Steps:**
1. 写失败测试：run 在 mock 下执行 run phase；clean 后 build/dist 消失且 crodev.toml mtime 不变；verify 对好项目 0 退出、对坏配置逐项报错。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: run/clean/verify commands`

---

## Phase 4：写操作命令（init / set / upgrade / migrate，ADR-006/007/011）

### Task 12: init + templates/project 骨架
**Objective:** `crodev init <dir> --toolchain <id> --model <id>`：复制骨架、展开固化 [toolchain.tools]/[model.assets]/[model.phases] 与哈希、校验路径策略。
**Files:**
- Create: `crodev/init.py`、`templates/project/`（crodev.toml 模板、asm_main.asm 模板、.crodev/{backups,migrations}/.gitkeep）
- Test: `tests/test_init.py`（T-01）
**Steps:**
1. 写失败测试：init 后 crodev.toml 通过 schema；展开字段与合并结果一致；重复 init 拒绝；非法 toolchain/model 报 CRODEV-CFG-005。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: project initialization with frozen expansion`

### Task 13: set + 写操作通用流程（备份/schema 校验/diff）
**Objective:** 契约 §4.4：所有写 crodev.toml 的命令走统一管线——备份 → 修改 → schema 校验 → 打印 diff，失败回滚。
**Files:**
- Create: `crodev/writer.py`（atomic_write_project(edit_fn, root)）
- Modify: `crodev/cli.py`（set 子命令，仅允许 [build]/[hooks] 等白名单字段）
- Test: `tests/test_writer.py`
**Steps:**
1. 写失败测试：set 修改前 .crodev/backups/ 出现备份；修改后打印 diff；非法 key 拒绝；写坏后自动回滚。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: guarded project-file writer with backup and diff`

### Task 14: upgrade-model-config + migrate-model / migrate-toolchain
**Objective:** upgrade 重新展开并更新哈希；migrate 生成备份/移植清单/最小骨架（*.old 保留）/更新 toml/写迁移记录，不自动转换源码。
**Files:**
- Create: `crodev/migrate.py`
- Modify: `crodev/cli.py`
- Test: `tests/test_migrate.py`（T-09）
**Steps:**
1. 写失败测试：migrate-model 后旧模板为 *.old、.crodev/migrations/ 有记录、清单列出 ABI 差异（从 [abi] 表 diff 生成）；源码内容未被改动。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: model-config upgrade and honest migration`

---

## Phase 5：只读查询 + 验收测试

### Task 15: list-toolchains / list-models + --json
**Objective:** 扫描 sdk/toolchains/ 目录（model_discovery.models_dir），输出可脚本化，--json 字段完整。
**Files:**
- Modify: `crodev/cli.py`（全局 --json：成功输出 {"ok":true,...}，失败输出错误对象）
- Test: `tests/test_cli_json.py`（T-11）
**Steps:**
1. 写失败测试：list-toolchains 可见 mock 与 turbo-c（配置存在即可，无需本体）；--json 可 json.loads 且含关键字段。
2. Run pytest → FAIL；实现。
3. Run pytest → PASS。Commit: `feat: discovery commands with json output`

### Task 16: mock toolchain 全链路 + T-12 硬编码 grep
**Objective:** T-10（纯配置 toolchain 可见且可 build）与 T-12（grep 源码无项目字面量）。
**Files:**
- Create: `tests/fixtures/mock-kit/sdk/toolchains/mock/toolchain.toml`、`.../models/default.toml`、占位资产
- Create: `scripts/check_no_hardcode.py`（对 crodev/ crodev.py grep -E '"(small|large|huge|flat|turbo-c|openwatcom)"|c0l\.obj|dist/app\.exe'，命中即退出 1；注释/测试 fixture 除外需在脚本中豁免清单维护）
- Modify: `pyproject.toml`（注册 pytest marker 或 addopts）
**Steps:**
1. 写失败测试：仅新增 mock 配置目录后 list-toolchains 可见且 build 走通（不改 crodev.py）。
2. Run pytest → FAIL；实现缺失部分。
3. Run `python scripts/check_no_hardcode.py` → 预期退出 0（若命中则回改源码改配置）。
4. Commit: `test: mock toolchain end-to-end and no-hardcode check`

### Task 17: 收尾——README、ADR 文档、全量回归
**Objective:** 交付物清单（§16）补齐 + §14 全绿。
**Files:**
- Modify: `README.md`（安装、init、build、run、migrate、扩展新 toolchain 步骤——验收要求 10 分钟内走通）
- Create: `docs/adr/ADR-001.md` ~ `ADR-011.md`（每条：背景/选项/决策/代价/失效条件）
**Steps:**
1. Run: `python -m pytest -v` → 预期全部 PASS（T-01~T-12 对应测试齐全）。
2. Run: `python scripts/check_no_hardcode.py` → 0。
3. 回填 README 操作步骤并人工演练一遍 init + build + run（mock kit）。
4. Commit: `docs: README, ADR records, final regression`

---

## 风险与权衡

- **真实 DOSBox-X/Turbo-C 不可用**：全链路测试用 mock toolchain（假 dosbox 可执行 + 占位资产）；真实端到端（T-02 turbo-c/large 产出 dist/app.exe）标记为 `@pytest.mark.real_kit` 跳过，待用户环境提供本体后跑。
- **tomli-w 写 TOML 丢注释**：写操作重写文件会丢失用户注释——符合契约（crodev.toml 是工具生成文件），在 README 说明。
- **jsonschema 依赖**：若不引第三方依赖，手写校验器只支持 §9 用到的关键字，功能足够但需在 schema.py 注明限制。
- **DOSBox 在 CI 中无显示环境**：mock 假 exe 方案规避；真实 DOSBox 调用仅 manual 验证。

## 开放问题

1. 依赖策略：允许引入 jsonschema/tomli-w，还是严格标准库？（建议：允许，requirements-dev.txt + requirements.txt 分开）
2. 真实 Turbo C 2.0 资产（c0l.obj/main_l.obj/cl.lib）何时可获取？获取前 T-02 持续 skip。
3. 8.3 短路径校验在无真实短名的 NTFS 卷上如何模拟？（建议：仅校验无空格 + ASCII + 路径长度，8.3 检查列为警告级）
