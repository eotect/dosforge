"""Build orchestration (contract §10.1) — the validation chain, then
phase execution.

Order per §10.1:
  1. load + validate crodev.toml            (schema, version)
  2. load toolchain + model configs         (hash-verified)
  3. check frozen [toolchain.tools] /
     [model.assets] / [model.phases] match current configuration
  4. validate template model_marker
  5. validate path policy (ASCII/8.3/spaces)
  6. validate asset existence + hashes
  7. clear sentinels
  8. execute phases in frozen order — assemble natively, link/run
     inside DOSBox-X with a generated sentinel-protocol script
  9. judge result from sentinels (§6.4) — never from DOSBox exit codes
 10. success: artifacts already in place; failure: raise with build.log

Read-only guarantee (§15): build NEVER writes crodev.toml.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from crodev.assets import sha256_file, verify_assets, verify_config_hash
from crodev.config import ProjectConfig, default_kit_root, load_project, load_toolchain, load_model, merge_configs
from crodev.dosbox import render_script, run_dosbox
from crodev.errors import CrodevError
from crodev.pathpolicy import check_path_policy
from crodev.phase import render_command
from crodev.sentinel import SentinelSet, judge_sentinels
from crodev.template import check_model_marker

import re as _re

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
    for list_name, objs_name in (("asm_sources", "asm_objs"),
                                 ("c_sources", "c_objs")):
        objs = []
        for f in out.get(list_name, []):
            stem = Path(f).stem
            objs.append(f"{obj_dir}/{stem}.obj")
        out[objs_name] = objs
    return out


def _build_mapping(cfg: ProjectConfig, model: dict) -> dict[str, str]:
    data = cfg.data
    assets = _nested(data, "model", "assets")
    mapping = {
        "entry": data["build"]["entry"],
        "obj": data["build"]["obj"],
        "output": data["build"]["output"],
        "log": data["build"]["log"],
        "start_obj": assets.get("start_obj", ""),
        # main_obj: kit asset when precompiled, OR a build product of the
        # compile phase (project-relative) — [build].main_obj overrides
        "main_obj": data["build"].get("main_obj") or assets.get("main_obj", ""),
        "runtime_lib": assets.get("runtime_lib", ""),
        "user_lib": assets.get("user_lib", ""),
    }
    if "map" in data["build"]:
        mapping["map"] = data["build"]["map"]
    # user-editable [sources] lists -> derived object lists (§7.3 ext)
    obj_dir = data["build"].get("obj_dir", "build")
    mapping["obj_dir"] = obj_dir
    mapping["main_src"] = data["build"].get("main_src", "main.c")
    mapping.update(expand_sources(data.get("sources", {}), obj_dir=obj_dir))
    return mapping


def _resolve(base: Path, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else base / p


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
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


TOOL_OPTION_KEYS = {"dosbox_args"}  # [tools] options, not executables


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


def _phase_is_dos(cmd_list: list, tools: dict) -> bool:
    """True when the phase's tool alias resolves to the dosbox tool."""
    dosbox = tools.get("dosbox")
    if not cmd_list or not dosbox:
        return False
    return Path(str(cmd_list[0]).split(" ", 1)[0]).name.lower() == Path(dosbox).name.lower()


def _dosbox_is_host_fake(root: Path, sdk_dir: Path | None, tools: dict) -> bool:
    """A .bat dosbox is a host-side fake (mock-kit test contract): it runs
    the generated script directly on the host, so paths stay host-style."""
    dosbox = tools.get("dosbox")
    if not dosbox:
        return False
    p = Path(dosbox)
    if not p.is_absolute() and sdk_dir:
        p = _resolve_tool_path(root, sdk_dir, dosbox)
    return p.suffix.lower() == ".bat"


@dataclass
class BuildResult:
    success: bool
    phases_run: list[str]
    log_path: Path | None = None


def run_build(root: Path | str) -> BuildResult:
    root = Path(root)
    cfg = load_project(root)  # steps 1 (§10.1)

    kit_root = _resolve(root, cfg.data.get("kit_root") or default_kit_root())
    toolchain = load_toolchain(kit_root, cfg.toolchain_id)
    model = load_model(kit_root, cfg.toolchain_id, cfg.model_id)

    # step 2: config_hash verification against the SDK files (§4.3, §11)
    from crodev.config import resolve_sdk_dir
    sdk_dir = resolve_sdk_dir(kit_root)
    tc_path = sdk_dir / "toolchains" / cfg.toolchain_id / "toolchain.toml"
    m_path = sdk_dir / "toolchains" / cfg.toolchain_id / "models" / f"{cfg.model_id}.toml"
    verify_config_hash(tc_path, cfg.data["toolchain"]["config_hash"])
    verify_config_hash(m_path, cfg.data["model"]["config_hash"])

    # step 3: [model.phases] is the USER's build composition (crodev.toml
    # is the per-project source of truth, §4.3) — init copies the kit's
    # phases as a starting point; afterwards users own them and may extend
    # (multi-source placeholders etc.). No drift enforcement on phases:
    # tool/asset integrity is protected by config_hash + sha256 checks.
    frozen_phases = _nested(cfg.data, "model", "phases")

    # step 3.5: tool availability precheck — fail EARLY with a named-file
    # error instead of a bare OS error mid-phase (user-reported issue)
    _check_tools_available(root, sdk_dir, _nested(cfg.data, "toolchain", "tools"))

    # step 4: template marker (§9.2, §11); template.path is sdk-root-relative
    template_rel = model["template"]["path"]
    check_model_marker(sdk_dir / template_rel, model["template"]["model_marker"])

    # step 5: path policy (§4.2 [path], §11)
    path_cfg = cfg.data.get("path", {})
    check_path_policy(
        root,
        require_ascii=path_cfg.get("require_ascii", True),
        require_short=path_cfg.get("require_short", True),
        forbid_spaces=path_cfg.get("forbid_spaces", True),
    )

    # step 6: asset existence + hashes (§11) — assets may live in kit or project
    assets = dict(_nested(cfg.data, "model", "assets"))
    asset_hashes = model.get("assets", {}).get("hashes", {})
    assets["hashes"] = {
        k: v for k, v in asset_hashes.items()
    }
    _verify_assets_flexible(root, kit_root, assets)

    # step 7: clear sentinels (§10.1)
    sent_cfg = cfg.data["build"]["sentinels"]
    mapping = _build_mapping(cfg, model)
    build_dir = _resolve(root, cfg.data["build"]["obj"]).parent
    build_dir.mkdir(parents=True, exist_ok=True)
    # §4.2: sentinel paths are relative to the build directory — the DOS-side
    # script runs with build/ as its working directory
    sentinels = SentinelSet(
        ok=build_dir / sent_cfg["ok"],
        err=build_dir / sent_cfg["err"],
        exitcode=build_dir / sent_cfg["exitcode"],
    )
    sentinels.clear()
    log_rel = cfg.data["build"]["log"]
    log_path = root / log_rel
    # truncate the log ONCE per build, before any phase header — the DOS
    # script appends (never truncates), so all command lines accumulate
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("", encoding="utf-8", errors="replace")
    timeout = cfg.data["build"]["timeout_seconds"]
    tools = _nested(cfg.data, "toolchain", "tools")

    phases_run: list[str] = []
    for phase_name, cmd_list in frozen_phases.items():  # frozen = executable argv
        # real DOSBox renders placeholder VALUES as DOS drive paths
        # (C: = project root, D: = sdk root); host fakes keep host paths.
        # Compute the render mapping BEFORE the {#repeat} fanout so
        # placeholder substitution happens exactly once with mapped values.
        dos_mapping = mapping
        obj_dir = cfg.data["build"].get("obj_dir", "build")
        if _phase_is_dos(cmd_list, tools) and not _dosbox_is_host_fake(root, sdk_dir, tools):
            def _p2d(v: str, *, sdk_file: bool) -> str:
                if not v:
                    return v
                p = Path(v)
                if p.is_absolute():
                    base = sdk_dir if sdk_file else root
                    drive = "d:" if sdk_file else "c:"
                    try:
                        rel = p.relative_to(base)
                        return drive + "\\" + str(rel).replace("/", "\\")
                    except ValueError:
                        return v
                return ("d:" if sdk_file else "c:") + "\\" + v.replace("/", "\\")
            dos_mapping = dict(mapping)
            sdk_lists = ("start_obj", "runtime_lib", "user_lib",
                         "extra_libs")
            def _prel(x: str, *, from_root: bool) -> str:
                # DOS tlink chokes on long drive paths; the script's CWD is
                # c:\<obj_dir>. from_root=True: source files at the project
                # root -> "..\name". from_root=False: obj_dir contents ->
                # bare names; out/ files -> "..\out\...".
                base = root / obj_dir
                pth = Path(x)
                if pth.is_absolute():
                    try:
                        rel = pth.relative_to(base)
                        return str(rel).replace("/", "\\")
                    except ValueError:
                        pass
                    try:
                        rel = pth.relative_to(root)
                        return "..\\" + str(rel).replace("/", "\\")
                    except ValueError:
                        return x
                if from_root:
                    return "..\\" + x.replace("/", "\\")
                # project-relative value: bare filename (no separator) ->
                # obj_dir content (build product) -> keep bare. First
                # component == obj_dir -> strip it. Anything else (out/...)
                # is project-root-relative -> "..\" prefix.
                norm = x.replace("/", "\\")
                if "\\" not in norm:
                    return norm
                first = norm.split("\\", 1)[0]
                if first.lower() == obj_dir.lower():
                    return norm.split("\\", 1)[1]
                return "..\\" + norm

            SRC_KEYS = {"asm_sources", "c_sources", "main_src", "entry"}
            OBJ_KEYS = {"asm_objs", "c_objs", "obj", "main_obj"}
            for k, v in list(dos_mapping.items()):
                if not v:
                    continue
                if k in sdk_lists:
                    dos_mapping[k] = (_p2d(v, sdk_file=True)
                                      if isinstance(v, str) else
                                      [_p2d(x, sdk_file=True) for x in v])
                elif k in SRC_KEYS:
                    dos_mapping[k] = (_prel(v, from_root=True)
                                      if isinstance(v, str) else
                                      [_prel(x, from_root=True) for x in v])
                elif k in OBJ_KEYS or k in ("output", "map"):
                    dos_mapping[k] = (_prel(v, from_root=False)
                                      if isinstance(v, str) else
                                      [_prel(x, from_root=False) for x in v])
        # Phase composition (§7.3 + multi-source ext):
        # - DOS phases: keep argv shape [dosbox, -c, cmd, ...] — the DOS
        #   branch folds -c pairs (per-command fanout from {#repeat} works
        #   on the -c argument strings)
        # - native phases: argv tokens join into command lines; user
        #   multi-command elements (full command strings starting with a
        #   tool name) each run separately
        if _phase_is_dos(cmd_list, tools):
            expanded: list[str] = []
            for raw in cmd_list:
                rc = render_command(str(raw), dos_mapping)
                expanded.extend(rc if isinstance(rc, list) else [rc])
            rendered = expanded
        else:
            tool_names = set()
            for tp in tools.values():
                if isinstance(tp, str) and tp:
                    tool_names.add(Path(tp.split(" ", 1)[0]).name.lower())
            groups: list[str] = []
            current: list[str] = []
            for raw in cmd_list:
                rc = render_command(str(raw), dos_mapping)
                pieces = rc if isinstance(rc, list) else [rc]
                first_tok = str(raw).split(" ", 1)[0]
                rendered_first = Path(first_tok).name.lower()
                is_command_line = (" " in str(raw).strip()
                                   and rendered_first in tool_names)
                if is_command_line:
                    if current:
                        groups.append(" ".join(current))
                        current = []
                    groups.extend(pieces)
                else:
                    current.extend(pieces)
            if current:
                groups.append(" ".join(current))
            rendered = groups
        # resolve EVERY command's executable to an absolute path ([tools]
        # paths are sdk-root-relative; the precheck guarantees existence)
        resolved_elements: list[str] = []
        for element in rendered:
            exe = element.split(" ", 1)[0]
            tok_path = Path(exe)
            if not tok_path.is_absolute():
                rp = _resolve_tool_path(root, sdk_dir, exe)
                if rp.is_file():
                    rest = element[len(exe):]
                    element = str(rp) + rest
            resolved_elements.append(element)
        rendered = resolved_elements
        phases_run.append(phase_name)
        _run_phase(
            root=root,
            phase_name=phase_name,
            rendered=rendered,
            tools=tools,
            build_dir=build_dir,
            log_rel=log_rel,
            sentinels=sentinels,
            timeout=timeout,
            sdk_dir=sdk_dir,
        )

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

    return BuildResult(success=True, phases_run=phases_run, log_path=log_path)


def _verify_assets_flexible(project_root: Path, kit_root: Path, assets: dict) -> None:
    """Verify assets that may live under the kit (absolute or kit-relative)
    or the project. Tries project-relative first, then kit-relative."""
    hashes = assets.get("hashes", {})
    for name, rel in assets.items():
        if name == "hashes" or not isinstance(rel, str):
            continue
        candidate = Path(rel)
        path = candidate if candidate.is_absolute() else project_root / candidate
        if not path.is_file():
            path = kit_root / candidate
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


def _to_dos_paths(cmdline: str) -> str:
    """Normalize every X:/rest drive path in a command line to X:\rest.

    cmd's copy and redirection reject forward slashes in drive paths, while
    switches like /b /y carry no drive colon and are left untouched.
    """
    return _re.sub(
        r"(?i)\b([a-z]):(/[^\s+&|]*)",
        lambda m: m.group(1) + ":" + m.group(2).replace("/", "\\"),
        cmdline,
    )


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
) -> None:
    """Execute one phase. Native phases run via cmd; DOS phases run the
    generated sentinel-protocol script inside the configured dosbox."""
    if not rendered:
        return

    # A phase is DOS-side when its first token is the dosbox tool
    dosbox = tools.get("dosbox")
    first = rendered[0]
    is_dos = dosbox and Path(first.split(" ", 1)[0]).name.lower() in (
        Path(dosbox).name.lower(),
    ) or (first == dosbox)

    if is_dos:
        # resolve the dosbox executable first (host path)
        if Path(dosbox).is_absolute():
            dosbox_abs = Path(dosbox)
        else:
            dosbox_abs = _resolve_tool_path(root, sdk_dir, dosbox) \
                if sdk_dir else _resolve(root, dosbox)

        # §6.3 mount semantics: C: = project root, D: = sdk root. Real
        # DOSBox-X gets DOS drive paths inside the script; host-side fake
        # dosbox implementations (a .bat, per the mock-kit test contract)
        # execute the script directly on the host and need host paths.
        is_host_fake = dosbox_abs.suffix.lower() == ".bat"
        if is_host_fake:
            inner_cmds = [_to_dos_paths(t) for t in rendered[1:]]
        else:
            # real DOSBox: path VALUES were already mapped at render time
            # (mapping entries are individual paths, not free text) — the
            # only residual job here is drive-path slash normalization
            inner_cmds = [_to_dos_paths(t) for t in rendered[1:]]

        # fold "-c X" pairs into plain commands for the generated script
        cmds: list[str] = []
        i = 0
        while i < len(inner_cmds):
            tok = inner_cmds[i]
            if tok == "-c" and i + 1 < len(inner_cmds):
                cmds.append(inner_cmds[i + 1])
                i += 2
            elif i == 0:
                i += 1  # dosbox option (e.g. another flag), not a command
            else:
                cmds.append(tok)
                i += 1

        script = build_dir / f"{phase_name}.bat"
        workdir = str(root) if is_host_fake else "c:\\"
        dos_log = Path(log_rel).name
        # user directive: log the command line from the Python side too
        with open(root / log_rel, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"[{phase_name}] cmd: {subprocess.list2cmdline(rendered)}\n")
        # the script itself echoes each inner command into the log
        script.write_text(
            render_script(cmds, sentinels={"ok": sentinels.ok.name, "err": sentinels.err.name,
                                           "exitcode": sentinels.exitcode.name},
                          log=dos_log, workdir=workdir,
                          use_rsp=not is_host_fake),
            encoding="utf-8", newline="",
        )
        mounts = [("c", root)]
        if not is_host_fake and sdk_dir:
            mounts.append(("d", sdk_dir))
        # real DOSBox only sees mounted drives: invoke the script via its
        # DOS path (c:\build\<phase>.bat); host fakes take the host path
        dos_script = None
        if not is_host_fake:
            rel = script.relative_to(root)
            dos_script = "c:" + "\\" + str(rel).replace("/", "\\")
        # tool-level DOSBox options (e.g. a -conf pointing at the user's
        # dosbox-x config — without it dosbox-x may prompt for a workdir)
        extra_args = _split_args(tools.get("dosbox_args", "")) \
            if tools.get("dosbox_args") else None
        run_dosbox(
            dosbox_path=dosbox_abs,
            mounts=mounts,
            script_path=script,
            timeout_seconds=timeout,
            dos_script_path=dos_script,
            extra_args=extra_args,
        )
        return

    # native phase: each rendered element is one full command line (multi-
    # command phases fan out per source list); run them in sequence.
    # cmd requires backslash drive paths (redirect targets especially).
    log_path = root / log_rel
    log_path.parent.mkdir(parents=True, exist_ok=True)
    for cmd_no, element in enumerate(rendered, 1):
        argv: list[str] = []
        for part in _split_args(element):
            argv.append(_to_dos_paths(part))
        # user directive: every executed command goes to build.log BEFORE
        # the run, so a failing command is always in the log
        with open(log_path, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"[{phase_name}] cmd: {subprocess.list2cmdline(argv)}\n")
        try:
            proc = subprocess.run(
                argv,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                cwd=str(root), timeout=timeout,
            )
        except FileNotFoundError as exc:
            # §12: never leak a bare OS error — name the executable
            raise CrodevError("BUILD", 6,
                              f"native phase {phase_name!r}: executable not found: {argv[0]}",
                              file=str(argv[0]),
                              hint="check [toolchain.tools] paths (sdk-root-relative "
                                   "per sdk/README.md) and run 'crodev upgrade-model-config' "
                                   "after fixing") from exc
        with open(log_path, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"[{phase_name}] rc={proc.returncode}\n{proc.stdout}{proc.stderr}\n")
        if proc.returncode != 0:
            sentinels.write_failure(exitcode=proc.returncode)
            raise CrodevError("BUILD", proc.returncode,
                              f"native phase {phase_name!r} command {cmd_no} failed "
                              f"(rc={proc.returncode})",
                              file=str(log_path),
                              hint="inspect the build log printed above")


def _split_args(cmdline: str) -> list[str]:
    """Split a command line respecting double quotes."""
    import shlex
    try:
        return shlex.split(cmdline, posix=False)
    except ValueError:
        return cmdline.split()
