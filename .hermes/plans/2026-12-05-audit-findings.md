# 架构迁移审计（多命令 phase：argv 数组的数组）

## 架构变更核心
- 旧：`[model.phases]` phase = 平铺 argv 列表（如 `["dosbox.exe", "-c", "copy ..."]`），一个 phase 一个命令。
- 新：phase = **argv 数组的数组**（`[["tool", "arg"], ["tool2", "arg2"]]`），每个 phase 可含多条命令。
- kit 配置（toolchain.toml `[phases.<n>]`）保持 tool+args 形式；merge 后转换为 commands 形式与 frozen 比对。

## 源码审计结论
### crodev/config.py
- merge_configs 已改：tool/args → commands（`[[tool]+args]`）转换 + tools_map 展开 + frozen 比对。**但存在 bug**：
  - L164: `Path(tools_map[tool]).name.lower() == "dosbox"` —— 硬编码 "dosbox" 判断（T-12 违规 + 逻辑错误：fake_dosbox.bat 的 name.lower() 是 "fake_dosbox"）。导致 mock kit 的 phases 走 native 分支，但两分支展开结果相同，暂未爆。
  - 两个分支完全相同（L166/L169 冗余）。
- _freeze_expansion（L225）产出 commands 形状 frozen dict：`frozen[name] = commands`（已带 tool 路径）。
- upgrade_model_config（L238）写 data["model"]["phases"] = frozen。OK。

### crodev/init.py
- run_init L48-54：**未随架构更新**！仍用旧平铺格式 `frozen_phases[name] = [tool_path] + args`，产出 flat argv 而非 argv-of-argv。
  - merge 后 phases 已是 commands 形状（无 tool/args 键）→ init 平铺逻辑取 `[] + []` = 空列表！**init 产出空 phases。这是 test_init/test_tool_missing/test_spawn_precheck/test_buildlog/test_t10 失败的根因。**

### crodev/migrate.py
- _freeze_expansion 同 init.py 一样是**旧格式**（flat），migrate 产出的 phases 与 builder 期望的 argv-of-argv 不匹配。

### crodev/config.py vs migrate.py 重复
- config.py 也有一个 _freeze_expansion（commands 形状，新）；migrate.py 有旧版。两处不一致，需统一到 config.py 新版。

### crodev/builder.py（重写版）
- run_build 返回 dict {"ok": True, ...} 而非 BuildResult —— cli.py / crodev.py 未同步（仍访问 .phases_run / .success）。
- run_build 现在自读 crodev.toml（不经 load_project），跳过 schema 验证。
- _run_phase 新实现：host fake dosbox 时 python 侧写 build.ok/build.err；真实 dosbox 走 tempfile 脚本 + subprocess shell。
- cli.py run_command 里 re-execute run phase 用旧签名 `_run_phase(...)`（无 is_dos_phase 参数）→ 需适配。
- cli.py run_verify 签名无 kit_root 参数 → crodev.py 传了 kit_root= 会炸。
- cli.py run_command 无 kit_root 参数 → crodev.py 传了会炸。
- builder 里 `_phase_is_dos` 有两个定义（L114 与 L524 重复定义，后者覆盖前者，行为相同——需清理）。

### crodev/writer.py
- _render_value 定义了两次（L34 与 L68，内容相同）→ 清理。
- _render_phases：数组数组渲染 OK。
- _render_table 里 model.phases 特判渲染为 inline table；其余 dict 走 sub-table。OK。

### crodev.py
- run_build 现在返回 dict；crodev.py L125 `result.phases_run` → AttributeError。需改为 result["phases"]。
- run_verify/run_command 传 kit_root= 但 cli.py 未接收。

### schema
- crodev-2.0.json model.phases：array of array of string。OK 与新架构一致。
- toolchain-1.0.json phases.additionalProperties.properties.commands: array of array。OK。
- model-1.0.json phase_overrides 仍是 tool+args。OK（kit 配置保持 tool/args）。
- 旧 toolchain-1.0.json phases.order items 有 enum（assemble/compile/link/run）？现 schema 无 enum → test_enum_violation_reported 失败。需查旧 schema 确认。

## 测试审计结论（26 失败分组）
A. **init/migrate 冻结格式旧**（根因：init.py/migrate.py 未转换 argv-of-argv）：
   - test_init.py::test_frozen_expansion_matches_kit
   - test_tool_missing.py 3 个（run_init 后 build，phases 空 → 走不到 assemble）
   - test_spawn_precheck.py 2 个
   - test_buildlog_commands.py 4 个
   - test_t10_t12.py::test_new_toolchain_discoverable_and_buildable
B. **builder 返回 dict 但测试/调用方期望 BuildResult**：
   - test_tool_missing.py::test_sdk_relative_tool_resolves_and_builds（result.success）
   - test_t10_t12.py（result.success）
   - test_cli_commands.py::TestRun（result.success）
   - crodev.py（.phases_run）
   → 决策：保持 dict {"ok":...}（新架构），更新调用方与测试用 result["ok"]。
C. **cli.py 签名不匹配**：
   - run_verify(root, kit_root=) TypeError（crodev.py 调用）
   - run_command(root, kit_root=) TypeError
   - test_cli_commands.py::test_good_project_passes（run_verify 内 kit_root 解析 bug：`(root / abs_path)` 拼接绝对路径失败）
   - test_entry_cli.py::test_verify_json_ok、test_build_then_clean（TypeError 链）
D. **merge_configs 新旧形状冲突**：
   - test_config_merge.py::test_merge_applies_overrides（eff["phases"]["assemble"]["args"] 现已变成 commands 形状）
   - test_merge_no_drift_when_frozen_matches（frozen 构造方式旧）
E. **expand_sources 行为变更**：
   - 现在返回 `build\\a.obj`（Windows 反斜杠）且空 sources 时不含 asm_objs/c_objs 键。
   - test_sources.py 2 个失败。旧版用 f"{obj_dir}/{stem}.obj"（正斜杠）且空列表也产生键。
   → 恢复旧行为：正斜杠 + 空列表也返回键（旧版语义更稳）。
F. **schema enum 测试**：test_schema.py::test_enum_violation_reported —— 旧 schema toolchain phases.order items 有 enum；现 schema 无 enum → 测试期望 enum 违规被报告。
   → 在 toolchain-1.0.json phases.order items 加 enum（值需与架构文档一致）。
G. **dosbox_args**：
   - test_dosbox_args.py::_split_args 被删（新 builder 未定义）。
   - 新 builder 只在真 dosbox 分支嵌 dosbox_args（未 split）；host fake 分支完全忽略 dosbox_args → fake .bat 记录的 argv 里没有用户参数。
   - test_frozen_args_reach_the_dosbox_argv 失败。
   → 需要：恢复 _split_args；host fake 分支把 dosbox_args 也传给 fake dosbox。
H. **writer roundtrip**：test_writer_roundtrip 2 个 —— 测试用旧 flat 格式写 phases（["dosbox","-c",cmd]），parsed["model"]["phases"]["compile"][2] 现在是子数组而非字符串。
   → 更新测试为新 argv-of-argv 格式 [["dosbox","-c",cmd]]。
I. **test_build.py T-06/T-07**：
   - T-06：改 model.toml 后 config_hash 不匹配 → 需同时刷新 project [model].config_hash（已加补丁逻辑，整理干净）。
   - T-07：改 frozen phases + tools 后同样 hash 失配；且 host fake 下 subprocess.run(timeout=) 抛 TimeoutExpired 未捕获 → 需 builder 转 CRODEV-DOSBOX-001。
J. **UnicodeDecodeError 警告**（build.log 读取/subprocess capture）：builder L227 text=True 无 encoding → 加 encoding="utf-8", errors="replace"。

## 修复计划（按依赖序）
1. **统一 freeze 逻辑**：init.py/migrate.py 改用 config.py._freeze_expansion（commands 形状）。
2. **expand_sources 恢复旧语义**（正斜杠、空列表键存在）。
3. **builder**：
   - 删除重复 _phase_is_dos 定义；
   - 捕获 subprocess.TimeoutExpired → CRODEV-DOSBOX-001；
   - merge_configs 去掉 "dosbox" 硬编码字面量（T-12）；
   - capture 加 encoding/errors；
   - host-fake DOS 分支把 dosbox_args 传给 fake dosbox；恢复 _split_args。
4. **cli.py**：run_verify/run_command 接受 kit_root=None；run_command 内 run-phase 重执行适配新 _run_phase 签名（is_dos_phase）；run_verify kit_root 绝对路径解析修复。
5. **crodev.py**：result["phases"] 适配 dict。
6. **schema**：toolchain-1.0.json phases.order items 加 enum。
7. **测试更新**：
   - test_config_merge：期望 commands 形状（["args"] → ["commands"]）；no_drift 构造用 tools_map 展开后比较。
   - test_writer_roundtrip：argv-of-argv 格式。
   - test_build.py T-06/T-07：整理补丁逻辑（T-06 刷新 config_hash；T-07 刷新 phases + hash）。
   - 其余 init/buildlog/spawn/t10/tool_missing：init 修复后应过（result.success → result["ok"] 的测试需更新）。
