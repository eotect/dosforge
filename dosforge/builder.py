"""Build execution (contract §10.1 + §11 + §12).

This module runs the build phases, writes sentinels, invokes DOSBox,
and judges success/failure by sentinel files only (never by exit code).
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from dosforge.config import load_model, load_toolchain, merge_configs, resolve_sdk_dir
from dosforge.errors import CrodevError
from dosforge.pathpolicy import check_path_policy
from dosforge.sentinel import SentinelSet, judge_sentinels
from dosforge.template import check_model_marker

# §7.3 placeholder sources
def _nested(data: dict, table: str, sub: str) -> dict:
    """TOML dotted table headers ([model.phases]) parse as nested dicts."""
    return data.get(table, {}).get(sub, {})


def expand_sources(sources: dict, obj_dir: str = "build") -> dict[str, list[str]]:
    """Expand crodev.toml [sources] lists into renderable lists (user
    scenario: N asm + M C files + K libs, growing over time).

    Convention: each source <dir>/<stem>.<ext> produces a derived object at
    <obj_dir>/<stem>.obj (asm -> asm_objs, c -> c_objs). Other lists pass
    through unchanged. All values stay config-driven (contract §15).
    """
    out: dict[str, list[str]] = {}
    for name, files in (sources or {}).items():
        if not isinstance(files, list):
            out[name] = files
            continue
        out[name] = [str(f) for f in files]
    # derived object lists ALWAYS exist (empty when no sources) so phase
    # commands referencing them render cleanly; forward slashes keep the
    # values identical across freezing and DOS-path conversion
    for list_name, objs_name in (("asm_sources", "asm_objs"),
                                 ("c_sources", "c_objs")):
        out[objs_name] = [f"{obj_dir}/{Path(f).stem}.obj"
                          for f in out.get(list_name, [])]
    return out


def expand_defines(defines: dict, file: str = "crodev.toml",
                   random_cache: dict | None = None) -> dict:
    """Expand ALL definition tables at LOAD TIME (user directive:
    everything — {name}/{+name}/{#name}/{xxx}/$BUILD/$DOSPATH —
    resolves here, in file order, one pass; results are final).
    Delegates to phase.expand_defines; phases evaluate separately with
    the same engine."""
    from dosforge.phase import expand_defines as _expand
    return _expand(defines, file=file, random_cache=random_cache)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _resolve_sdk_base(kit_root: Path) -> Path:
    """Locate the sdk/ directory under kit_root (handles both layouts)."""
    sdk = kit_root / "sdk"
    if sdk.is_dir():
        return sdk
    if (kit_root / "toolchains").is_dir():
        return kit_root
    return sdk


def _resolve_tool_path(root: Path, sdk_dir: Path, tool_path: str) -> Path:
    """Resolve one [tools] entry. sdk/README.md: tool paths are
    sdk-root-relative ("tools/nasm/nasm.exe"); also accepts project-root
    relative (legacy kits) and absolute paths. Returns the FIRST existing
    candidate, else the sdk-root candidate so error messages point at the
    canonical location."""
    p = Path(tool_path)
    if p.is_absolute():
        return p
    candidates = [sdk_dir / p, root / p]
    # barename (no extension) also tries the .exe form: phases may name
    # tools without an extension ("nasm", "dosbox") and Windows binaries
    # carry .exe in the sdk tree
    if p.suffix == "":
        candidates += [sdk_dir / (p.name + ".exe"), root / (p.name + ".exe")]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


TOOL_OPTION_KEYS = {"dosbox_args"}  # [tools] options, not executables
BUILTIN_TOOL_VALUE = "internal"  # tool handled by the builder itself
# builder-builtin tool names: always available in phases, no [tools.X]
# declaration required (the builder IS their implementation)
BUILTIN_TOOLS = {"write_file", "cmder_ctrl"}


def _check_tools_available(root: Path, sdk_dir: Path, tools: dict) -> None:
    """§11/§12 precheck: every declared tool must exist BEFORE any phase
    runs. A missing executable otherwise surfaces as a bare OS error
    ("系统找不到指定的文件") that tells the user nothing (contract §12:
    errors must name the file and suggest an action)."""
    missing = []
    for name, tool_path in tools.items():
        if not isinstance(tool_path, str) or not tool_path:
            continue
        if name in TOOL_OPTION_KEYS:
            continue  # option strings, not executables
        if tool_path == BUILTIN_TOOL_VALUE:
            continue  # builder-builtin tool, nothing to resolve on disk
        resolved = _resolve_tool_path(root, sdk_dir, tool_path)
        if not resolved.exists():
            missing.append((name, tool_path, resolved))
    if missing:
        lines = [f"  {n}: {tp}  (expected at {r})" for n, tp, r in missing]
        first = missing[0][2]
        raise CrodevError(
            "BUILD", 5,
            "missing tool executable(s) declared in [toolchain.tools]:\n" + "\n".join(lines),
            file=str(first),
            hint="copy the tool binary to the expected sdk/tools/ location "
                 "(see sdk/README.md), or fix the path in the toolchain's "
                 "toolchain.toml [tools] table and run 'crodev upgrade-model-config'",
        )


def _cmder_ipc(op: str, arg: str, ipc_dir: Path, timeout: float) -> None:
    """Builtin cmder daemon control (tool value "internal", §4.3 config
    replaces the external cmder_ctrl.bat): drive the daemon through its
    file-based IPC (cmder/input.txt -> cmder/output.txt, state machine
    idle/busy/exit). op: execute|status|exit."""
    ipc_dir.mkdir(parents=True, exist_ok=True)
    input_f = ipc_dir / "input.txt"
    output_f = ipc_dir / "output.txt"
    state_f = ipc_dir / "state.txt"
    deadline = time.monotonic() + timeout

    if op == "execute":
        if not arg:
            raise CrodevError("BUILD", 6,
                              "cmder execute: empty command",
                              hint="the phase's third argv element is the DOS command to run")
        # DOS command line limit is 127 chars; cmder's system() adds
        # " > output" on top. Long commands (tlink object lists) get
        # TRUNCATED -> silent failure. Standard TLINK/LINK remedy:
        # response file. Split "<tool> <args>" at the first space, write
        # args to a rsp file (build/ = c:\build in DOS), pass "<tool> @rsp".
        if len(arg) > 100 and " " in arg:
            tool, _, args_part = arg.partition(" ")
            rsp_name = f"cmder_{abs(hash(arg)) % 10000}.rsp"
            rsp_dos = f"c:\\build\\{rsp_name}"
            rsp_host = ipc_dir.parent / "build" / rsp_name
            try:
                rsp_host.parent.mkdir(parents=True, exist_ok=True)
                rsp_host.write_text(args_part + "\r\n", encoding="ascii",
                                    errors="replace")
            except OSError:
                pass  # fall through with the original long command
            else:
                arg = f"{tool} @{rsp_dos}"
        def read_state() -> str:
            return state_f.read_text(encoding="utf-8",
                                      errors="replace").strip() \
                if state_f.exists() else ""

        def append_log(text: str) -> None:
            log = ipc_dir.parent / "build" / "cmder.log"
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8", errors="replace") as f:
                    f.write(text)
            except OSError:
                pass

        # 1. arm: clear output, write the command; the daemon flips
        #    state.txt idle -> busy when it picks the command up
        output_f.write_text("", encoding="utf-8")
        # multi-line commands (user directive): one DOS-format line per
        # command — CRLF line endings (DOS fgets wants them)
        input_f.write_text(arg.replace("\n", "\r\n") + "\r\n",
                           encoding="utf-8")

        # 2. wait for state -> busy (daemon accepted the command).
        # RACE NOTE: an INSTANT command (echo) can flip busy->idle
        # between two polls — if output already carries a fresh
        # exitcode marker, the command COMPLETED during the gap; accept
        # it instead of failing.
        saw_busy = False
        while time.monotonic() < deadline:
            if read_state() == "busy":
                saw_busy = True
                break
            out_now = (output_f.read_text(encoding="utf-8",
                                           errors="replace")
                       if output_f.exists() else "")
            if "[cmder] exitcode:" in out_now:
                break  # already executed (fast path)
            time.sleep(0.1)
        else:
            raise CrodevError(
                "BUILD", 7,
                f"cmder execute timed out after {timeout}s waiting for the "
                f"daemon to accept the command (state never left idle): {arg!r}",
                file=str(state_f),
                hint="check the daemon is running (dos_prepare phase) or raise [build].timeout_seconds")

        # 3. stream output.txt to the user + cmder.log while busy
        printed = 0
        while time.monotonic() < deadline:
            if output_f.exists():
                content = output_f.read_text(encoding="utf-8",
                                             errors="replace")
                if len(content) > printed:
                    print(content[printed:], end="", flush=True)
                    append_log(content[printed:])
                    printed = len(content)
            if read_state() == "idle":
                break  # command finished
            time.sleep(0.2)
        else:
            raise CrodevError(
                "BUILD", 7,
                f"cmder execute timed out after {timeout}s while the daemon "
                f"was still busy: {arg!r}",
                file=str(state_f),
                hint="raise [build].timeout_seconds or check the DOS command for hangs")

        # 4. final read (the daemon writes output before flipping to idle)
        content = output_f.read_text(encoding="utf-8", errors="replace") \
            if output_f.exists() else ""
        if len(content) > printed:
            print(content[printed:], end="", flush=True)
            append_log(content[printed:])
        append_log(f"--- {arg}\n{content}\n")

        # 5. exitcode verdict (failures are never silent, §6.4)
        import re as _re
        m = _re.search(r"\[cmder\] exitcode:\s*(\d+)", content)
        if m and m.group(1) != "0":
            raise CrodevError(
                "BUILD", 9,
                f"cmder execute failed (DOS exit code {m.group(1)}): {arg}",
                file=str(ipc_dir.parent / "build" / "cmder.log"),
                hint="see the daemon output in cmder.log above")
        return  # execute completed

    if op == "send":
        # send (user directive): like execute but the daemon runs the
        # commands WITHOUT output redirection — output goes to the DOS
        # console (interactive: echo/pause etc.), not to output.txt.
        # Marker: each queued line is prefixed with "." which the daemon
        # strips and runs via bare system().
        if not arg:
            raise CrodevError("BUILD", 6,
                              "cmder send: empty command",
                              hint="the phase's third argv element is the DOS command to run")
        def read_state() -> str:
            return state_f.read_text(encoding="utf-8",
                                      errors="replace").strip() \
                if state_f.exists() else ""

        def append_log(text: str) -> None:
            log = ipc_dir.parent / "build" / "cmder.log"
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8", errors="replace") as f:
                    f.write(text)
            except OSError:
                pass

        output_f.write_text("", encoding="utf-8")
        input_f.write_text(arg.replace("\n", "\r\n") + "\r\n",
                           encoding="utf-8")
        while time.monotonic() < deadline:
            if read_state() == "busy":
                break
            time.sleep(0.1)
        else:
            raise CrodevError(
                "BUILD", 7,
                f"cmder send timed out after {timeout}s waiting for the "
                f"daemon to accept the command (state never left idle): {arg!r}",
                file=str(state_f),
                hint="check the daemon is running (dos_start phase) or raise [build].timeout_seconds")
        while time.monotonic() < deadline:
            if read_state() == "idle":
                break
            time.sleep(0.2)
        else:
            raise CrodevError(
                "BUILD", 7,
                f"cmder send timed out after {timeout}s while the daemon "
                f"was still busy: {arg!r}",
                file=str(state_f),
                hint="raise [build].timeout_seconds or check the DOS command for hangs")
        append_log(f"--- [send] {arg}\n")
        return  # send completed (no output.txt to verify)

    if op == "status":
        state = state_f.read_text(encoding="utf-8", errors="replace").strip() \
            if state_f.exists() else "(no state file)"
        print(f"[cmder] state: {state}", flush=True)
        return

    if op == "exit":
        input_f.write_text("exit\n", encoding="utf-8")
        while time.monotonic() < deadline:
            if state_f.exists() and state_f.read_text(
                    encoding="utf-8", errors="replace").strip() == "exit":
                print("[cmder] daemon exited", flush=True)
                return
            time.sleep(0.2)
        print("[cmder] exit sent (no state confirmation within timeout)",
              flush=True)
        return

    raise CrodevError("BUILD", 8,
                      f"unknown cmder operation {op!r}",
                      hint="supported operations: execute, status, exit")


def _phase_is_dos(cmd_list: list, tools: dict) -> bool:
    """True when the phase's first command launches the dosbox tool.
    Accepts the bare alias ("dosbox"), a {dosbox} placeholder and the
    concrete tool path."""
    dosbox = tools.get("dosbox")
    if not cmd_list or not dosbox:
        return False
    first_cmd = cmd_list[0]
    if not first_cmd:
        return False
    exe = str(first_cmd[0])
    if exe.strip().lower() == "dosbox":
        return True  # bare alias (user crodev.toml shorthand)
    if exe.startswith("{") and exe.rstrip("}").lstrip("{") == "dosbox":
        return True
    return Path(exe).name.lower() == Path(dosbox).name.lower()


def _split_args(cmdline: str) -> list[str]:
    """Split a command line respecting double quotes."""
    import shlex
    try:
        return shlex.split(cmdline, posix=False)
    except ValueError:
        return cmdline.split()



def _evaluate_phase_cmd(cmd, eval_map: dict, random_cache: dict) -> list:
    """Evaluate ONE phase command at load time (user directive: all
    expansion — {name}/{+name}/{#name}/{xxx}/$BUILD/$DOSPATH — happens
    here; render_command later does pure text substitution).

    Returns a list of TOKEN-LIST commands (a {#repeat} yields several).
    dosbox argv style (["dosbox", "-c", "<dos cmd>", ...]): evaluate PER
    TOKEN and keep the token shape — joining and re-splitting would
    shred the -c inner command (which contains spaces) into separate
    "commands".
    """
    from dosforge.phase import evaluate as _eval

    if isinstance(cmd, list) and any(t == "-c" for t in cmd):
        out: list[list] = [[]]
        for tok in cmd:
            ev = (_eval(tok, eval_map, random_cache)
                  if isinstance(tok, str) else tok)
            # a {#repeat} in a -c token fans out into several -c
            # arguments; the "-c" that introduced this token is ALREADY
            # in the list (do not duplicate it)
            if isinstance(ev, list):
                out[-1].pop()  # the pending "-c"
                for item in ev:
                    out[-1] += ["-c", str(item)]
            else:
                out[-1].append(ev)
        return out
    if isinstance(cmd, list):
        if any(isinstance(t, str) and "{#" in t for t in cmd):
            # repeat needs WHOLE-COMMAND expansion (one command per
            # item) — join, evaluate, re-split each result
            joined = " ".join(str(t) for t in cmd)
            ev = _eval(joined, eval_map, random_cache)
            ev = ev if isinstance(ev, list) else [ev]
            return [_split_args(c) for c in ev]
        # plain token list: evaluate per token (joining would lose
        # quoted-group tokens like "copy /b ..."); a token evaluating
        # to a LIST joins with spaces (one token slot)
        toks = []
        for t in cmd:
            ev = (_eval(t, eval_map, random_cache)
                  if isinstance(t, str) else t)
            toks.append(" ".join(ev) if isinstance(ev, list) else ev)
        return [toks]
    ev = _eval(cmd, eval_map, random_cache)
    ev = ev if isinstance(ev, list) else [ev]
    return [_split_args(c) for c in ev]

def _dosbox_is_host_fake(root: Path, sdk_dir: Path | None, tools: dict) -> bool:
    """A .bat dosbox is a host-side fake (mock-kit test contract): it runs
    the generated script directly on the host, so paths stay host-style."""
    dosbox = tools.get("dosbox")
    if not dosbox:
        return False
    if isinstance(dosbox, dict):  # new [tools.dosbox] table form
        dosbox = dosbox.get("path", "")
        if not dosbox:
            return False
    p = Path(dosbox)
    if not p.is_absolute() and sdk_dir:
        real_sdk = resolve_sdk_dir(sdk_dir)
        p = _resolve_tool_path(root, real_sdk, dosbox)
    return p.suffix.lower() == ".bat"


def _verify_assets_flexible(project_root: Path, kit_root: Path, assets: dict,
                            sdk_dir: Path | None = None) -> None:
    """Verify assets that may live under the kit (absolute or kit-relative)
    or the project. Tries project-relative first, then kit-relative, then
    the DOS view: paths like d:\tools\... are sdk-root-relative inside
    DOSBox (builder mounts d: = sdk root), so strip the drive and look
    under sdk_dir."""
    hashes = assets.get("hashes", {})
    for name, rel in assets.items():
        if name == "hashes" or not isinstance(rel, str):
            continue
        candidate = Path(rel)
        path = candidate if candidate.is_absolute() else project_root / candidate
        if not path.is_file():
            path = kit_root / candidate
        if (not path.is_file() and sdk_dir is not None
                and len(rel) > 2 and rel[1] == ":"):
            # DOS drive path (X:\ or X:/) -> sdk-relative inside the box
            path = sdk_dir / rel[3:].replace("/", "\\")
        if not path.is_file():
            raise CrodevError("ASSET", 1, f"asset {name!r} missing: {rel}", file=str(path),
                              hint="restore the file or fix [model.assets]." + name)
        if name in hashes:
            actual = sha256_file(path)
            if actual != hashes[name]:
                raise CrodevError("ASSET", 2,
                                  f"asset {name!r} hash mismatch (expected {hashes[name]}, got {actual})",
                                  file=str(path),
                                  hint="refresh hashes with 'crodev upgrade-model-config'")




def _expand_random_template(name: str, cache: dict) -> str:
    """Render {xx...x} random-char templates in a file name (user
    directive): the number of x's = the number of random characters
    the SAME template string renders to the SAME name for the whole
    build (cache) so write_file and later phases referencing the file
    agree on one name."""
    import re
    import secrets

    def repl(mm):
        key = mm.group(0)
        if key not in cache:
            cache[key] = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789")
                                 for _ in range(len(mm.group(1))))
        return cache[key]

    return re.sub(r"\{(x+)\}", repl, name)


def _to_dos_paths(cmdline: str) -> str:
    """Normalize a command line for DOS (user directive): every forward
    slash in a PATH position becomes a backslash, and runs of backslashes
    collapse to one. Switch tokens (-ms, /b /y style) are preserved."""
    import re as _re

    def conv_token(tok: str) -> str:
        # a token STARTING with / is a DOS switch (/y) — keep as is.
        # A - switch is tool-specific: plain flags (-ms, -c) stay, but
        # switches with an EMBEDDED path (-I<dir>, -L<dir>, -n<dir>,
        # -o<file>, -e<file>) need their trailing part converted.
        if tok[:1] == "/":
            return tok
        if tok[:1] == "-":
            m = _re.match(r"^(-[A-Za-z])(.+)$", tok)
            if m and "/" in m.group(2):
                tail = m.group(2).replace("/", "\\")
                while "\\\\" in tail:
                    tail = tail.replace("\\\\", "\\")
                return m.group(1) + tail
            return tok
        out = tok.replace("/", "\\")
        while "\\\\" in out:
            out = out.replace("\\\\", "\\")
        return out

    parts = _re.split(r"(\s+)", cmdline)
    return "".join(conv_token(tok) if i % 2 == 0 else tok
                   for i, tok in enumerate(parts))


def _cmd_tool_type(cmd_toks: list, tool_tables: dict) -> str:
    """First-token tool type lookup (console/gui/dos/internal; windows
    alias → console). Same reverse lookup as _tool_env: table KEY, then
    path / basename. Unknown → console (safe default)."""
    def _type_for(head: str):
        tbl = tool_tables.get(head)
        if isinstance(tbl, dict):
            return tbl.get("type")
        for _t in tool_tables.values():
            if not isinstance(_t, dict):
                continue
            p = str(_t.get("path", ""))
            if head and p and (head == p
                               or Path(head).name == Path(p).name):
                return _t.get("type")
        return None
    toks = cmd_toks if isinstance(cmd_toks, list) else cmd_toks.split(" ")
    if not toks:
        return "console"
    raw = _type_for(str(toks[0]))
    return _norm_type(raw) if raw else "console"


def _host_log_out(log_path, phase_name: str, cmd, out) -> None:
    """Append one command's captured output to build.log as an
    `[<phase>] out:` block (empty output writes no block). Opens the
    log itself — the caller's `with` block closes before execution."""
    if not out:
        return
    try:
        with log_path.open("a", encoding="utf-8", errors="replace") as lf:
            lf.write(f"[{phase_name}] out:\n")
            for _ln in str(out).splitlines():
                lf.write(f"  {_ln}\n")
    except OSError:
        pass  # logging must never break the build


def _norm_type(t) -> str:
    """Tool type normalization (user directive 2026-12-13): console/gui/dos
    are the three OUTPUT classes; "windows" is a legacy ALIAS of console
    (capture+log); "internal" stays builder-builtin."""
    t = str(t or "").lower()
    return "console" if t == "windows" else t


def _tool_env(rendered: list, tool_tables: dict) -> dict[str, str]:
    """[tools.X].env support (user directive): env = ["K=V", ...] on a
    tool table; a command REFERENCE to the tool injects its env.
    Injection is per-command (the referencing command's process/session
    carries the env), never global. Values are preprocess-FINAL text.
    First token matches the table KEY (pre-expansion) or the tool PATH /
    its basename (post tool-reference expansion) — same reverse lookup
    the command classifier uses."""
    def _tbl_for(head: str):
        tbl = tool_tables.get(head)
        if isinstance(tbl, dict):
            return tbl
        for _k, _t in tool_tables.items():
            if not isinstance(_t, dict):
                continue
            p = str(_t.get("path", ""))
            if head and p and (head == p
                               or Path(head).name == Path(p).name):
                return _t
        return None

    env: dict[str, str] = {}
    for cmd in rendered or []:
        toks = cmd if isinstance(cmd, list) else cmd.split(" ")
        if not toks:
            continue
        tbl = _tbl_for(str(toks[0]))
        if tbl is None:
            continue
        for item in tbl.get("env", []) or []:
            if isinstance(item, str) and "=" in item:
                k, _, v = item.partition("=")
                env[k.strip()] = v.strip()
    return env


def _run_phase(
    root: Path,
    phase_name: str,
    rendered: list[str],
    tools: dict[str, str],
    build_dir: Path,
    log_rel: str,
    sentinels: SentinelSet,
    timeout: float,
    sdk_dir: Path | None = None,
    is_dos_phase: bool = False,
    tc_id: str = "",
    tool_types: dict | None = None,
    tool_tables: dict | None = None,
    define_map: dict | None = None,
    daemon_launch: bool = False,
    passthrough: bool = False,
    dryrun: bool = False,
    direct_argv: bool = False,
) -> None:
    """Execute one phase. Native phases run via cmd; DOS phases run the
    generated sentinel-protocol script inside the configured dosbox.

    dryrun=True: assemble everything EXACTLY as a real run would (same
    script text, same launch argv) — print it, execute nothing. One
    source of truth: dryrun output == real command line."""

    tool_types = tool_types or {}
    tool_tables = tool_tables or {}
    define_map = define_map or {}
    if not rendered:
        return
    log_path = root / log_rel
    with log_path.open("a", encoding="utf-8", errors="replace") as lf:
        for element in rendered:
            lf.write(f"[{phase_name}] cmd: {element}\n")
            lf.flush()
    is_host_fake = is_dos_phase and _dosbox_is_host_fake(root, sdk_dir, tools)
    if is_dos_phase and not is_host_fake:
        # Real DOSBox: §6.3 protocol — script lives in build/ (mounted as
        # C:\build), all sentinel writes are RELATIVE so DOSBox's emulated
        # command.com lands them in the mounted build dir, and the run ends
        # with `exit`. Success/failure is judged ONLY from sentinels (§6.4).
        # script lives in build/ (kept off the project root listing) but
        # RUNS with C:\ = project root: user phases reference project-
        # relative paths (cmder\cmder.exe, ..\out\...); sentinel/log
        # writes are build-relative inside the script. d: = sdk root
        # (contract: D:=sdk 根) so d:\tools\... reaches the SDK tools.
        # ":" in phase names (run:bc) is illegal in DOS filenames —
        # the SCRIPT name sanitizes it (log keeps the original name)
        if direct_argv:
            # run dos-tool contract (user directive): NO build script,
            # NO sentinel protocol — the DOS commands go straight onto
            # the dosbox command line as -c arguments
            dosbox_tbl = tool_tables.get("dosbox", {})
            dosbox = str(dosbox_tbl.get("path", tools.get("dosbox", "dosbox")))
            if not Path(dosbox).is_absolute():
                real_sdk = resolve_sdk_dir(sdk_dir) if sdk_dir else sdk_dir
                dosbox = str(_resolve_tool_path(root, real_sdk, dosbox))
            argv: list[str] = [dosbox]
            mount_args = dosbox_tbl.get("args", [])
            if isinstance(mount_args, list) and mount_args:
                argv.extend(str(mt) for mt in mount_args)
            elif isinstance(mount_args, str) and mount_args:
                argv += _split_args(mount_args)
            else:
                argv += ["-c", f"mount c {root}",
                         "-c", f"mount d {sdk_dir}",
                         "-c", "c:"]
            # [tools.X].env: referenced tools' env becomes -c "set K=V"
            # right after the mounts (user directive)
            for _ek, _ev in _tool_env(rendered, tool_tables).items():
                argv += ["-c", f"set {_ek}={_ev}"]
            for cmd in rendered:
                toks = ([t for t in cmd if str(t)]
                        if isinstance(cmd, list)
                        else [t for t in cmd.split(" ") if t])
                argv += ["-c", " ".join(str(t) for t in toks)]
            if dryrun:
                print("dryrun: nothing executed.")
                print("  launch argv would be:")
                for t in argv:
                    print(f"    {t!r}")
                return
            # run contract (user directive): NO timeout — the DOS tool
            # runs as long as it needs
            subprocess.run(argv, check=False)
            return
        script = build_dir / f"{phase_name.replace(':', '_')}.bat"
        build_rel = str(build_dir.relative_to(root)).replace("/", "\\")
        # DOS `start` inside a phase = daemon-launch semantics: the DOSBox
        # machine must KEEP RUNNING (it hosts the detached daemon), so the
        # box is started detached — the phase returns immediately instead
        # of waiting; the daemon's own exit command ends the box later.
        lines = ["@echo off", "rem crodev generated script - sentinel protocol"]
        if daemon_launch:
            # daemon launch needs NO script (user directive): every command
            # becomes a direct dosbox -c argument, exactly like spawning a
            # windows program. The sentinel write is also a -c command.
            # The user's own trailing -c exit closes the box after dos_exit
            # makes the daemon return.
            script = None  # no .bat file for daemon launch
        else:
            # [tools.X].env (user directive): env of any tool REFERENCED
            # by this phase's commands becomes `set K=V` lines at the
            # script head (after @echo, before the first command);
            # logged to build.log (verbose) for the record
            _dos_env = _tool_env(rendered, tool_tables)
            for _ek, _ev in _dos_env.items():
                lines.append(f"set {_ek}={_ev}")
            if _dos_env:
                with log_path.open("a", encoding="utf-8",
                                   errors="replace") as _lf:
                    for _ek, _ev in _dos_env.items():
                        _lf.write(f"[{phase_name}] env: {_ek}={_ev}\n")
            for cmd in rendered:
                # list argv (run tool's dosbox -c wrapping): join the
                # tokens for the script line — DOS re-tokenizes anyway.
                # Empty tokens ({strings_flag} = "") vanish: DOS has no
                # empty-argument concept
                if isinstance(cmd, list):
                    cmd = " ".join(t for t in cmd if t)
                else:
                    cmd = " ".join(t for t in cmd.split(" ") if t)
                # command OUTPUT -> build.log (user directive: the script
                # must capture output for the log). DOS command.com has
                # ONLY single-stream redirection — no 2>&1; stdout
                # redirection is all DOS gives us
                lines.append(_to_dos_paths(cmd)
                             + f" >> {build_rel}\\build.log")
            lines += [
                f"type nul > {build_rel}\\{sentinels.ok.name}",
                "exit 0",
            ]
            script.write_text("\r\n".join(lines) + "\r\n",
                              encoding="ascii", errors="replace")
        try:
            # dosbox tool: [tools.dosbox].path + args template (user
            # directive: mounts are DATA — the args array carries the
            # mount commands with program-injected {sdk_dir}/{work_dir})
            dosbox_tbl = tool_tables.get("dosbox", {})
            # FINAL text (preprocess expanded [tools.dosbox])
            dosbox = str(dosbox_tbl.get("path", tools.get("dosbox", "dosbox")))
            if not Path(dosbox).is_absolute():
                # _resolve_tool_path expects the SDK ROOT (kit_root/sdk),
                # not the bare kit root — sdk_dir here may be kit_root
                real_sdk = resolve_sdk_dir(sdk_dir) if sdk_dir else sdk_dir
                dosbox = str(_resolve_tool_path(root, real_sdk, dosbox))
            argv = [dosbox]
            mount_args = dosbox_tbl.get("args", [])
            if isinstance(mount_args, list) and mount_args:
                # FINAL text (preprocess expanded) — append AS IS
                argv.extend(str(mt) for mt in mount_args)
            elif isinstance(mount_args, str) and mount_args:
                argv += _split_args(mount_args)
            else:
                # no template: default mount sequence (c: = project,
                # d: = sdk) — c:\ is the DOS working directory
                argv += ["-c", f"mount c {root}",
                         "-c", f"mount d {sdk_dir}",
                         "-c", "c:",
                         "-c", "cd \\"]
            extra = tools.get("dosbox_args", "")
            if extra:
                argv += _split_args(extra)
            if daemon_launch:
                # daemon commands as DIRECT -c arguments (no .bat): the
                # sentinel write precedes the daemon command, and the
                # user's own trailing -c exit closes the box later
                # [tools.X].env: referenced tools' env as -c set lines
                # right after the mounts (user directive)
                for _ek, _ev in _tool_env(rendered, tool_tables).items():
                    argv += ["-c", f"set {_ek}={_ev}"]
                argv += ["-c", f"type nul > {build_rel}\\{sentinels.ok.name}"]
                for cmd in rendered:
                    # flatten: a {#repeat}-expanded command can arrive as
                    # a list (or nested list) — join to ONE -c string
                    # (empty tokens vanish: DOS has no empty argument)
                    def _flat(v):
                        if isinstance(v, list):
                            return " ".join(_flat(t) for t in v if str(t))
                        return str(v)
                    argv += ["-c", _flat(cmd)]
                # detached: the box hosts the daemon and stays up; do not
                # wait and never kill it (host phases drive it via files).
                # stdin=DEVNULL: the box must not die when the parent's
                # stdin pipe closes.
                if dryrun:
                    print("dryrun: nothing executed (daemon launch).")
                    print(f"  launch argv would be:")
                    print(f"    {' '.join(str(a) for a in argv)}")
                    return
                subprocess.Popen(argv, cwd=str(root),
                                 stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                # give the daemon a moment to boot before host phases run
                time.sleep(2.0)
                return
            argv += ["-c", f"{build_rel}\\{script.name}"]
            if dryrun:
                print("dryrun: nothing executed.")
                print("  script would be:")
                for ln in lines:
                    print(f"    | {ln}")
                print("  launch argv would be:")
                print(f"    {' '.join(str(a) for a in argv)}")
                return
            try:
                # dosbox is a GUI program (user directive): no console
                # output exists to capture — DEVNULL both streams
                subprocess.run(argv, timeout=timeout, check=False,
                               stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                # §6.3: timeout is a DOSBOX error, never a silent pass
                raise CrodevError(
                    "DOSBOX", 1,
                    f"DOSBox-X timed out after {timeout}s during phase {phase_name!r} and was terminated",
                    file=str(script),
                    hint="raise [build].timeout_seconds or check the DOS script for hangs",
                ) from None
        finally:
            if not daemon_launch and script is not None:
                if not os.environ.get("CRODEV_KEEP_SCRIPT"):
                    try:
                        script.unlink()
                    except OSError:
                        pass
    else:
        # Host-side execution (mock dosbox .bat or native).
        # Host fakes receive the tool-level dosbox options too ([tools].
        # dosbox_args): the fake records its argv, so the frozen-options
        # chain (toml -> builder -> argv) stays testable end to end.
        extra = []
        if is_host_fake:
            args_str = tools.get("dosbox_args", "")
            if args_str:
                extra = _split_args(args_str)
        for cmd in rendered:
            # EVERY host command runs as LIST argv (shell=False): the
            # CRT (list2cmdline) quotes space-containing elements and
            # the target's CRT strips them — no shell tokenization, no
            # hand-rolled -c quoting (the old fold point is GONE).
            if isinstance(cmd, str):
                cmd = [t for t in cmd.split(" ") if t]
            # host tools (console/gui): argv passes AS-IS (user directive:
            # no slash conversion — paths are what the user wrote; only
            # an explicit $DOSPATH in definitions converts anything).
            # EXCEPTIONS (OS-required, not path guessing):
            #   argv[0] — cmd.exe refuses forward-slash .bat paths;
            #   -c INNER commands — dos semantics (copy rejects /)
            run_cmd: list[str] = [str(cmd[0]).replace("/", "\\")]
            _i = 1
            while _i < len(cmd):
                _tok = cmd[_i]
                if _tok == "-c" and _i + 1 < len(cmd):
                    run_cmd += ["-c", _to_dos_paths(cmd[_i + 1])]
                    _i += 2
                else:
                    run_cmd.append(_tok)
                    _i += 1
            if extra:
                run_cmd = run_cmd[:1] + extra + run_cmd[1:]
            if dryrun:
                print("dryrun: nothing executed.")
                print("  would run (argv):")
                for t in run_cmd:
                    print(f"    {t!r}")
                return
            try:
                import os as _os
                cmd_env = _tool_env(rendered, tool_tables)
                if cmd_env:
                    _host_log_out(log_path, phase_name, run_cmd,
                                  "\n".join(f"env: {k}={v}"
                                            for k, v in cmd_env.items()))
                tool_type = _cmd_tool_type(run_cmd, tool_tables)
                if passthrough:
                    capture = False
                elif tool_type == "gui":
                    # gui tool (user directive): no terminal output, no
                    # capture — DEVNULL both streams; rc still judged
                    result = subprocess.run(
                        run_cmd, shell=False, timeout=timeout, check=False,
                        cwd=root,
                        env={**_os.environ, **cmd_env} if cmd_env else None,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    continue  # gui: no output to log by definition
                else:
                    # console (windows alias included): capture → log
                    capture = True
                result = subprocess.run(
                    run_cmd, shell=False, timeout=timeout, check=False,
                    cwd=root,
                    env={**_os.environ, **cmd_env} if cmd_env else None,
                    capture_output=capture,
                    text=not passthrough,
                    encoding=None if passthrough else "utf-8",
                    errors=None if passthrough else "replace",
                )
                if capture:
                    _host_log_out(log_path, phase_name, run_cmd,
                                  ((result.stdout or "")
                                   + (result.stderr or "")))
            except subprocess.TimeoutExpired:
                # §6.3: the dosbox (host fake included) exceeding the
                # timeout is a DOSBOX error, never a silent pass
                raise CrodevError(
                    "DOSBOX", 1,
                    f"DOSBox-X timed out after {timeout}s during phase {phase_name!r} and was terminated",
                    file=str(build_dir / "build.err"),
                    hint="raise [build].timeout_seconds or check the DOS script for hangs",
                ) from None
            # Command failures are never silent: DOS phases running on a
            # host fake get build.ok/build.err sentinels; native phases
            # abort the build with a CRODEV error naming the log (§12)
            if result.returncode == 0 and is_host_fake:
                (build_dir / "build.ok").write_text("", encoding="utf-8")
            elif result.returncode == 0 and (
                    "-c" in (cmd if isinstance(cmd, list) else cmd.split(" "))):
                # a windows-classified command carrying -c pairs is a
                # dos-semantics call through a host fake (tool-reference
                # expansion): the fake itself writes no sentinel — the
                # builder writes build.ok on success (mock-kit contract)
                (build_dir / "build.ok").write_text("", encoding="utf-8")
            elif result.returncode != 0:
                if is_host_fake:
                    (build_dir / "build.err").write_text(
                        f"Command failed with exit code {result.returncode}",
                        encoding="utf-8")
                    return
                tail = ((result.stdout or "")
                        + (result.stderr or ""))[-1200:] if result else ""
                raise CrodevError(
                    "BUILD", result.returncode,
                    f"native phase {phase_name!r} command failed "
                    f"(rc={result.returncode})"
                    + (f"\n{tail.rstrip()}" if tail.strip() else ""),
                    file=str(root / log_rel),
                    hint="inspect the build log printed above or at this path")


def resolve_config(root, kit_root=None):
    """Fully resolve a project's configuration at LOAD TIME (user
    directive): every definition, every phase command — {name}/{+name}/
    {#name}/{xxx}/$BUILD/$DOSPATH all evaluated, results final.

    Returns (cfg_data, define_map, resolved_phases) where resolved_phases
    maps phase name -> list of token-list commands with every placeholder
    substituted. The result can be serialized back to a self-contained
    crodev.toml that needs no further resolution.
    """
    root = Path(root)
    from dosforge.config import _load_toml
    cfg_data = _load_toml(root / "crodev.toml")
    # user directive: {kit_root} keeps the form the USER WROTE — no
    # slash normalization (Path()/resolve() str-side-effect must not
    # leak into the definition namespace; callers may pass a resolved
    # Path in, so the TEXT comes from cfg_data when present)
    if kit_root is None:
        kit_root = cfg_data.get("kit_root") or resolve_sdk_dir(root)
    kit_root_text = (str(cfg_data.get("kit_root"))
                     if cfg_data.get("kit_root") else str(kit_root))
    kit_root = Path(kit_root)
    load_toolchain(kit_root, cfg_data["toolchain"]["id"])
    model = load_model(kit_root, cfg_data["toolchain"]["id"], cfg_data["model"]["id"])
    sdk_dir = resolve_sdk_dir(kit_root)

    path_tbl = cfg_data.get("path", {})
    project_tbl = cfg_data.get("project", {})
    program_defs = {"sdk_dir": str(sdk_dir),
                    "sdk_path": str(sdk_dir),
                    "kit_root": kit_root_text,
                    "work_dir": str(root), "work_path": str(root),
                    "sdk_drive": path_tbl.get("dos_sdk_drive", "d"),
                    "work_drive": path_tbl.get("dos_work_drive", "c")}
    for _pk, _pv in project_tbl.items():
        if isinstance(_pv, str):
            program_defs[f"project_{_pk}"] = _pv
    for k, v in path_tbl.items():
        if isinstance(v, str):
            program_defs[k] = v
    project_tools = cfg_data.get("toolchain", {}).get("tools", {})
    # [tools] table (user directive: it IS a definition space) — scalars
    # AND tables join the evaluation chain
    tools_tbl_all = cfg_data.get("tools", {})
    tools_scalars = {k: v for k, v in tools_tbl_all.items() if isinstance(v, str)}
    tools_scalars.update({k: v for k, v in project_tools.items()
                          if isinstance(v, str)})
    tool_tables = {k: v for k, v in tools_tbl_all.items()
                   if isinstance(v, dict)}
    tools_strs = dict(tools_scalars)
    for name, tbl in tool_tables.items():
        p = tbl.get("path")
        if isinstance(p, str) and p:
            tools_strs.setdefault(name, p)
    implicit_defs = {name: tbl["path"] for name, tbl in tool_tables.items()
                     if isinstance(tbl.get("path"), str)}
    model_strs = {k: v for k, v in cfg_data.get("model", {}).items()
                  if isinstance(v, str)}
    build_strs = {k: v for k, v in cfg_data.get("build", {}).items()
                  if isinstance(v, str)}
    build_defines = cfg_data.get("build", {}).get("defines", {})
    random_cache: dict[str, str] = {}
    # evaluation order = the DEPENDENCY order of the config (preprocess
    # contract: one pass, everything final — later values may only
    # reference earlier ones):
    #   1. program-detected + [path]/[tools]/[model]/[build] scalars
    #      ({entry}/{obj_dir}/{output} land here)
    #   2. [sources] lists ({entry} refs — the user's file manifest)
    #   3. [build.defines] (may compose: bas_objects = $BUILD(
    #      {bas_sources},...), link_files = "{bas_objects},{output}...")
    define_map = expand_defines({**program_defs,
                                 **tools_scalars,
                                 **implicit_defs,
                                 **model_strs,
                                 **build_strs,
                                 **cfg_data.get("sources", {}),
                                 **(build_defines if isinstance(build_defines, dict) else {}),
                                 **tools_strs,
                                 **cfg_data.get("define", {})},
                                random_cache=random_cache)
    eval_map = {**define_map,
                **_build_mapping(cfg_data, model, define_map=define_map)}
    from dosforge.phase import evaluate as _eval
    frozen_phases = (_nested(cfg_data, "build", "phases")
                     or _nested(cfg_data, "model", "phases")
                     or _nested(cfg_data, "model", "phase")) or {}
    # [tools.X] tables join the preprocess FIRST (user directive: a
    # bare "dosbox"/"bc" token in a command is a TOOL REFERENCE — it
    # expands to [X.path, *X.args] (args appended when present, omitted
    # when not). The tables must be final before phase commands are.
    from dosforge.phase import evaluate as _eval_tbl
    tool_tables: dict[str, dict] = {}
    for _tn, _tbl in cfg_data.get("tools", {}).items():
        if not isinstance(_tbl, dict):
            continue
        for _fk in ("path", "args", "env"):
            if _fk not in _tbl:
                continue
            _tbl[_fk] = _eval_tbl(_tbl[_fk], define_map, random_cache)
        tool_tables[_tn] = _tbl

    def _expand_tool_ref(cmd_tokens: list) -> list:
        # first token = tool reference? expand to path + args (once;
        # the path itself never collides with a tool KEY)
        if not cmd_tokens:
            return cmd_tokens
        head = cmd_tokens[0]
        tbl = tool_tables.get(head) if isinstance(head, str) else None
        if tbl is None:
            return cmd_tokens
        out = [tbl.get("path", head)]
        a = tbl.get("args", [])
        out += [str(x) for x in a] if isinstance(a, list) else (
            _split_args(a) if isinstance(a, str) and a else [])
        return out + list(cmd_tokens[1:])

    resolved_phases: dict[str, list[list[str]]] = {}
    for name, cmds in frozen_phases.items():
        if not isinstance(cmds, list):
            cmds = [cmds]
        out_cmds: list[list[str]] = []
        for cmd in cmds:
            expanded = _evaluate_phase_cmd(cmd, eval_map, random_cache)
            for tokens in expanded:
                out_cmds.append(_expand_tool_ref(tokens))
        resolved_phases[name] = out_cmds
    return cfg_data, define_map, resolved_phases


def load_expanded(root, kit_root=None):
    """LOAD-TIME contract (user directive): crodev.toml content is
    FULLY expanded before any action (build/run) executes. Returns
    everything the executor needs — the executor sees only final text:

      cfg            ProjectConfig (raw, for schema/meta access)
      cfg_data       raw dict (schema/meta)
      define_map     every {ref} final (definitions, sources, tools)
      mapping        define_map + build mapping (obj_dir/output/...)
      phases         name -> resolved token-list commands
      tools          [tools] table (tables = tool instances)
      model          loaded model
      sdk_dir        resolved sdk root
    """
    cfg_data, define_map, phases = resolve_config(root, kit_root)
    from dosforge.config import load_model as _lm, load_project as _lp
    cfg = _lp(root)
    # kit_root resolution belongs to ONE place (resolve_config): reuse
    # its effective kit — do NOT re-resolve here (sdk/sdk double-join)
    kit = cfg_data.get("kit_root") or kit_root
    kit_abs = Path(kit) if Path(kit).is_absolute() else (root / kit)
    model = _lm(kit_abs, cfg_data["toolchain"]["id"], cfg_data["model"]["id"])
    tools = dict(cfg_data.get("tools", {})) or _nested(cfg_data, "toolchain", "tools")
    mapping = {**define_map,
               **_build_mapping(cfg_data, model, define_map=define_map)}
    return {"cfg": cfg, "cfg_data": cfg_data, "define_map": define_map,
            "mapping": mapping, "phases": phases, "tools": tools,
            "model": model, "sdk_dir": resolve_sdk_dir(kit_abs)}


def run_build(root: Path | str, *, kit_root: Path | str = None) -> dict:
    """§10.1: run a full build. Returns dict with success/error info."""
    root = Path(root)

    # step 1: load project crodev.toml (lenient loader: tolerates lone
    # backslashes in basic strings — Windows path footgun)
    from dosforge.config import _load_toml
    # PREPROCESS contract (user directive): build consumes the SAME
    # fully-expanded config as resolve/run — no raw re-load here
    cfg_data, define_map, resolved_phases = resolve_config(root, kit_root=kit_root)

    # Read kit_root from dosforge.toml if not explicitly passed
    if kit_root is None:
        kit_root = cfg_data.get("kit_root") or resolve_sdk_dir(root)
    kit_root = Path(kit_root)

    # step 2: load toolchain + model (use kit_root directly, not resolved sdk_dir)
    toolchain = load_toolchain(kit_root, cfg_data["toolchain"]["id"])
    model = load_model(kit_root, cfg_data["toolchain"]["id"], cfg_data["model"]["id"])

    # step 2.5: (config_hash verification REMOVED — the user owns
    # crodev.toml after init; kit-file drift surfaces via the tool
    # precheck and asset checks below)
    sdk_dir = resolve_sdk_dir(kit_root)

    # step 2.7: tool availability precheck moved AFTER definition
    # expansion (tools values may reference other definitions, e.g.
    # tcc = "{tcc_dir}/tcc.exe")

    # step 3: phases are the USER's build composition (§4.3):
    # init seeds them from the kit, afterwards users own them and may
    # extend (multi-source placeholders, custom pure-C chains like
    # utils/cmder). NO drift enforcement — tool/asset integrity is
    # protected by the tool precheck + asset existence/hash checks.
    frozen_phases = (_nested(cfg_data, "build", "phases")
                     or _nested(cfg_data, "model", "phases")
                     or _nested(cfg_data, "model", "phase"))
    # normalize command shapes ONCE (user directive): a phase command is
    # a TOKEN LIST. Legacy [model.phases] wrote whole command STRINGS
    # ("tools/nasm/nasm.exe -f obj {entry}") — left as strings they would
    # be iterated CHARACTER BY CHARACTER ("t o o l s ..."), so split each
    # string element into tokens here, before anything consumes phases.
    if frozen_phases:
        _normalized: dict[str, list] = {}
        for _name, _cmds in frozen_phases.items():
            if not isinstance(_cmds, list):
                _cmds = [_cmds]
            if any(_e == "-c" for _e in _cmds if isinstance(_e, str)):
                # dosbox argv style: the WHOLE cmd_list is ONE command's
                # token array (["dosbox", "-c", "<dos cmd>", "-c", ...]).
                # "-c" consumes the next element as a single DOS command
                # string — splitting any element would shred the command
                # into one-letter "commands".
                _normalized[_name] = [list(_cmds)]
            else:
                # legacy/plain style: each string element is one whole
                # command ("tools/nasm/nasm.exe -f obj {entry}")
                _norm_cmds = []
                for _cmd in _cmds:
                    if isinstance(_cmd, str):
                        _norm_cmds.append(_cmd.split())
                    elif isinstance(_cmd, list):
                        _norm_cmds.append(list(_cmd))
                    else:
                        _norm_cmds.append(_cmd)
                _normalized[_name] = _norm_cmds
        frozen_phases = _normalized
    # runnability precheck (§11, user directive): only run when crodev.toml
    # carries enough information — phases exist and every placeholder they
    # reference resolves from the definition tables
    if not frozen_phases:
        raise CrodevError(
            "CFG", 3,
            "no phases defined: [build.phases] (or legacy [model.phases]) "
            "is missing or empty",
            file="crodev.toml",
            hint="define at least one phase, e.g. [build.phases]\\n"
                 "build = [[\"<tool>\", \"<args>\"]]")
    # Definition tables ([build] strings + [toolchain.tools] + [define])
    # are ONE namespace usable as {name} placeholders anywhere in phase
    # argv — exe tokens included ("{dosbox}"). Expand up-front so tool-
    # alias detection, path resolution and rendering all see concrete
    # values. Precedence: define > tools > build (a define may rebind a
    # build field's alias but contract keys keep their [build] value in
    # the render mapping below).
    # new layout: [tools] at top level; legacy fallback [toolchain.tools]
    project_tools = dict(cfg_data.get("tools", {})) or _nested(cfg_data, "toolchain", "tools")
    build_strs = {k: v for k, v in cfg_data.get("build", {}).items()
                  if isinstance(v, str)}
    tools_strs = {k: v for k, v in (project_tools or {}).items()
                  if isinstance(v, str)}
    # definition namespace, in file order (later tables override earlier
    # ones — user directive):
    #   1. program-detected values ([path]: mount sources & DOS drives)
    #   2. [tools] scalars (dosbox_dir/nasm_dir/tcc_dir — also definitions)
    #   3. [tools.X].path — each tool instance IMPLICITLY registers a
    #      definition X = its expanded path (user directive: "隐式定义了
    #      nasm = nasm.path"); barename X in a phase resolves to it
    #   4. [model] scalars
    #   5. [build] scalars
    #   6. [build.defines] (legacy [toolchain.tools]/[define] honoured
    #      with the LOWEST priority for compatibility)
    # A definition may only reference names from EARLIER in this order;
    # no mutual references (cycles are a config error).
    path_tbl = cfg_data.get("path", {})
    project_tbl = cfg_data.get("project", {})
    program_defs = {
        "sdk_dir": str(sdk_dir),
        "sdk_path": str(sdk_dir),
        # user directive: {kit_root} keeps the USER-WRITTEN form (no
        # Path() str side effect)
        "kit_root": str(cfg_data.get("kit_root") or kit_root),
        "work_dir": str(root),
        "work_path": str(root),
        "sdk_drive": str(path_tbl.get("dos_sdk_drive", "d")),
        "work_drive": str(path_tbl.get("dos_work_drive", "c")),
    }
    for _pk, _pv in project_tbl.items():
        if isinstance(_pv, str):
            program_defs[f"project_{_pk}"] = _pv
    # [path] scalars join the namespace too (e.g. dos_sdk_path = "d:/"
    # is a USER definition living under [path])
    for k, v in path_tbl.items():
        if isinstance(v, str):
            program_defs[k] = v
    tools_scalars = {k: v for k, v in cfg_data.get("tools", {}).items()
                     if isinstance(v, str)}
    tool_types: dict[str, str] = {}   # name -> "windows" | "dos"
    tool_tables = {k: v for k, v in cfg_data.get("tools", {}).items()
                   if isinstance(v, dict)}
    implicit_defs: dict[str, str] = {}
    for name, tbl in tool_tables.items():
        p = tbl.get("path")
        if isinstance(p, str) and p:
            implicit_defs[name] = p
        if isinstance(tbl.get("type"), str):
            tool_types[name] = tbl["type"]
    model_strs = {k: v for k, v in cfg_data.get("model", {}).items()
                  if isinstance(v, str)}
    build_defines = cfg_data.get("build", {}).get("defines", {})
    # {xxx} random-file-name cache: one entry per template string per
    # build — write_file and later phases referencing the same template
    # must agree on a single generated name (load-time evaluation now
    # generates them, so the cache is shared with phase evaluation)
    random_cache: dict[str, str] = {}
    # PREPROCESS (the ONLY expansion step — user directive): reuse
    # resolve_config's load-time evaluation; the executor below never
    # evaluates anything, it only assembles final text
    _, define_map, resolved_phases = resolve_config(root, kit_root)
    random_cache = {}  # {xxx} finalized inside resolve_config
    # every placeholder in every phase command must resolve from the
    # definition namespace BEFORE anything runs (runnability check,
    # user directive: parse crodev.toml, decide whether it carries
    # enough information to run)
    from dosforge.phase import extract_placeholders
    import re as _re_rand
    missing_by_phase: dict[str, set[str]] = {}
    for phase_name, cmd_list in frozen_phases.items():
        for cmd in (cmd_list if isinstance(cmd_list, list) else []):
            if not isinstance(cmd, list):
                continue
            for tok in cmd:
                if not isinstance(tok, str):
                    continue
                # {xxx} random-char templates (write_file file names and
                # references to them) are NOT definition references
                names = set(extract_placeholders(tok))
                names -= set(_re_rand.findall(r"\{(x+)\}", tok))
                # repeat-context variables ({#name} expands {item} /
                # {item_stem} at render time) are not definitions either
                names -= {"item", "item_stem"}
                missing = (names
                           - set(define_map)
                           - set(_build_mapping(cfg_data, model,
                                                define_map=define_map)))
                if missing:
                    missing_by_phase.setdefault(phase_name, set()).update(missing)
    if missing_by_phase:
        detail = "; ".join(f"{p}: {sorted(m)}"
                           for p, m in missing_by_phase.items())
        raise CrodevError(
            "CFG", 8,
            f"placeholder(s) not defined for phases: {detail}",
            file="crodev.toml [build.defines]",
            hint="add the missing definitions (e.g. in [toolchain.tools], "
                 "[model], [build] or [build.defines]) or fix the phase")

    # tool availability precheck (§12, user-reported): run with EXPANDED
    # tool values — fail EARLY with a named-file error instead of a bare
    # OS error mid-phase
    expanded_tools: dict[str, str] = {}
    for name, tbl in tool_tables.items():
        if tbl.get("type") == "internal":
            continue  # builder-builtin (e.g. cmder_ctrl IPC)
        p = tbl.get("path")
        if not (isinstance(p, str) and p):
            continue
        # explicit opt-out: file = false declares the path is NOT a
        # binary (e.g. a DOS shell snippet "set PATH=...; %PATH%")
        if tbl.get("file") is False:
            continue
        # no extension -> not a binary either (same class of value;
        # the OS error at run time is self-explanatory)
        if not Path(p.split(" ", 1)[0]).suffix:
            continue
        if tbl.get("type") == "dos":
            # DOS-view path (d:/...): runs INSIDE the box where d: is
            # the mounted sdk — verify against the sdk tree instead
            dos_p = define_map.get(name, p).replace("\\", "/")
            while "//" in dos_p:
                dos_p = dos_p.replace("//", "/")
            if len(dos_p) > 2 and dos_p[1] == ":" and sdk_dir:
                expanded_tools[name] = str(sdk_dir / dos_p[3:].lstrip("/"))
            else:
                expanded_tools[name] = dos_p
        else:
            expanded_tools[name] = define_map.get(name, p)
    for name, tp in tools_strs.items():  # legacy [toolchain.tools] strings
        # [tools] scalars that are DIRECTORY definitions (tcc_dir =
        # d://tools/<toolchain>) are placeholders, not executables:
        # only entries with an executable extension belong in the precheck
        if Path(tp).suffix:
            expanded_tools.setdefault(name, define_map.get(name, tp))
    _check_tools_available(root, sdk_dir, expanded_tools)

    # DOS-side view of definitions: sdk-relative tool paths become
    # d:\-relative DOS paths (d: = sdk root); other values pass through.
    # The daemon exe runs from the SDK (d:\tools\cmder\cmder.exe) — no
    # project-side staging (user directive).
    tc_id = cfg_data["toolchain"]["id"]
    dos_defs: dict[str, str] = {}
    for k, v in define_map.items():
        if not isinstance(v, str):  # lists (sources) pass through
            dos_defs[k] = v
            continue
        if not v:
            dos_defs[k] = v
            continue
        p = Path(v)
        if not p.is_absolute():
            sdk_candidate = sdk_dir / p
            if sdk_candidate.is_file():
                dos_defs[k] = "d:\\" + p.as_posix().replace("/", "\\")
                continue
            root_candidate = root / p
            if root_candidate.is_file():
                dos_defs[k] = str(p.as_posix().replace("/", "\\"))
                continue
        else:
            # absolute host path: map it INTO the mounted drives — an
            # sdk-prefixed path becomes d:\<rest> (the sdk IS d:)
            try:
                rel = p.relative_to(sdk_dir)
                dos_defs[k] = "d:\\" + rel.as_posix().replace("/", "\\")
                continue
            except ValueError:
                pass
        dos_defs[k] = v
    # PREPROCESS output (the ONLY expansion — user directive):
    # resolved_phases from resolve_config carries every phase command
    # fully evaluated ({name}/{+name}/{#name}/{xxx}/$BUILD/$DOSPATH).
    # The executor below NEVER evaluates — it only assembles final
    # text into scripts. No frozen phases -> empty expansion.
    phase_argv_expanded = resolved_phases

    tools = dict(project_tools) if project_tools else dict(toolchain.get("tools", {}))
    merge_configs(toolchain, model)  # kit-side sanity only (CFG-007 w/o frozen)

    # step 4: template marker check (§9.2, §11); template.path is sdk-root-relative
    template_rel = model["template"]["path"]
    check_model_marker(sdk_dir / template_rel, model["template"]["model_marker"])

    # step 5: path policy (§4.2 [path], §11)
    path_cfg = cfg_data.get("path", {})
    check_path_policy(
        root,
        require_ascii=path_cfg.get("require_ascii", True),
        require_short=path_cfg.get("require_short", True),
        forbid_spaces=path_cfg.get("forbid_spaces", True),
    )

    # step 6: asset existence + hashes (§11) — assets may live in kit or project
    assets = dict(_nested(cfg_data, "model", "assets"))
    asset_hashes = model.get("assets", {}).get("hashes", {})
    assets["hashes"] = {
        k: v for k, v in asset_hashes.items()
    }
    _verify_assets_flexible(root, kit_root, assets, sdk_dir=sdk_dir)

    # step 7: clear sentinels (§10.1)
    sent_cfg = cfg_data["build"]["sentinels"]
    # Definition tables join the placeholder mapping; the contract derived
    # mapping (entry/obj/output/... + {+list}/{#repeat} sources) keeps
    # priority so {entry}/{obj}/{output} stay stable
    mapping = {**define_map, **_build_mapping(cfg_data, model,
                                              define_map=define_map)}
    # directories are defined in crodev.toml ([build].obj_dir / output /
    # log) and created here on demand — init never pre-creates them.
    # Values come from the EXPANDED mapping: contract values may reference
    # definitions (obj = "{obj_dir}/asm_main.obj") and a literal
    # "{obj_dir}" directory must never hit the filesystem.
    obj_file = mapping.get("obj")
    obj_dir = mapping.get("obj_dir", "build")
    # [build].obj (a FILE path) -> parent is the build dir;
    # otherwise obj_dir IS the build dir (user directive: init never
    # pre-creates it — create on demand here)
    build_dir = (_resolve(root, obj_file).parent if obj_file
                 else _resolve(root, obj_dir))
    build_dir.mkdir(parents=True, exist_ok=True)
    out_dir = _resolve(root, mapping.get("output", "out/")).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir = (root / mapping.get("log", "build/build.log")).parent
    log_dir.mkdir(parents=True, exist_ok=True)
    # §4.2: sentinel paths are relative to the build directory — the DOS-side
    # script runs with build/ as its working directory
    sentinels = SentinelSet(
        ok=build_dir / sent_cfg["ok"],
        err=build_dir / sent_cfg["err"],
        exitcode=build_dir / sent_cfg["exitcode"],
    )
    sentinels.clear()
    log_rel = mapping.get("log", cfg_data["build"]["log"])  # expanded
    log_path = root / log_rel
    # fresh log per build (§12: build.log is THIS build's full replay —
    # host writes and DOS-side ">> build.log" appends both land here;
    # without the truncate, previous builds bleed into the replay)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("", encoding="utf-8")
    # truncate the log ONCE per build, before any phase header — the DOS
    # script appends (never truncates), so all command lines accumulate
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("", encoding="utf-8", errors="replace")
    timeout = cfg_data["build"]["timeout_seconds"]
    tools = dict(cfg_data.get("tools", {})) or _nested(cfg_data, "toolchain", "tools")

    phases_run: list[str] = []
    for phase_name, cmd_list in frozen_phases.items():  # raw placeholder argv
        # classification uses the EXPANDED copy (definitions resolved) so
        # tool-alias detection sees concrete exe tokens; rendering uses the
        # RAW tokens so DOS phases can pick their DOS-side definition forms
        expanded_cmd_list = phase_argv_expanded.get(phase_name, cmd_list)
        # classification: look the first command's tool up in [tools.X]
        # (user directive: type = "windows" | "dos" decides execution and
        # path handling — no heuristics)
        first_tok = (str(expanded_cmd_list[0][0])
                     if expanded_cmd_list and expanded_cmd_list[0] else "")
        if tool_types:
            # table-driven classification (new [tools.X].type layout).
            # Tool-reference expansion (preprocess) replaced the bare
            # toolname with its PATH — reverse-lookup: first_tok equals
            # [tools.X].path (or its basename) -> use X's type
            tool_type = tool_types.get(first_tok)
            if tool_type is None and tool_tables:
                for _tn, _tbl in tool_tables.items():
                    _p = str(_tbl.get("path", ""))
                    if _p and (first_tok == _p
                               or Path(first_tok).name == Path(_p).name):
                        tool_type = _tbl.get("type", "windows")
                        break
            if tool_type is None and first_tok in BUILTIN_TOOLS:
                # builder-builtin tools (write_file, cmder_ctrl) are
                # always available — no [tools.X] declaration needed
                tool_type = "internal"
            if tool_type is None:
                raise CrodevError(
                    "CFG", 3,
                    f"phase {phase_name!r}: tool {first_tok!r} is not defined "
                    f"in [tools.{first_tok}] (type = windows | dos)",
                    file="crodev.toml [tools]",
                    hint="add a [tools.<name>] table with path and type for "
                         "every tool used in phases")
            # dosbox itself is a windows binary, but a phase LAUNCHING it
            # carries -c DOS commands -> the phase runs in the DOS machine
            # (build contract: dosbox-launched phases go through the
            # script + sentinel protocol — only `run` bypasses scripts).
            # first_tok is the EXPANDED path (tool-reference), so match
            # the dosbox table's path, not the bare name
            # PHASE-level classification: ANY command in the phase
            # launching a dos tool (or dosbox itself) makes the whole
            # phase DOS-side (build contract: dosbox-launched phases go
            # through the script + sentinel protocol — e.g. link =
            # [write_file, dosbox @rsp] runs BOTH through the script)
            def _is_dos_ref(tok: str) -> bool:
                tok = str(tok)
                tbl = tool_tables.get(tok)
                if isinstance(tbl, dict):
                    # dosbox is special: it is the CONTAINER, not a tool
                    # being run — a phase launching it is DOS-side no
                    # matter what type it declares (build uses the script
                    # protocol; only `run` bypasses it)
                    if tok == "dosbox":
                        return True
                    return tbl.get("type") == "dos"
                for _tn, _t in tool_tables.items():
                    if not isinstance(_t, dict):
                        continue  # scalar definition, not a tool table
                    _p = str(_t.get("path", ""))
                    if _p and (tok == _p or Path(tok).name == Path(_p).name):
                        return _tn == "dosbox" or _t.get("type") == "dos"
                return False
            is_dos = any(
                _is_dos_ref((cmd[0] if isinstance(cmd, list) else cmd))
                for cmd in expanded_cmd_list if cmd)
        else:
            # legacy layout ([toolchain.tools] strings, no [tools.X]
            # tables): fall back to the dosbox-tool heuristic
            is_dos = _phase_is_dos(expanded_cmd_list, tools)
        # DOS relay pattern (cmder daemon): a host tool that SHIPS with the
        # toolchain (exe under sdk/tools/<tc>/) and forwards its argument
        # string into the DOS machine — its argument PATHS need DOS-side
        # forms, so relay phases render through the DOS mapping too
        relay = False
        first_exe = expanded_cmd_list[0][0] if (expanded_cmd_list and expanded_cmd_list[0]) else ""
        if first_exe in ("cmder_ctrl", BUILTIN_TOOL_VALUE):
            # bare "cmder_ctrl" or tool value "internal" = builtin IPC
            relay = True
        elif first_exe and not is_dos:
            rp = _resolve_tool_path(root, sdk_dir, first_exe)
            relay = (rp.is_file()
                     and rp.parent == sdk_dir / "tools" / tc_id)
        # real DOSBox renders placeholder VALUES as DOS drive paths
        # (C: = project root, D: = sdk root); host fakes keep host paths.
        # Compute the render mapping BEFORE the {#repeat} fanout so
        # placeholder substitution happens exactly once with mapped values.
        dos_mapping = mapping
        obj_dir = cfg_data["build"].get("obj_dir", "build")
        if is_dos or relay:
            # cmd in DOS tolerates backslashes only in file positions —
            # forward-slash host forms break tcc/tlink file arguments.
            # dos_defs (staged daemon paths) win over plain values; the
            # contract DOS-path conversion below refines the rest.
            def _bs(v):
                if isinstance(v, str):
                    return v.replace("/", "\\") if v else v
                if isinstance(v, dict):
                    return {k: _bs(x) for k, x in v.items()}
                return [_bs(x) for x in v] if isinstance(v, list) else v
            # dos_defs WIN: they carry the DOS-side forms (d:\...)
            # for keys whose mapping value is a host-absolute path
            dos_mapping = {**_bs(mapping), **_bs(dos_defs)}
        if (is_dos
                and _dosbox_is_host_fake(root, kit_root, tools)):
            # Host fake: no drive mounts, but cmd's copy/redirection treat
            # forward slashes as switches — normalize mapping values to
            # backslash form (values are host paths, project/kit rooted)
            def _bs(v):
                if isinstance(v, str):
                    return v.replace("/", "\\") if v else v
                if isinstance(v, dict):
                    return {k: _bs(x) for k, x in v.items()}
                return [_bs(x) for x in v] if isinstance(v, list) else v
            dos_mapping = {k: _bs(v) for k, v in mapping.items()}

        # Builtin tool phases (tool value "internal"): the builder runs
        # the operation itself — no external executable, no phase render.
        # Commands are dispatched INDIVIDUALLY (user directive): a phase
        # may mix cmder_ctrl IPC and write_file calls in any order.
        first_expanded = expanded_cmd_list[0] if expanded_cmd_list else []
        builtin_names = ("cmder_ctrl", BUILTIN_TOOL_VALUE, "write_file")
        if first_expanded and first_expanded[0] in builtin_names:
            # a phase may MIX builtin commands with normal tool commands:
            # builtins run here; the rest fall through to the regular
            # render path below
            remaining: list = []
            for op_tokens in expanded_cmd_list:
                op_name = op_tokens[0] if op_tokens else ""
                if op_name not in builtin_names:
                    remaining.append(op_tokens)
                    continue
                if op_name == "write_file" or tool_types.get("write_file") == "internal" and op_name == "write_file":
                    # ---- write_file: [<opts>, name, line, line, ...]
                    newline, py_enc, verbose = "\r\n", "mbcs", False
                    rest = list(op_tokens[1:])
                    while rest and rest[0].startswith("--"):
                        opt = rest.pop(0)
                        if opt == "--dos":
                            newline = "\r\n"
                        elif opt == "--unix":
                            newline = "\n"
                        elif opt == "--ansi":
                            py_enc = "mbcs"
                        elif opt == "--utf8":
                            py_enc = "utf-8"
                        elif opt == "--verbose":
                            verbose = True
                    raw_name = str(rest[0]) if rest else ""
                    # the file NAME may reference definitions/sources
                    # ({link_rsp}) — render through dos_mapping like the
                    # write_file args are FINAL text (preprocess
                    # contract): no evaluation here — only the \\n
                    # escape normalization (mechanical) below
                    name = str(raw_name)
                    lines_out = []
                    # NO LINE SPLIT (user directive 2026-12-13):
                    # each token is written VERBATIM as one line — no
                    # \n interpretation of any kind (a token carrying
                    # "out\nthello.exe" is ONE line). Multi-line
                    # content = multiple tokens (token = line) or real
                    # newlines already present in the token.
                    for tok in rest[1:]:
                        if isinstance(tok, list):
                            # token 内部可能带真换行（TOML 单转义 \n
                            # 装载产物）——写出前归一为 newline 形态
                            # （--dos → CRLF）：rsp 的多行内容由此而来
                            lines_out.extend(
                                str(t).replace("\r\n", "\n").replace(
                                    "\n", newline)
                                for t in tok)
                        else:
                            lines_out.append(
                                str(tok).replace("\r\n", "\n").replace(
                                    "\n", newline))
                    # content conversion is the AUTHOR's decision
                    # (DOSPATH(...) macro) — write_file only controls the
                    # file FORMAT (newline/encoding via options)
                    target = root / name  # project-root relative (CWD=c:\)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("w", encoding=py_enc, newline="") as f:
                        f.write(newline.join(lines_out) + newline)
                    log_path = root / log_rel
                    with log_path.open("a", encoding="utf-8",
                                       errors="replace") as lf:
                        lf.write(f"[{phase_name}] write_file: {target} "
                                 f"({len(lines_out)} lines, "
                                 f"{py_enc}/{'CRLF' if newline == chr(13)+chr(10) else 'LF'})\n")
                        if verbose:
                            lf.write(f"[{phase_name}] write_file: dos view "
                                     f"c:\\{_to_dos_paths(name)}\n")
                    continue
                # ---- cmder_ctrl IPC: execute|status|exit
                op = op_tokens[1] if len(op_tokens) > 1 else ""
                # MULTI-COMMAND form (user directive): every further argv
                # element is one command, and \\n INSIDE an element splits
                # more commands — all lines go into input.txt (the daemon
                # executes them line by line). Tokens are FINAL text
                # (preprocess contract) — only mechanical transforms:
                # the \n escape normalization + DOS slash form.
                cmd_lines: list[str] = []
                for tok in op_tokens[2:]:
                    r = str(tok)
                    # accept BOTH escape forms (user directive): TOML
                    # "\n" is a real newline, "\\n" is the literal
                    # backslash-n pair — normalize then split once
                    for part in r.replace("\n", "\n").split("\n"):
                        cmd_lines.append(_to_dos_paths(part))
                    # send marker: "." prefix per line — the daemon runs
                    # these WITHOUT output redirection (console only)
                    arg = "\n".join("." + ln for ln in cmd_lines)
                # arg is FINAL text (preprocess contract) — no
                # re-evaluation; daemon runs with CWD = project root
                # and writes IPC files
                # under <CWD>/cmder (cmder.c STATE_FILE = "cmder\state.txt")
                ipc_dir = root / "cmder"
                log_path = root / log_rel
                with log_path.open("a", encoding="utf-8", errors="replace") as lf:
                    lf.write(f"[{phase_name}] builtin: {op} {arg}\n")
                    lf.flush()
                _cmder_ipc(op, arg, ipc_dir, float(timeout))
            phases_run.append(phase_name)
            if not remaining:
                continue  # all-builtin phase: done
            # mixed phase: only the non-builtin commands still need the
            # regular render/execute path — RE-CLASSIFY (the builtin
            # first token made this look like a host phase; the real
            # leader may be dosbox -> DOS semantics with mount args)
            expanded_cmd_list = remaining
            # re-classify at PHASE level (same rule as the main path):
            # any remaining command launching a dos tool / dosbox makes
            # the rest DOS-side (script + sentinel protocol)
            def _is_dos_ref2(tok: str) -> bool:
                tok = str(tok)
                tbl = tool_tables.get(tok)
                if isinstance(tbl, dict):
                    return tok == "dosbox" or tbl.get("type") == "dos"
                for _tn, _t in tool_tables.items():
                    if not isinstance(_t, dict):
                        continue
                    _p = str(_t.get("path", ""))
                    if _p and (tok == _p or Path(tok).name == Path(_p).name):
                        return _tn == "dosbox" or _t.get("type") == "dos"
                return False
            is_dos = any(
                _is_dos_ref2((cmd[0] if isinstance(cmd, list) else cmd))
                for cmd in expanded_cmd_list if cmd)

        # Phase composition (§7.3 + multi-source ext):
        # - DOS phases: keep argv shape [dosbox, -c, cmd, ...] — the DOS
        #   branch folds -c pairs (per-command fanout from {#repeat} works
        #   on the -c argument strings)
        # - native phases: argv tokens join into command lines; user
        #   multi-command elements (full command strings starting with a
        #   tool name) each run separately
        cmd_list = expanded_cmd_list  # single source for both branches
        if is_dos:
            if _dosbox_is_host_fake(root, kit_root, tools):
                # host fake (test .bat): the fake needs its FULL argv to
                # record it and execute the -c commands itself; -c inner
                # commands get QUOTED so '&&' survives cmd parsing
                rendered = []
                for raw in cmd_list:
                    # tokens are FINAL text (load-time contract): no
                    # re-evaluation here, only assembly + DOS form
                    out_tokens: list[str] = []
                    i = 0
                    while i < len(raw):
                        tok = raw[i]
                        if tok == "-c" and i + 1 < len(raw):
                            inner = raw[i + 1]
                            inner_list = (inner if isinstance(inner, list)
                                          else [inner])
                            for ic in inner_list:
                                # DOS path form for inner commands too;
                                # NO manual quoting — list argv lets the
                                # CRT handle space-containing elements
                                out_tokens += ["-c", _to_dos_paths(ic)]
                            i += 2
                        else:
                            out_tokens.extend(inner if isinstance((inner := tok), list)
                                              else [inner])
                            i += 1
                    rendered.append(out_tokens)  # TOKEN LIST (no join)
            else:
                # real DOSBox: the builder itself launches DOSBox (§6.3),
                # so ONLY the inner -c commands go into the script — never
                # the dosbox executable (nesting DOSBox in DOSBox is a
                # serious error)
                rendered = []
                for raw in cmd_list:
                    # tokens are FINAL text (preprocess contract): no
                    # re-evaluation — only assembly + DOS slash form.
                    # The tool-reference expansion put the mount pairs
                    # in the command ([dosbox.path, "-c", "mount ...",
                    # ..., "-c", <dos cmd>]): mount pairs are HOST
                    # arguments (the builder's launch below already
                    # carries [tools.dosbox].args) — they do NOT go
                    # into the DOS script; only real DOS commands do.
                    rest = list(raw[1:])  # skip the dosbox token
                    i = 0
                    while i < len(rest):
                        tok = rest[i]
                        if tok == "-c" and i + 1 < len(rest):
                            inner = rest[i + 1]
                            inner_list = (inner if isinstance(inner, list)
                                          else [inner])
                            for ic in inner_list:
                                if str(ic).lstrip().lower().startswith(
                                        "mount "):
                                    continue  # host arg — not a DOS command
                                rendered.extend([_to_dos_paths(ic)])
                            i += 2
                        else:
                            tok_list = tok if isinstance(tok, list) else [tok]
                            rendered.extend(
                                _to_dos_paths(t) for t in tok_list)
                            i += 1
                # daemon = a DOS tool that runs LONG (blocking the script
                # until dos_exit): the toolchain's own exe path appearing
                # in the rendered script lines (slash-normalized), or an
                # explicit DOS `start` (detach semantics)
                import re as _re
                daemon_exe = str(define_map.get(tc_id, "")).replace(
                    "/", "\\")
                while "\\\\" in daemon_exe:
                    daemon_exe = daemon_exe.replace("\\\\", "\\")
                daemon_launch = any(
                    _re.search(r"(?i)\bstart\s+\S*\.exe", c)
                    or (daemon_exe and
                        daemon_exe.lower() in c.replace("/", "\\").lower())
                    for c in rendered)

        else:
            # host phases: definitions are already concrete in the expanded
            # copy — render from it (no DOS-side forms needed)
            daemon_launch = False  # host phases never launch a daemon
            cmd_list = expanded_cmd_list
            tool_names = set()
            for tp in tools.values():
                if isinstance(tp, str) and tp:
                    tool_names.add(Path(tp.split(" ", 1)[0]).name.lower())
            # new [tools.X] layout: paths live in tool_tables, not in
            # the legacy tools strings — without these the multi-command
            # grouping never fires and a {#repeat} fanout collapses into
            # ONE concatenated command line. Both the KEY (barename used
            # as argv[0]) and the exe file name are registered.
            for name, tbl in tool_tables.items():
                tool_names.add(name.lower())
                p = tbl.get("path")
                if isinstance(p, str) and p:
                    tool_names.add(Path(p.split(" ", 1)[0]).name.lower())
            # TOKEN-LIST groups (host branch runs them as list argv —
            # no shell tokenization, no -c quoting anywhere)
            groups: list[list[str]] = []
            current: list[str] = []
            for raw in cmd_list:
                # raw is a list of FINAL argv tokens (preprocess
                # contract) — no re-evaluation, just assembly
                first_tok = raw[0] if raw else ""
                rendered_first = Path(str(first_tok)).name.lower()
                is_command_line = (len(raw) > 1 and rendered_first in tool_names)
                if is_command_line:
                    if current:
                        groups.append(current)
                        current = []
                    groups.append([str(t) for t in raw])
                else:
                    current.extend(str(t) for t in raw)
            if current:
                groups.append(current)
            rendered = groups
        # resolve EVERY command's executable to an absolute path ([tools]
        # paths are sdk-root-relative; the precheck guarantees existence).
        # DOS phases keep DOS-view paths (d:\tools\...): the exe runs
        # INSIDE the box where the sdk-relative form is already correct,
        # and a host absolute path is meaningless there.
        resolved_elements: list[list[str]] = []
        for element in rendered:
            # '' tokens vanish (user directive): they come from
            # blank-string substitution ({strings_flag} = "") splitting
            # into consecutive spaces — DOS has no empty argument
            toks = ([t for t in element if str(t)]
                    if isinstance(element, list)
                    else [t for t in element.split(" ") if t])
            if is_dos and not _dosbox_is_host_fake(root, sdk_dir, tools):
                resolved_elements.append([str(t) for t in toks])
                continue
            exe = str(toks[0]) if toks else ""
            tok_path = Path(exe)
            if not tok_path.is_absolute():
                # barename first: the definition namespace may give the
                # full tool path (nasm -> tools/nasm/nasm.exe)
                bare = define_map.get(exe)
                rp = _resolve_tool_path(root, sdk_dir, bare) if bare else None
                if rp is None or not rp.is_file():
                    rp = _resolve_tool_path(root, sdk_dir, exe)
                if rp is not None and rp.is_file():
                    toks = [str(rp)] + [str(t) for t in toks[1:]]
            resolved_elements.append([str(t) for t in toks])
        rendered = resolved_elements
        phases_run.append(phase_name)
        # Ensure the output directory exists before ANY phase runs — DOS
        # linkers can't create parent dirs, and phases are user-named
        # (dos_execute etc.), so the old link-only check missed them
        output_rel = mapping.get("output", cfg_data["build"]["output"])
        output_path = root / output_rel
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            _run_phase(
                root=root,
                phase_name=phase_name,
                rendered=rendered,
                tools=tools,
                build_dir=build_dir,
                log_rel=log_rel,
                sentinels=sentinels,
                timeout=timeout,
                sdk_dir=kit_root,
                is_dos_phase=is_dos,
                tc_id=tc_id,
                tool_types=tool_types,
                tool_tables=tool_tables,
                define_map=define_map,
                daemon_launch=daemon_launch,
            )
        except CrodevError:
            # a failed phase must not leave the daemon hanging (user
            # directive): run the exit phase (dos_exit) before failing —
            # it shuts the daemon down, which closes the box via the
            # user's own trailing -c exit
            if "dos_exit" in frozen_phases and phase_name != "dos_exit":
                try:
                    _cmder_ipc("exit", "", root / "cmder", float(timeout))
                except CrodevError:
                    pass  # best effort — the original error still wins
            raise

    # step 9: sentinel verdict (§6.4)
    result = judge_sentinels(sentinels, log_path=log_path)
    if not result.success:
        assert result.error is not None
        if result.log_content:
            # §12: 构建失败必须打印 build.log 内容或路径
            print("----- build.log -----", flush=True)
            print(result.log_content, flush=True)
            print("---------------------", flush=True)
        raise result.error

    # SUCCESS: also print the full build.log (user: 自动把build.log输出来，再总结)
    if log_path.is_file():
        try:
            log_content = log_path.read_text(encoding="utf-8", errors="replace")
            if log_content:
                print("----- build.log -----", flush=True)
                print(log_content, flush=True)
                print("---------------------", flush=True)
        except OSError:
            pass

    out_path = root / mapping.get("output", cfg_data["build"]["output"])
    size = out_path.stat().st_size if out_path.is_file() else 0
    print(f"build ok: {' → '.join(phases_run)}")
    print(f"output: {out_path} ({size} bytes)")
    return {"ok": True, "phases": phases_run, "output": str(out_path), "size": size}


def _build_mapping(cfg_data: dict, model: dict,
                   define_map: dict | None = None) -> dict:
    """Build the placeholder mapping for render_command (§7.3).

    Contract values may themselves reference definitions
    (main_obj = "{obj_dir}/main.obj") — when define_map is given, value-
    internal references resolve from it (single pass, no recursion:
    definition values are already fully expanded)."""
    from dosforge.phase import PLACEHOLDER_RE
    # Project-level values
    b = cfg_data["build"]
    src = cfg_data.get("sources", {})
    model_tbl = cfg_data.get("model", {})
    model_assets = dict(model_tbl.get("assets", {}))
    # assets flattened into [model] (user layout: no [model.assets] subtable)
    for k in ("start_obj", "runtime_lib", "main_obj", "user_lib"):
        if k not in model_assets and isinstance(model_tbl.get(k), str):
            model_assets[k] = model_tbl[k]

    def _expand(v):
        if not isinstance(v, str) or define_map is None:
            return v
        return PLACEHOLDER_RE.sub(
            lambda mm: define_map.get(mm.group(2), mm.group(0)), v)

    # contract keys: EMPTY source values must NOT shadow define_map
    # (entry lives in [sources]; b.get("entry") is '' and the '' would
    # overwrite the real value in the eval_map merge that follows)
    def _nz(expanded, fallback):
        return expanded if expanded else fallback

    entry_expanded = _expand(b.get("entry", ""))
    entry_dm = (define_map or {}).get("entry", "")
    mapping = {
        "entry": _nz(entry_expanded, entry_dm),
        "obj": _expand(b.get("obj", "")),
        "output": _expand(b.get("output", "")),
        "map": _expand(b.get("map", "")),
        "main_obj": _expand(model_assets.get("main_obj", b.get("main_obj", ""))),
        "obj_dir": _expand(b.get("obj_dir", "build")),
        "build_dir": _expand(b.get("obj_dir", "build")),  # alias {build_dir}
        "main_src": _expand(b.get("main_src", "")),
        "log": _expand(b.get("log", "build/build.log")),
        "start_obj": _expand(model_assets.get("start_obj", "")),
        "runtime_lib": _expand(model_assets.get("runtime_lib", "")),
        "user_lib": _expand(model_assets.get("user_lib", "")),
        "extra_libs": src.get("extra_libs", []),
        "asm_sources": src.get("asm_sources", []),
        "c_sources": src.get("c_sources", []),
        "asm_objs": expand_sources(src).get("asm_objs", []),
        "c_objs": expand_sources(src).get("c_objs", []),
    }
    # every other [sources] key is a user definition too — but they
    # already went through expand_defines (joined the evaluation chain),
    # so define_map carries their FINAL values; nothing to do here
    # [build] scalar keys are user definitions too (main = "main.c"
    # alongside entry/obj_dir) — render-time references need them
    for k, v in b.items():
        if isinstance(v, str) and k not in mapping:
            mapping[k] = _expand(v)
    return mapping


def _resolve(root: Path, rel: str) -> Path:
    """Resolve a path relative to project root, supporting both / and \\."""
    p = Path(rel)
    if p.is_absolute():
        return p
    return root / p


