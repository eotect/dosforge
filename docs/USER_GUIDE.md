# dosforge 使用指南 —— 以"NASM Hello World 链接 Turbo C 库 printf"为例

本指南以一个真实任务为主线，完整走一遍 dosforge 的日常工作流：在 Windows 上写 NASM 汇编，在 DOSBox-X 里编译 C 桩、用 TLINK 链接 Turbo C 运行库，调用 `printf` 打印 "Hello, World!"。

> 架构决策与术语见《软件架构.md》；本指南只讲"怎么做"。
> 命令统一用 `<venv-python> crodev.py ...` 形式（`<venv-python>` = `.venv\Scripts\python.exe`，下同）。

---

## 0. SDK 的默认位置

dosforge 的 SDK（toolchain/model 定义、模板、工具）默认放在 **crodev.py 所在目录的 sdk/ 子目录**。项目 crodev.toml 没有 `kit_root` 键、命令没给 `--kit-root` 时，一切 kit 查找都落到这里。位置不合适时仍可：init 时 `--kit-root <path>` 显式指定，或在 crodev.toml 顶层写 `kit_root = "..."`（显式指定永远优先）。

仓库自带的 sdk/ 已含五套 toolchain 定义（tc201: small/large、cmder: daemon、openwatcom: small/flat、masm: small、qbx71: near/far——QuickBASIC Extended 7.1）与全部模板文本资产；二进制运行库（c0s.obj/cs.lib 等）与工具可执行文件按 sdk/README.md 的说明放入即可。

## 0.1 前置条件（用户自备，契约 §1.2）

| 工具 | 用途 | 是否需要 DOS 环境 |
|------|------|------------------|
| Python 3.10+ | 运行 dosforge | 否 |
| NASM | 汇编 `-f obj`（OMF 格式） | **否**（ADR-001：汇编器 Windows 原生运行） |
| Turbo C 2.01 | tcc 编译 C 桩、TLINK、c0s.obj、cs.lib | 是（tcc/tlink 是 16 位 DOS 程序） |
| DOSBox-X | 运行 tcc/tlink 与产物 | 是 |

**Small 模型需要的两个 TC 资产**（本指南全程用 small，最简单）：

- `c0s.obj` — C 启动码（初始化 DS/SS/栈，然后 call main）
- `cs.lib` — small 模型运行库（printf 所在）

C 启动桩（main.c → main.obj）**不再需要预先编译**：新架构的 compile phase 每次 build 都会在 DOSBox 里用 tcc 现编（见 §2.3）。

## 1. 心智模型：配置即定义空间，装载期一次定稿

```
crodev-kit/（SDK，你搭一次）
  sdk/toolchains/tc201/toolchain.toml        ← [tools] 表 + [phases] 种子 + [defines]
  sdk/toolchains/tc201/models/small.toml     ← ABI + 模板 + 资产（{dos_sdk_path} 引用）
  sdk/tools/tc201/lib/*                      ← c0s.obj / cs.lib（用户自备，不分 model）
  sdk/tools/nasm/nasm.exe, sdk/tools/dosbox-x/dosbox-x.exe

myproj/（init 播种）
  crodev.toml       ← init 把 kit 定义"原样播种"进项目（占位符不展开——
                      展开发生在项目自己的装载期），此后用户全权
  asm_main.asm      ← 模板复制
  main.c            ← C 启动桩源（复制）
  build/            ← 目标文件 + link*.rsp + build.log + 哨兵文件（build 时创建）
  out/app.exe       ← 产物
```

装载规则（用户指令）：**全部在装载期求值**。项目 crodev.toml 的定义自上而下依次展开——`{name}` 引用、`$BUILD(...)`、`$DOSPATH(...)`、`{#name}` repeat、`{xxx}` 随机名——每条定义求值一次、结果定稿，后面的定义可以引用前面的。之后 phase 命令的渲染只是纯文本替换。

这意味着：`dosforge resolve` 可以输出一份**完全定稿**的 crodev.toml（所有占位符已变成具体值），保存后可直接替换原文件使用。

## 2. kit 已就位：tc201 定义解读

仓库 sdk/ 已带 tc201 定义，这一节解读它的形状（自己搭 kit 时照此结构）。

### 2.1 sdk/toolchains/tc201/toolchain.toml

```toml
id = "tc201"
display_name = "Turbo C 2.01"
config_version = "2.0.0"

[tools]
# 工具实例表：type = windows（host 直跑）| dos（DOSBox 内跑）| internal（builder 内建）
# 标量键同时是普通定义（可被引用）
dosbox_dir = "tools/dosbox-x"
nasm_dir = "tools/nasm"
tcc_dir = "{dos_sdk_path}/tools/tc201"     # DOS 视角：d:/tools/tc201

[tools.nasm]
path = "{nasm_dir}/nasm.exe"               # 隐式注册定义 nasm = 此 path
type = "windows"

[tools.dosbox]
path = "{dosbox_dir}/dosbox-x.exe"
type = "windows"
# 挂载是数据：args 模板即挂载方式，{sdk_dir}/{work_dir} 等由程序注入
args = ["-c", "mount {sdk_drive} {sdk_dir}",
        "-c", "mount {work_drive} {work_dir}",
        "-c", "{work_drive}:"]

[tools.tcc]
path = "{tcc_dir}/tcc.exe"                 # DOS 工具：DOSBox 内执行
type = "dos"

[tools.tlink]
path = "{tcc_dir}/tlink.exe"
type = "dos"

[phases]
order = ["assemble", "compile", "link"]

[phases.assemble]
commands = [
  ["nasm", "-f", "obj", "{#asm_sources}", "-o", "{obj_dir}/{item_stem}.obj"],
]

[phases.compile]
commands = [
  ["dosbox", "-c", "{c_cmd} {#c_sources}"],
]

[phases.link]
commands = [
  ["write_file", "--dos", "--ansi", "{obj_dir}/link{xxx}.rsp", "$DOSPATH({link_files})"],
  ["dosbox", "-c", "{tlink} @{obj_dir}/link{xxx}.rsp"],
]

[defines]
asm_cmd = "{nasm} -f obj"
c_cmd = "{tcc} {c_flags} -c -n{obj_dir}"
asm_objects = "$BUILD({asm_sources},+,{obj_dir},/\\.asm$/,.obj)"
c_objects = "$BUILD({c_sources},+,{obj_dir},/\\.c$/,.obj)"
link_files = "{start_obj}+{asm_objects}+{c_objects},{output},,{runtime_lib}"

[model_discovery]
models_dir = "toolchains/tc201/models"
```

要点：

- **type 决定执行方式**：程序按 phase 第一个 token 查 [tools] 表——`windows` host 直跑，`dos` 生成 DOS 脚本进 DOSBox，`internal` builder 内建（`write_file`/`cmder_ctrl`）。
- **`{dos_sdk_path}` = DOS 里 sdk 根的路径**（`d:/`）。tcc_dir 引用它，tcc/tlink/start_obj 的路径在装载期就烘成 DOS 形态（`d://tools/tc201/...` → `$DOSPATH` 折叠成 `d:\tools\tc201\...`）。
- **[phases] 是种子**：init 播种进项目 crodev.toml 的 [build.phases]，之后用户全权改写。
- **link 两步**：write_file 写响应文件（`link{xxx}.rsp`——`{xxx}` 每次构建一个随机名，write_file 与 tlink 引用自动同名），tlink `@rsp` 链接（rsp 绕过 DOS 127 字符命令行上限）。

### 2.2 sdk/toolchains/tc201/models/small.toml

```toml
id = "small"
display_name = "Turbo C Small"
config_version = "2.0.0"
toolchain = "tc201"          # 必须与所在目录的 toolchain id 一致（§9.3）

[abi]
pointer_width = 16             # small：数据近指针
return_instruction = "ret"     # 近返回（large/huge 是 retf）
extern_call_instruction = "call near"
stack_cleanup_unit = 2         # cdecl：调用方按 2 字节单位清栈
notes = "近代码近数据；DS 已由 c0s 指向 DGROUP，勿改 DS/SS；cdecl 调用方清栈"

[template]
path = "toolchains/tc201/small/template/asm_main.asm"
model_marker = "MODEL: SMALL"  # 构建时校验模板头部，篡改即 CFG-009

[assets]
# sdk-root 相对路径，以 {dos_sdk_path} 引用表达（装载期烘成 DOS 视角）
start_obj   = "{dos_sdk_path}/tools/tc201/lib/c0s.obj"
runtime_lib = "{dos_sdk_path}/tools/tc201/lib/cs.lib"
# 哈希取决于你手上的 TC 发行版字节，拷入真实库后自己生成：
#   hashes = { start_obj = "sha256:...", runtime_lib = "sha256:..." }

[phase_overrides]
# model 级特化：c_flags 是 model 唯一的差异维度（-ms）
c_flags = "-ms"
```

`[phase_overrides]` 现在只放**标量定义**（如 c_flags）——phase 命令的组装全在 toolchain 的 [phases]/[defines] 里，model 只注入差异值。

### 2.3 C 启动桩：build 时现编（鸡生蛋已解）

TLINK 需要 `main.obj`：一个小 main.c 编译产物，唯一职责是调你的 asm_main：

```c
/* main.c — 契约 §8.1 固定形状，禁止写业务 */
extern void asm_main(void);
int main(void) { asm_main(); return 0; }
```

init 会把它复制进项目；compile phase 的 `{c_cmd} {#c_sources}` 每次 build 在 DOSBox 里跑 `tcc -ms -c -nbuild main.c` 现编。桩保证 printf 的运行环境（DS 指向 DGROUP、栈已建好）在你汇编代码运行前就绪。

### 2.4 资产哈希（可选防篡改）

拷入真实库文件后可生成 sha256 加进 model 的 `[assets].hashes`：

```bash
<venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\tools\tc201\lib\c0s.obj'))"
```

无 hashes 表时只查存在性；有 hashes 表时文件被换/改立即报 `CRODEV-ASSET-002`。

## 3. 创建项目并首次构建

```bash
cd D:\dev                       # DOS 侧路径策略：ASCII、无空格（[path.dos]，违者 PATH-002）

<venv-python> crodev.py list-toolchains                       # 默认 <crodev.py 目录>/sdk
<venv-python> crodev.py list-models --toolchain tc201

<venv-python> crodev.py init hello --toolchain tc201 --model small
cd hello
```

init 做了什么：解析 kit 配置→**播种新布局** crodev.toml（[tools] 表原样、[build.defines] 含 kit 的定义、[build.phases] 种子、[sources] 引用 {entry}/{main}）→复制模板为 asm_main.asm→复制 main.c 桩→建 .crodev/{backups,migrations}/。build/、out/ 不预建（build 时按需创建）。**播种后 crodev.toml 是你的**——想多源汇编就往 [sources].asm_sources 加文件，想改链接命令就改 [build.phases].link。

先跑体检，再构建：

```bash
<venv-python> ..\crodev.py verify       # 空输出 = 健康
<venv-python> ..\crodev.py build
```

骨架的 asm_main 只有一条 `ret`，所以这一步验证的全是基础设施：NASM 路径、DOSBox 启动、tcc 编译、TLINK 响应文件、哨兵回写。成功标志是 `out\app.exe` 存在。运行它：

```bash
<venv-python> ..\crodev.py run          # build + [build.phases].run（默认 dosbox -c {output}）
```

**看看一切展开后的样子**：

```bash
<venv-python> ..\crodev.py resolve      # 打印全定稿的 crodev.toml；> resolved.toml 可替换原文件
```

## 4. 写 Hello World

编辑 `hello\asm_main.asm`：

```nasm
; MODEL: SMALL                          ; model_marker，勿动
bits 16

extern _printf                          ; 坑①：TC 的 C 符号带下划线
global _asm_main

section _TEXT class=CODE
_asm_main:
    mov  ax, msg                        ; small 模型：_DATA 在 DGROUP，近地址即达
    push ax                             ; cdecl：参数从右往左压栈（坑②前半）
    call near _printf
    add  sp, 2                          ; 坑②：cdecl 由调用方清栈，1 个近指针 = 2 字节
    ret                                 ; 近返回（契约 §8.3：只允许 ret/retf）

section _DATA class=DATA
msg db "Hello, World!", 13, 10, 0       ; printf 用 NUL（0）结尾
```

三个坑的完整版：

| 坑 | 症状 | 根因 |
|----|------|------|
| ① 符号下划线 | TLINK 报 `unresolved external _printf` 或链接到错误符号 | TC 给所有 C 符号加 `_`；NASM 侧 extern/call 必须写 `_printf` |
| ② cdecl 清栈 | 程序打印后崩溃/行为诡异 | TC 是 cdecl：参数压栈后由**调用方** `add sp, N` 清栈；N = 参数字节数（近指针 2、远指针 4、int 2） |
| ③ DS/DGROUP | 打印乱码或挂死 | printf 期望 DS 已指向 DGROUP（c0s 启动码已设好）；你的汇编**不得**改 DS/SS（契约 §8.3），字符串放 `_DATA`（并入 DGROUP）即可用近地址访问 |

## 5. 多源扩展（装载期求值的威力）

往项目 crodev.toml 的 [sources] 加文件即可，占位符自动展开：

```toml
[sources]
asm_sources = ["{entry}", "liba.asm", "libb.asm"]
c_sources   = ["{main}", "f1.c", "f2.c"]
extra_libs  = []                              # 额外库（链接时追加）
```

- `{#asm_sources}`（assemble）→ 每个源一条 nasm 命令（repeat 装载期展开成命令列表）
- `{#c_sources}`（compile）→ tcc 命令行带上全部 C 源
- `asm_objects = "$BUILD({asm_sources},+,{obj_dir},/\.asm$/,.obj)"` → `build/entry.obj+build/liba.obj+build/libb.obj`（$BUILD：列表 → 前缀 → 正则换扩展名 → '+' 连接）
- `link_files = "{start_obj}+{asm_objects}+{c_objects},{output},,{runtime_lib}"` → 完整 rsp 内容

`$BUILD(LISTORSTRING, SEP, PREFIX, FIND, REPLACE)` 五参：第一个可以是列表或字符串；SEP 空串=直接拼接；PREFIX 视为目录自动补 `/`；FIND/REPLACE 是正则；后两个参数可省略。

## 6. 构建、排错、日常循环

```bash
<venv-python> ..\crodev.py build
<venv-python> ..\crodev.py run
<venv-python> ..\crodev.py clean      # 删 build/ 与 out/；绝不写 crodev.toml
```

**build 与 run 的分工**：build 的 DOS 命令走脚本（.bat：每条命令 `>> build.log` 捕获输出 + sentinel + `exit 0` 自动退出；DOS 只有单流重定向，无 `2>&1`）；`run <dos-tool>` 直连（命令直接作为 dosbox `-c` 参数，无脚本、无 sentinel、**无 timeout**——想跑多久都行）。`write_file`/`cmder_ctrl` 是 builder 内建，不进脚本。判定启动者的依据是命令的**第一个 token**（工具引用，展开后反查 [tools.X]）。

**失败时 dosforge 会自动打印 build/build.log 的内容**（契约 §12），先读它。常见错误速查：

| 错误码 | 含义 | 排查方向 |
|--------|------|----------|
| CRODEV-PATH-001/002 | host/DOS 路径策略违规 | 项目挪到 `D:\dev` 这类纯路径下 |
| CRODEV-CFG-003 | [build.phases] 缺失/为空 | 保留播种的 phases |
| CRODEV-CFG-005 | toolchain/model 不存在 | 检查 kit 目录名与 --toolchain/--model 拼写 |
| CRODEV-CFG-008 | 占位符未定义 | 在 [tools]/[build.defines]/[sources] 补定义，或修正 phase |
| CRODEV-CFG-009 | 模板头部 model_marker 缺失/不匹配 | 恢复 `; MODEL: SMALL` 首行 |
| CRODEV-CFG-011 | init 目标已是项目 | 换目录或先删 crodev.toml |
| CRODEV-ASSET-001/002 | 资产缺失/哈希不匹配 | 按 sdk/README.md 放入文件；恢复或重算哈希 |
| CRODEV-BUILD-005 | 声明的工具可执行文件缺失 | 按提示路径放入工具，或修 [tools.X].path |
| CRODEV-BUILD-007 | cmder daemon 超时 | daemon 没起或命令卡死（如无人的 pause）；调 [build].timeout_seconds |
| CRODEV-BUILD-009 | DOS 侧命令 exit code ≠ 0 | build.log/cmder.log 里有原文（unresolved external 等） |
| CRODEV-DOSBOX-001/002 | DOSBox 超时强杀/可执行缺失 | 看 build.log；调 [build].timeout_seconds |

日志位置：Windows 侧 stderr；DOS 侧固定追加到 `build/build.log`。

**改配置**：crodev.toml 是你的，直接编辑。`dosforge set <key> <value>` 仍可用于脚本化改白名单字段（build.*/hooks.*，写前自动备份）。[toolchain]/[model] 的 id 变更走 migrate 命令。

## 7. cmder daemon：DOS 里的命令执行器

cmder 是一个 DOS 常驻 daemon（sdk/tools/cmder/CMDER.EXE）：builder 通过文件 IPC 驱动它执行任意 DOS 命令。toolchain 定义（sdk/toolchains/cmder/）播种三段式 phases：

```toml
[build.phases]
dos_start   = [["dosbox", "-c", "{cmder}", "-c", "exit"]]   # daemon 常驻，box 不退
dos_execute = [["cmder_ctrl", "execute", "{cmd}"], ...]     # 逐命令
dos_exit    = [["cmder_ctrl", "exit"]]                      # 关 daemon → box 退出
```

- `cmder_ctrl execute <cmd>`：重定向到 cmder/output.txt，流式回传 + exit code 判定（BUILD-009）
- `cmder_ctrl send <cmd>`：`.` 前缀进 input.txt，daemon 裸 `system()` 执行，输出在 DOS 控制台（适合 echo/pause 这类交互提示）
- `cmder_ctrl status` / `exit`：查询状态 / 优雅关闭

多行命令用 `\n` 或 `\\n` 分隔（两种写法都接受，装载期归一）；`write_file` 选项独立可组合：`--dos`/`--unix`（换行）+ `--ansi`/`--utf8`（编码）+ `--verbose`（打印 dos 视角路径）。write_file 的每个内容 token 写一行；token 内的 `\n`（真换行与字面反斜杠-n 两种形态）也会拆行——`{link_files}` 一类的多行字符串单 token 即可。`[tools.X]` 加 `file = false` 声明 path 不是二进制（如 DOS shell 片段 `set PATH=...`），跳过存在性 precheck。

参考项目：`utils/cmder/`（cmder 自举——用 daemon 编译 daemon 自己）。

## 8. 哨兵协议速查（§6.4，理解排错用）

DOS 侧脚本由 dosforge 生成并保证：开头删三个哨兵→所有输出追加 build.log→成功写 build.ok+exitcode 0→失败写 build.err+非 0→结尾 exit。Windows 侧判定：

| build.ok | build.err | 判定 |
|----------|-----------|------|
| 有 | 无 | 成功 |
| 无 | 有 | 失败（打印 build.log） |
| 无 | 无 | 失败"脚本未完成（超时/崩溃）" |
| 有 | 有 | 失败"哨兵冲突（脚本逻辑错误）" |

所以"DOSBox 闪退但没报错"= 第三行，去读 build.log。

## 9. 命令速查

```
dosforge [--json] init <dir> --toolchain <id> --model <id> --kit-root <path>
dosforge [--json] build | clean | verify                （项目目录内执行）
dosforge [--json] run                                   （build + run phase）
dosforge [--json] run <tool> [args...]                  （工具启动器：dos 工具 direct argv 直连，无 timeout）
dosforge [--json] run phase:<name>                      （运行单个 phase）
dosforge [--dryrun] run ...                             （干跑：打印最终 argv/脚本，不执行）
dosforge [--json] resolve                               （输出全定稿 crodev.toml）
dosforge [--json] export <file>                         （导出全定稿配置为新 toml + schema 校验）
dosforge [--json] list-toolchains --kit-root <path>
dosforge [--json] list-models --toolchain <id> --kit-root <path>
dosforge [--json] upgrade-model-config                  （刷新 [tools]/[model] 资产字段）
dosforge [--json] migrate-model --to <id> --kit-root <path>
dosforge [--json] migrate-toolchain --to <id> --kit-root <path>
dosforge [--json] set <key> <value>                     （白名单：build.*/hooks.*）
```

`--json` 输出机器可读文档（`{"ok": true/false, ...}`，错误含 code/message/hint，用户绝对路径不外泄），适合编辑器任务集成。

## 10. 本例之外的提醒

- **别改 DS/SS**、**ret/retf 与模型匹配**、**cdecl 清栈**——这三条是所有 TC+NASM 混编问题的 90%。
- 想用更多 C 库函数（puts、scanf…）：同样 `extern _<name>`，cdecl 传参清栈即可；参数个数变化时清栈字节数跟着变。
- 想让 main 拿到返回值：契约 §8.3 规定 asm_main 用 ret 返回控制权，不承担返回值协议——需要返回值时写进约定内存位置，属于新需求（加 ADR）。
- kit 是分发物：拷给同事 = 整个工具链环境拷走；项目里只有 crodev.toml + 你的源码。
- kit 配置变动后项目**不受影响**（播种是原样快照）；想吸收 kit 的新定义跑 `upgrade-model-config`（只刷新 [tools]/[model] 的 kit 来源字段，你的 [build.phases]/[sources] 不动）。
