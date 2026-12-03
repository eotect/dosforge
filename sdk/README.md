# crodev SDK 目录（契约 §5.1）

这是 crodev 的默认 SDK 根目录：当项目的 crodev.toml 没有写 `kit_root`、命令也没给 `--kit-root` 时，工具按 `<crodev.py 所在目录>/sdk` 查找。

## 布局

```
sdk/
├── toolchains/<toolchain-id>/toolchain.toml    # 工具链定义（工具路径、phases）
├── toolchains/<toolchain-id>/models/<m>.toml   # 内存模型定义（ABI、资产、覆盖）
├── <toolchain-id>/<m>/template/asm_main.asm    # 项目模板（头部 model_marker）
├── <toolchain-id>/<m>/lib/                     # 运行库资产（用户自备）
└── tools/<tool>/                               # 工具可执行文件（用户自备）
```

## 已包含的 toolchain / model 定义

| toolchain | models | 汇编器（原生） | 链接器（DOSBox-X） |
|-----------|--------|----------------|--------------------|
| turbo-c   | small, large | nasm -f obj | tlink |
| openwatcom| small, flat  | wasm        | wlink |
| masm      | small        | ml /c       | link16 |

所有 model 定义都遵循契约 §9.2：`[abi]`（指针宽度/返回指令/调用约定/清栈单位）、`[template]`（路径 + model_marker）、`[assets]`（路径，哈希待用户填）、`[phase_overrides.link]`（DOS 侧链接命令）。

## 你需要放进去的东西（用户自备，§1.2）

1. **工具可执行文件**（sdk/tools/ 下）：
   - `tools/nasm/nasm.exe`（NASM，Windows 原生）
   - `tools/dosbox-x/dosbox-x.exe`（DOSBox-X）
   - `tools/masm/ml.exe`、`tools/openwatcom/wasm.exe`/`wlink.exe`（按需）

2. **C 运行库资产**（各 toolchain 的 lib/ 下，见各 lib/README.txt）：
   - turbo-c/small：c0s.obj、main_s.obj（tcc -ms -c 编译 §8.1 桩）、cs.lib
   - turbo-c/large：c0l.obj、main_l.obj、cl.lib
   - openwatcom：c0s.obj、cs.lib（wcc 编译的桩）
   - masm：TC 库或自备纯汇编入口桩

3. **填哈希**：拷入真实库文件后生成 sha256 并加进对应 model.toml 的 `[assets].hashes`：
   ```
   <venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\turbo-c\small\lib\c0s.obj'))"
   ```

## 使用

```bash
# 显式 --kit-root 永远可用；省略时默认就是本目录
<venv-python> crodev.py list-toolchains
<venv-python> crodev.py init myproj --toolchain turbo-c --model small
cd myproj && <venv-python> crodev.py build && <venv-python> crodev.py run
```

## 验证扩展（契约 §17）

新增 toolchain 只需：加 `toolchains/<id>/toolchain.toml` + `toolchains/<id>/models/<m>.toml` + 资产/模板目录，`list-toolchains` 立即可见，不改任何代码。
