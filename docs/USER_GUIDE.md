# crodev 使用指南 —— 以“NASM Hello World 链接 Turbo C 库 printf”为例

本指南以一个真实任务为主线，完整走一遍 crodev 的日常工作流：在 Windows 上写 NASM 汇编，在 DOSBox-X 里用 TLINK 链接 Turbo C 的运行库，调用 `printf` 打印 "Hello, World!"。

> 架构决策与术语见《软件架构.md》；本指南只讲“怎么做”。
> 命令统一用 `<venv-python> crodev.py ...` 形式（`<venv-python>` = `.venv\Scripts\python.exe`，下同）。

---

## 0. SDK 的默认位置

crodev 的 SDK（toolchain/model 定义、模板、工具）默认放在 **crodev.py 所在目录的 sdk/ 子目录**。项目 crodev.toml 没有 `kit_root` 键、命令没给 `--kit-root` 时，一切 kit 查找都落到这里。位置不合适时仍可：init 时 `--kit-root <path>` 显式指定，或在 crodev.toml 顶层写 `kit_root = "..."`（显式指定永远优先）。

仓库自带的 sdk/ 已含三套 toolchain 定义（turbo-c: small/large、openwatcom: small/flat、masm: small）与全部模板文本资产；二进制运行库（c0s.obj/cs.lib 等）与工具可执行文件按 sdk/README.md 的说明放入即可。

## 0.1 前置条件（用户自备，契约 §1.2）

| 工具 | 用途 | 是否需要 DOS 环境 |
|------|------|------------------|
| Python 3.10+ | 运行 crodev | 否 |
| NASM | 汇编 `-f obj`（OMF 格式） | **否**（ADR-001：汇编器 Windows 原生运行） |
| Turbo C 2.01 | TLINK、c0s.obj、cs.lib、以及一次性编译 C 桩 | 是（TLINK 是 16 位 DOS 程序） |
| DOSBox-X | 运行 TLINK 与产物 | 是 |

**Small 模型需要的三个 TC 资产**（本指南全程用 small，最简单）：

- `c0s.obj` — C 启动码（初始化 DS/SS/栈，然后 call main）
- `cs.lib` — small 模型运行库（printf 所在）
- `main_s.obj` — **C 启动桩**（见 §2.3，需要你自己编一次）

## 1. 心智模型：三层配置与两条执行路径

```
crodev-kit/（SDK，你搭一次）—— sdk/ 下只有 toolchains/（定义、模板）和 tools/（自有资产）
  sdk/toolchains/turbo-c/toolchain.toml        ← 工具路径 + 默认 phases
  sdk/toolchains/turbo-c/models/small.toml     ← ABI + 资产路径 + 覆盖
  sdk/toolchains/turbo-c/small/template/asm_main.asm  ← 项目模板（含 MODEL 标记）
  sdk/tools/turbo-c/lib/*                      ← c0s.obj / main_s.obj / cs.lib（不分 model）
  sdk/tools/nasm/nasm.exe, sdk/tools/dosbox-x/dosbox-x.exe

myproj/（init 生成）
  crodev.toml       ← init 把上面两层“合并固化”进项目（含 sha256 哈希）
  asm_main.asm      ← 模板复制
  build/            ← asm_main.obj + build.log + 哨兵文件
  out/app.exe       ← 产物
```

执行路径由固化 phases 决定（ADR-001）：**assemble 在 Windows 原生跑 NASM；link 在 DOSBox-X 里跑 TLINK**。DOS 侧脚本是 Python 生成的，成败只看哨兵文件（build.ok / build.err），绝不看 DOSBox 退出码（ADR-003）。

## 2. 搭建 crodev-kit（一次性工作，本文核心）

### 2.1 目录

```
crodev-kit/
├── sdk/toolchains/turbo-c/toolchain.toml
├── sdk/toolchains/turbo-c/models/small.toml
├── sdk/turbo-c/small/lib/{c0s.obj, main_s.obj, cs.lib}
├── sdk/turbo-c/small/template/asm_main.asm
└── tools/{nasm.exe, dosbox-x/dosbox-x.exe}
```

### 2.2 sdk/toolchains/turbo-c/toolchain.toml

```toml
id = "turbo-c"
display_name = "Turbo C 2.01"
config_version = "1.0.0"

[phases]
order = ["assemble", "link"]

[phases.assemble]
tool = "nasm"
args = ["-f", "obj", "{entry}", "-o", "{obj}"]

[phases.link]
tool = "dosbox"        # DOS 侧：由 crodev 生成脚本交给 DOSBox-X
args = []

[tools]
nasm   = "tools/nasm.exe"
dosbox = "tools/dosbox-x/dosbox-x.exe"
# tlink 不在 [tools] 里——它是 DOS 侧路径，写在 small.toml 的 link 命令里

[model_discovery]
models_dir = "sdk/toolchains/turbo-c/models"
```

要点：`tool = "dosbox"` 是执行分派开关——crodev 看到 link 阶段的工具名是 dosbox，就把该阶段整段丢进 DOSBox-X 脚本（builder.py `_run_phase` 的 is_dos 判断）。`{entry}`/`{obj}` 等占位符来自项目 crodev.toml 的 `[build]` 表（§7.3）。

### 2.3 先编 C 启动桩 main_s.obj（一次性鸡生蛋问题）

TLINK 需要 `main.obj`：一个小 main.c 编译产物，唯一的职责是调你的 asm_main。用 TC 自带的 tcc 在 DOSBox 里编一次，从此进 kit、被哈希锁定、所有 small 项目复用：

```c
/* main.c — 契约 §8.1 固定形状，禁止写业务 */
extern void asm_main(void);
int main(void) { asm_main(); return 0; }
```

在 DOSBox-X 中（假设 TC 挂在 D: 盘）：

```
d:
tc\tcc -ms -c main.c        # -ms = small 模型，-c 只编译
```

得到 `main.obj`，改名 `main_s.obj` 放进 `sdk/tools/turbo-c/lib/`（工具自有资产，同工具链各 model 共享）。这个桩保证：printf 的运行环境（DS 指向 DGROUP、栈已建好）在你汇编代码运行前就绪。

### 2.4 sdk/toolchains/turbo-c/models/small.toml

```toml
id = "small"
display_name = "Turbo C Small"
config_version = "1.0.0"
toolchain = "turbo-c"          # 必须与所在目录的 toolchain id 一致（§9.3）

[abi]
pointer_width = 16             # small：数据近指针
return_instruction = "ret"     # 近返回（large/huge 是 retf）
extern_call_instruction = "call near"
stack_cleanup_unit = 2         # cdecl：调用方按 2 字节单位清栈
notes = "近代码近数据；DS 已由 c0s 指向 DGROUP，勿改 DS/SS"

[template]
path = "sdk/turbo-c/small/template/asm_main.asm"
model_marker = "MODEL: SMALL"  # 构建时校验模板头部，篡改即 CFG-009

[assets]
start_obj   = "sdk/turbo-c/small/lib/c0s.obj"
main_obj    = "sdk/turbo-c/small/lib/main_s.obj"
runtime_lib = "sdk/turbo-c/small/lib/cs.lib"
# 哈希用 crodev 自己算，见 §3 第 3 步

[phase_overrides.link]
tool = "dosbox"
args = ["-c", "tlink {start_obj}+{main_obj}+{obj},{output},{map}, {runtime_lib}"]
```

链接命令解读（TLINK 语法 `obj列表, exe, map, 库`）：

- `c0s.obj` 必须排在第一位（它是真正入口）
- `+{main_obj}+{obj}` 你的桩和汇编目标
- `{output}`/`{map}` 来自项目 [build] 表
- `cs.lib` 提供 printf 的实现

### 2.5 模板 sdk/turbo-c/small/template/asm_main.asm

```nasm
; MODEL: SMALL
; crodev small-model skeleton. DS -> DGROUP is already set by c0s.
bits 16

extern _printf                 ; TC 给 C 符号加下划线前缀
global _asm_main

section _TEXT class=CODE
_asm_main:
    ret                        ; 骨架：先保证链接运行通路，再填内容

section _DATA class=DATA
msg db 0
```

`MODEL: SMALL` 这行不是注释装饰——它是 model_marker，每次 build 都会校验模板头部，被改掉就报 `CRODEV-CFG-009`（防呆：模板与固化模型不一致时拒绝构建）。

### 2.6 资产哈希

model.toml 的 `[assets]` 表约定每个资产对应一个 sha256 哈希（§9.3，`hashes = { start_obj = "sha256:..." }`）。可以用 crodev 算：

```bash
<venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\tools\turbo-c\lib\c0s.obj'))"
```

把三个哈希填进 `hashes` 表。此后每次 build 都会重新校验：文件被换/被改立即报 `CRODEV-ASSET-002`——这是契约的防篡改设计。TC 本体的 obj/lib 不要动；若真要换库，跑 `upgrade-model-config` 重算哈希（见 §6）。

## 3. 创建项目并首次构建

```bash
cd D:\dev                       # 路径要求：ASCII、无空格（§4.2 [path] 策略，违者 PATH-001）

<venv-python> crodev.py list-toolchains                       # 默认 <crodev.py 目录>/sdk
<venv-python> crodev.py list-models --toolchain turbo-c

<venv-python> crodev.py init hello --toolchain turbo-c --model small   # SDK 用默认位置
cd hello
```

init 做了什么：解析两层 kit 配置→合并→把**可执行命令数组**（工具别名已展开成实际路径）连同 sha256 哈希固化进 crodev.toml→复制模板为 asm_main.asm→建 build/、out/、.crodev/{backups,migrations}/。之后 kit 配置再变动，项目不受影响，直到你显式 `upgrade-model-config`。

先跑体检：

```bash
<venv-python> crodev.py verify          # 输出问题列表；空 = 健康
```

然后第一次构建（强烈建议按这个顺序隔离故障）：

```bash
<venv-python> crodev.py build
```

骨架的 asm_main 只有一条 `ret`，所以这一步验证的全是基础设施：NASM 路径、DOSBox 启动、TLINK 命令行、哨兵回写。成功标志是 `out\app.exe` 存在。运行它：

```bash
<venv-python> crodev.py run             # build + DOSBox 里执行 out/app.exe（无 run phase 时同 build）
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
    push ds                             ; TC 的 printf(%s) 需要调用方保证
    pop  ds                             ;   DS 可用——c0s 已设好，此二行可省，
                                        ;   写出来是自我提醒：DS 归 c0s 管（坑③）
    mov  ax, msg                        ; small 模型：_DATA 在 DGROUP，近地址即达
    push ax                             ; cdecl：参数从右往左压栈（坑②前半）
    call near _printf
    add  sp, 2                          ; 坑②：cdecl 由调用方清栈，1 个近指针 = 2 字节
    ret                                 ; 近返回（契约 §8.3：只允许 ret/retf）

section _DATA class=DATA
msg db "Hello, World!", 13, 10, "$"     ; 若换 int 21h/09h 则用 '$' 结尾；printf 用 0 结尾
```

注意字符串结尾：printf 要 **NUL（0）** 结尾，上面的 `"$"` 是给 int 21h 备忘的——用 printf 就改成 `db "Hello, World!", 13, 10, 0`。

三个坑的完整版：

| 坑 | 症状 | 根因 |
|----|------|------|
| ① 符号下划线 | TLINK 报 `unresolved external _printf` 或链接到错误符号 | TC 给所有 C 符号加 `_`；NASM 侧 extern/call 必须写 `_printf` |
| ② cdecl 清栈 | 程序打印后崩溃/行为诡异 | TC 是 cdecl：参数压栈后由**调用方** `add sp, N` 清栈；N = 参数字节数（近指针 2、远指针 4、int 2） |
| ③ DS/DGROUP | 打印乱码或挂死 | printf 期望 DS 已指向 DGROUP（c0s 启动码已设好）；你的汇编**不得**改 DS/SS（契约 §8.3），字符串放 `_DATA`（并入 DGROUP）即可用近地址访问 |

## 5. 构建、排错、日常循环

```bash
<venv-python> crodev.py build
<venv-python> crodev.py run
<venv-python> crodev.py clean      # 删 build/ 与 out/；绝不写 crodev.toml
```

**失败时 crodev 会自动打印 build/build.log 的内容**（契约 §12），先读它。常见错误速查：

| 错误码 | 含义 | 排查方向 |
|--------|------|----------|
| CRODEV-PATH-001 | 路径含空格/非 ASCII | 项目挪到 `D:\dev` 这类纯路径下 |
| CRODEV-CFG-005 | toolchain/model 不存在 | 检查 kit 目录名与 --toolchain/--model 拼写 |
| CRODEV-CFG-006 | model.toml 的 toolchain 字段与目录不符 | 保持 `toolchain = "turbo-c"` 与目录一致 |
| CRODEV-CFG-007 | 固化 phases 与 kit 当前配置漂移 | 跑 `upgrade-model-config` |
| CRODEV-CFG-009 | 模板头部 model_marker 缺失/不匹配 | 恢复 `; MODEL: SMALL` 首行 |
| CRODEV-ASSET-001/002 | 资产缺失/哈希不匹配 | 文件被动了；恢复或 upgrade-model-config |
| CRODEV-DOSBOX-001 | DOSBox 超时被强杀 | 看 build.log；调 [build].timeout_seconds（`crodev set build.timeout_seconds 120`） |
| CRODEV-BUILD-00x | DOS 侧命令失败 | build.log 里有 TLINK 的报错原文（unresolved external 等） |

日志位置：Windows 侧 stderr；DOS 侧固定追加到 `build/build.log`。

**改配置的两条路**：`crodev set <key> <value>`（仅 build.*/hooks.* 白名单字段，写前自动备份到 .crodev/backups/，写后 Schema 校验，失败回滚）；`[toolchain]/[model]` 的 id 与冻结字段**不允许 set**，必须走 migrate 命令。

## 6. 配置升级与迁移

- kit 的 toolchain.toml/model.toml 被修改后（如换库、调 tlink 参数），项目仍锁在旧哈希上——构建会报漂移。执行 `crodev upgrade-model-config` 重新展开固化字段并刷新哈希。注意：它按**当前 kit 配置**重写，你手工在项目 crodev.toml 里做的临时改动会被覆盖（这正是设计意图：kit 是源，项目是快照）。
- 换内存模型（small→large）：

  ```bash
  <venv-python> crodev.py migrate-model --to large          # kit_root 从项目快照取
  ```

  它会：备份→生成 **ABI 差异清单**（ret→retf、指针 16→32、栈清理单位变化）→用 large 模板覆盖 asm_main.asm（你的旧代码存为 **asm_main.asm.old**）→更新 crodev.toml→写迁移记录到 .crodev/migrations/。**汇编源码不会被自动转换**（§15 诚实迁移）：large 下字符串是远指针，`mov ax, msg` 要改成加载段:偏移、`push` 两次、printf 调用变 `call far _printf`、返回改 `retf`——清单会提醒这些点，移植靠你，冒烟 build 通过才算完成。
- 换工具链（turbo-c→openwatcom）：`crodev migrate-toolchain`，协议相同；要求目标 toolchain 存在同 id 的 model，否则报 MIGRATE-002。

## 7. 哨兵协议速查（§6.4，理解排错用）

DOS 侧脚本由 crodev 生成并保证：开头删三个哨兵→所有输出追加 build.log→成功写 build.ok+exitcode 0→失败写 build.err+非 0→结尾 exit。Windows 侧判定：

| build.ok | build.err | 判定 |
|----------|-----------|------|
| 有 | 无 | 成功 |
| 无 | 有 | 失败（打印 build.log） |
| 无 | 无 | 失败“脚本未完成（超时/崩溃）” |
| 有 | 有 | 失败“哨兵冲突（脚本逻辑错误）” |

所以“DOSBox 闪退但没报错”= 第三行，去读 build.log。

## 8. 命令速查

```
crodev [--json] init <dir> --toolchain <id> --model <id> --kit-root <path>
crodev [--json] build | run | clean | verify          （项目目录内执行）
crodev [--json] list-toolchains --kit-root <path>
crodev [--json] list-models --toolchain <id> --kit-root <path>
crodev [--json] upgrade-model-config
crodev [--json] migrate-model --to <id> --kit-root <path>
crodev [--json] migrate-toolchain --to <id> --kit-root <path>
crodev [--json] set <key> <value>                     （白名单：build.*/hooks.*）
```

`--json` 输出机器可读文档（`{"ok": true/false, ...}`，错误含 code/message/hint，用户绝对路径不外泄），适合编辑器任务集成。

## 9. 本例之外的提醒

- **别改 DS/SS**、**ret/retf 与模型匹配**、**cdecl 清栈**——这三条是所有 TC+NASM 混编问题的 90%。
- 想用更多 C 库函数（puts、scanf…）：同样 `extern _<name>`，cdecl 传参清栈即可；参数个数变化时清栈字节数跟着变。
- 想让 main 拿到返回值：契约 §8.3 规定 asm_main 用 ret 返回控制权，不承担返回值协议——需要返回值时写进约定内存位置，属于新需求（加 ADR）。
- kit 是分发物：拷给同事 = 整个工具链环境拷走；项目里只有 crodev.toml 快照 + 你的 asm。
