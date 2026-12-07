# crodev SDK 目录（契约 §5.1）

这是 crodev 的默认 SDK 根目录：当项目的 crodev.toml 没有写 `kit_root`、命令也没给 `--kit-root` 时，工具按 `<crodev.py 所在目录>/sdk` 查找。DOS 里 sdk 根挂载为 `d:`（[path].dos_sdk_drive），所以 kit 内的 DOS 工具路径写成 `{dos_sdk_path}/tools/...`。

## 布局

```
sdk/
├── toolchains/                                  # 定义、规则、模板、配置
│   └── <toolchain-id>/
│       ├── toolchain.toml                       # [tools] 表 + [phases] 种子 + [defines]
│       └── models/<m>.toml                      # 内存模型（ABI、模板、资产、c_flags）
└── tools/                                       # 程序自有资产（不分 model）
    ├── <toolchain-id>/lib/                      # 运行库（用户自备 + 可选哈希）
    ├── <toolchain-id>/main.c                    # C 启动桩源（有 compile phase 的工具链）
    ├── <tool-id>/                               # 工具可执行文件（用户自备）
    ├── cmder/CMDER.EXE                          # cmder daemon（已含）
    └── dosbox-x/dosbox-x.conf                   # DOSBox 配置（ver/files/fcbs）
```

toolchain 的模板在 `toolchains/<id>/<model>/template/asm_main.asm`（头部含 model_marker）。

## toolchain.toml 的形状（新架构）

```toml
id = "tc201"
display_name = "Turbo C 2.01"
config_version = "2.0.0"

[tools]
# 标量 = 普通定义（可被引用）；表 = 工具实例
dosbox_dir = "tools/dosbox-x"
nasm_dir   = "tools/nasm"
tcc_dir    = "{dos_sdk_path}/tools/tc201"   # DOS 视角路径

[tools.nasm]                                # type 决定执行方式与路径转换
path = "{nasm_dir}/nasm.exe"                # 隐式注册定义 nasm = 此 path
type = "windows"                            # windows | dos | internal

[tools.dosbox]
path = "{dosbox_dir}/dosbox-x.exe"
type = "windows"
args = ["-c", "mount {sdk_drive} {sdk_dir}",      # 挂载是数据
        "-c", "mount {work_drive} {work_dir}",
        "-c", "{work_drive}:"]

[tools.tcc]
path = "{tcc_dir}/tcc.exe"
type = "dos"

[phases]
order = ["assemble", "compile", "link"]

[phases.assemble]                           # commands = token 数组；
commands = [["nasm", "-f", "obj", "{#asm_sources}", "-o", "{obj_dir}/{item_stem}.obj"]]
                                            # {…} 在项目装载期求值（init 原样播种）

[defines]                                   # 定义空间（$BUILD 宏等）
asm_cmd = "{nasm} -f obj"
c_cmd = "{tcc} {c_flags} -c -n{obj_dir}"
asm_objects = "$BUILD({asm_sources},+,{obj_dir},/\\.asm$/,.obj)"
c_objects = "$BUILD({c_sources},+,{obj_dir},/\\.c$/,.obj)"
link_files = "{start_obj}+{asm_objects}+{c_objects},{output},,{runtime_lib}"

[model_discovery]
models_dir = "toolchains/tc201/models"
```

model.toml（`[phase_overrides]` 现在只放标量定义）：

```toml
id = "small"
toolchain = "tc201"
[abi] ...
[template] path = "toolchains/tc201/small/template/asm_main.asm"
[assets]
start_obj   = "{dos_sdk_path}/tools/tc201/lib/c0s.obj"   # DOS 视角引用
runtime_lib = "{dos_sdk_path}/tools/tc201/lib/cs.lib"
[phase_overrides]
c_flags = "-ms"                              # model 唯一差异维度
```

## 已包含的 toolchain / model 定义

| toolchain | models | 汇编器（原生） | C 编译（DOS） | 链接器（DOS） | 状态 |
|-----------|--------|----------------|---------------|----------------|------|
| tc201     | small, large | nasm -f obj | tcc | tlink | **真机验证**（nasmtc/nasmtc2） |
| cmder     | daemon | —（cmder 是 DOS 命令 daemon，无 asm 入口） | tcc | tlink | **真机验证**（utils/cmder 自举） |
| openwatcom| small, flat | wasm | wcc | wlink | 配置就绪，待真机验收 |
| masm      | small  | ml /c | — | link16 | 配置就绪，待真机验收 |
| qbx71     | near, far | —（BASIC 编译器） | bc | link | **真机验证**（examples/qbhello，app.exe 4956B） |

qbx71 = Microsoft QuickBASIC Extended 7.1：near = 近字符串（BC 默认，无旗标）、far = /Fs（far-strings support，无 /Ff 参数——用户实测）；LINK @rsp 是多行应答（obj/exe/list/lib 四行 + 收尾空行）。

cmder 的三段式 phases（dos_start/dos_execute/dos_exit）演示 internal 工具（cmder_ctrl）+ 文件 IPC 的用法；`{cmd}` 有默认定义，项目里按需改写 dos_execute 的命令序列。

## 你需要放进去的东西（用户自备，§1.2）

1. **工具可执行文件**（sdk/tools/<tool>/ 下）：
   - `tools/nasm/nasm.exe`（NASM，Windows 原生）
   - `tools/dosbox-x/dosbox-x.exe`（DOSBox-X）
   - `tools/tc201/tcc.exe`、`tlink.exe`（Turbo C 2.01 的 DOS 侧工具；或按 [tools] 自定义 tcc_dir 指向你的 TC 安装）
   - `tools/openwatcom/wasm.exe`/`wcc.exe`/`wlink.exe`、`tools/masm/ml.exe`/`link16.exe`（按需）
   - `tools/qbx71/bc.exe`、`link.exe`、`qbx.exe`、`bcl71enr.lib`（QuickBASIC Extended 7.1 发行版；QBX.INI 内嵌的 DOS 侧库路径按需自行调整）

2. **C 运行库资产**（sdk/tools/<toolchain-id>/lib/ 下，**不分 model**，同工具链各 model 共享；见各 lib/README.txt）：
   - tools/tc201/lib/：c0s.obj（small）/ c0l.obj（large）、cs.lib / cl.lib
   - tools/openwatcom/lib/、tools/masm/lib/：按各 lib/README.txt
   - C 启动桩**不需要预先编译**：compile phase 每次 build 用 tcc 现编 main.c（init 复制进项目）

3. **哈希（可选防篡改）**：拷入真实库后生成 sha256 加进对应 model.toml 的 `[assets].hashes`：
   ```
   <venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\tools\tc201\lib\c0s.obj'))"
   ```
   无 hashes 表 = 只查存在性；有 = 篡改即 CRODEV-ASSET-002。

## 使用

```bash
# 显式 --kit-root 永远可用；省略时默认就是本目录
<venv-python> crodev.py list-toolchains
<venv-python> crodev.py init myproj --toolchain tc201 --model small
cd myproj && <venv-python> ..\crodev.py build && <venv-python> ..\crodev.py run
```

## 验证扩展（契约 §17）

新增 toolchain 只需：加 `toolchains/<id>/toolchain.toml`（[tools] 表 + [phases].commands + [defines]）+ `toolchains/<id>/models/<m>.toml` + 资产/模板目录，`list-toolchains` 立即可见，不改任何代码（T-10 即此场景）。
