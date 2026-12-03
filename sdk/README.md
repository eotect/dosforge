# crodev SDK 目录（契约 §5.1）

这是 crodev 的默认 SDK 根目录：当项目的 crodev.toml 没有写 `kit_root`、命令也没给 `--kit-root` 时，工具按 `<crodev.py 所在目录>/sdk` 查找。

## 布局

```
sdk/
├── toolchains/                                  # 定义、规则、模板、配置
│   └── <toolchain-id>/
│       ├── toolchain.toml                       # 工具路径、phases
│       ├── models/<m>.toml                      # 内存模型（ABI、资产路径、覆盖）
│       └── <m>/template/asm_main.asm            # 项目模板（头部 model_marker）
└── tools/                                       # 程序自有资产（不分 model）
    ├── <toolchain-id>/lib/                      # 运行库（用户自备 + 哈希）
    └── <tool>/                                  # 工具可执行文件（用户自备）
```

## 已包含的 toolchain / model 定义

| toolchain | models | 汇编器（原生） | 链接器（DOSBox-X） |
|-----------|--------|----------------|--------------------|
| turbo-c   | small, large | nasm -f obj | tlink |
| openwatcom| small, flat  | wasm        | wlink |
| masm      | small        | ml /c       | link16 |

所有 model 定义都遵循契约 §9.2：`[abi]`（指针宽度/返回指令/调用约定/清栈单位）、`[template]`（路径 + model_marker）、`[assets]`（路径，哈希待用户填）、`[phase_overrides.link]`（DOS 侧链接命令）。

## 你需要放进去的东西（用户自备，§1.2）

1. **工具可执行文件**（sdk/tools/<tool>/ 下）：
   - `tools/nasm/nasm.exe`（NASM，Windows 原生）
   - `tools/dosbox-x/dosbox-x.exe`（DOSBox-X）
   - `tools/masm/ml.exe`、`tools/openwatcom/wasm.exe`/`wlink.exe`（按需）

2. **C 运行库资产**（sdk/tools/<toolchain-id>/lib/ 下，**不分 model**，同工具链各 model 共享；见各 lib/README.txt）：
   - tools/turbo-c/lib/：c0s.obj（small）/ c0l.obj（large）、main_s.obj 或 main_l.obj（§8.1 桩，tcc -ms/-ml -c 编译）、cs.lib 或 cl.lib
   - tools/openwatcom/lib/：c0s.obj、cs.lib（wcc 编译的桩）
   - tools/masm/lib/：TC 库或自备纯汇编入口桩

3. **填哈希**：拷入真实库文件后生成 sha256 并加进对应 model.toml 的 `[assets].hashes`：
   ```
   <venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\tools\turbo-c\lib\c0s.obj'))"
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
