"""CLI command implementations (contract §10).

Thin orchestration over the builder/config layers:
    run_build   — full validation chain + phase execution (§10.1)
    run_command — build, then execute the run phase if one is frozen
    run_clean   — remove build outputs; NEVER writes crodev.toml (§15)
    run_verify  — §11 validation checks WITHOUT building; returns a list
                  of problem strings ([] = healthy)

All failures raise CrodevError with actionable codes; verify collects
problems instead of raising so users see everything wrong at once.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from dosforge.builder import run_build
from dosforge.config import default_kit_root, load_project, load_toolchain
from dosforge.errors import CrodevError


def run_clean(root: Path | str) -> None:
    """Remove build outputs (build/, output dir). Read-only on crodev.toml."""
    root = Path(root)
    # build dir: [build].obj_dir when a project file exists (NEW layout;
    # legacy [build].obj's parent honoured as fallback)
    build_dir = root / "build"
    if (root / "crodev.toml").is_file():
        try:
            cfg = load_project(root)
            b = cfg.data["build"]
            if "obj_dir" in b:
                build_dir = root / str(b["obj_dir"])
            elif "obj" in b:
                build_dir = (root / str(b["obj"])).parent
        except CrodevError:
            pass  # unparseable project: fall back to conventional build/
    if build_dir.is_dir():
        try:
            shutil.rmtree(build_dir)
        except PermissionError as e:
            print(f"warning: could not remove {build_dir}: {e}", file=sys.stderr)
            print("hint: ensure no DOSBox processes are still running", file=sys.stderr)

    # output dir: [build].out_dir (NEW layout) or parent of [build].output
    if (root / "crodev.toml").is_file():
        try:
            cfg = load_project(root)
            b = cfg.data["build"]
            out_dir = None
            if "out_dir" in b:
                out_dir = root / str(b["out_dir"])
            else:
                out = b.get("output")
                if out:
                    out_dir = (root / str(out)).parent
            if out_dir and out_dir.is_dir() and out_dir != root:
                try:
                    shutil.rmtree(out_dir)
                except PermissionError as e:
                    print(f"warning: could not remove {out_dir}: {e}", file=sys.stderr)
        except CrodevError:
            pass


def _toml_value(v) -> str:
    """Serialize one Python value as a TOML literal."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    s = str(v)
    # control chars (newline/tab/CR) must stay ESCAPED inside basic
    # strings — a bare newline inside quotes is ILLEGAL TOML
    s = (s.replace("\\", "\\\\").replace('"', '\\"')
          .replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r"))
    if '"' in s and "'" not in s and "\n" not in s:
        return f"'{s}'"
    return '"' + s + '"'


def _toml_table(name: str, data: dict, lines_out: list[str]) -> None:
    """Emit one TOML table (flat: str/int/bool/list values only)."""
    lines_out.append(f"[{name}]")
    for k, v in data.items():
        if isinstance(v, dict):
            _toml_table(f"{name}.{k}", v, lines_out)
        else:
            lines_out.append(f"{k} = {_toml_value(v)}")
    lines_out.append("")


def run_resolve(root: Path | str, *, kit_root: Path | str | None = None) -> str:
    """Resolve the project configuration to its FINAL form (user
    directive): every definition and phase command fully evaluated at
    load time. Returns the resolved config as TOML text — written back
    as crodev.toml it is self-contained (no references left) and builds
    identically.
    """
    from dosforge.builder import resolve_config
    root = Path(root)
    cfg_data, define_map, resolved_phases = resolve_config(root, kit_root)

    from dosforge.phase import evaluate as _eval
    out: list[str] = []
    # scalar header tables in file order with definitions RESOLVED
    # (evaluate — same engine as load time); then resolved phases
    skip = {"build", "sources"}
    for key, val in cfg_data.items():
        if key in skip:
            continue
        if not isinstance(val, dict):
            # top-level scalar (schema_version) — emit verbatim
            out.append(f"{key} = {_toml_value(val)}")
            out.append("")
            continue

        def _resolve_val(v):
            if isinstance(v, dict):
                return {kk: _resolve_val(vv) for kk, vv in v.items()}
            if isinstance(v, list):
                return [_resolve_val(x) for x in v]
            if isinstance(v, str):
                return _eval(v, define_map)
            return v

        resolved_tbl = {k: _resolve_val(v) for k, v in val.items()}
        _toml_table(key, resolved_tbl, out)
    # [sources] with final values (from the evaluation chain)
    src_keys = cfg_data.get("sources", {})
    if src_keys:
        _toml_table("sources", {k: define_map[k] for k in src_keys
                                if k in define_map}, out)
    # [build] with resolved phases
    b = dict(cfg_data.get("build", {}))
    b.pop("phases", None)
    b_tbl = {k: (_eval(v, define_map) if isinstance(v, str) else v)
             for k, v in b.items() if not isinstance(v, dict)}
    _toml_table("build", b_tbl, out)
    for sub in ("sentinels", "defines", "hooks"):
        if sub in cfg_data.get("build", {}):
            sv = cfg_data["build"][sub]
            resolved_sub = {}
            for k, v in sv.items():
                resolved_sub[k] = (define_map.get(k, v) if sub == "defines"
                                   else _eval(v, define_map)
                                   if isinstance(v, str) else v)
            _toml_table(f"build.{sub}", resolved_sub, out)
    lines_out: list[str] = []
    for name, cmds in resolved_phases.items():
        rendered = []
        for toks in cmds:
            if len(toks) == 1 and (" " in toks[0] or "\\" in toks[0]):
                rendered.append(toks[0])  # legacy string command
            else:
                rendered.append(toks)
        lines_out.append((name, rendered))
    out.append("[build.phases]")
    for name, rendered in lines_out:
        out.append(f"{name} = {_toml_value(rendered)}")
    out.append("")
    return "\n".join(out)


def run_export(root: Path | str, dest: str, *,
               kit_root: Path | str | None = None,
               force: bool = False) -> Path:
    """`crodev export <file>`: write the FULLY EXPANDED config (the
    load-time evaluation result — every {ref} and macro final) to a new
    file. The exported file is self-contained: replacing crodev.toml
    with it builds identically (same contract as `resolve`, but to a
    file instead of stdout).

    Refuses to overwrite an existing file unless --force (§15: config
    writes are explicit user actions).
    """
    from dosforge.errors import CrodevError
    root = Path(root)
    dest_path = Path(dest)
    if not dest_path.is_absolute():
        dest_path = root / dest_path
    if dest_path.exists() and not force:
        raise CrodevError(
            "CFG", 15, f"export destination already exists: {dest_path.name}",
            file=str(dest_path),
            hint="choose another name, or pass --force to overwrite")
    text = run_resolve(root, kit_root=kit_root)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(text, encoding="utf-8", newline="\n")

    # schema-validate the EXPORT (the file claims to be a valid
    # crodev.toml — prove it at write time, not at next load)
    from dosforge.config import _load_toml, _validate_doc
    try:
        data = _load_toml(dest_path)
        _validate_doc(data, "crodev-2.0.json", dest_path)
    except CrodevError as exc:
        raise CrodevError(
            "CFG", 16, f"exported file failed schema validation: {exc.message}",
            file=str(dest_path),
            hint="this is a bug — the resolve output should always validate")
    print(f"export ok: {dest_path} "
          f"({len(text.splitlines())} lines, fully expanded)")
    return dest_path


def run_verify(root: Path | str, *, kit_root: Path | str | None = None) -> list[str]:
    """Run §11 checks without building; return human-readable problems."""
    root = Path(root)
    problems: list[str] = []

    try:
        cfg = load_project(root)
    except CrodevError as exc:
        return [str(exc)]

    if kit_root is None:
        kit_root = cfg.data.get("kit_root") or default_kit_root()
    kr = Path(kit_root)
    kit_root = kr.resolve() if kr.is_absolute() else (root / kr).resolve()

    # reuse the builder's early chain by re-importing its internals lightly:
    # full re-implementation here would drift, so run the same steps and
    # collect instead of raise.
    from dosforge.config import load_model, load_toolchain
    from dosforge.pathpolicy import check_path_policy
    from dosforge.template import check_model_marker

    try:
        toolchain = load_toolchain(kit_root, cfg.toolchain_id)
        model = load_model(kit_root, cfg.toolchain_id, cfg.model_id)
    except CrodevError as exc:
        problems.append(str(exc))
        return problems

    # template marker: only when the model declares [template] (not a
    # special section — absent = nothing to verify)
    template = model.get("template")
    if isinstance(template, dict) and template.get("path"):
        try:
            from dosforge.config import resolve_sdk_dir as _rsd
            check_model_marker(_rsd(kit_root) / template["path"],
                               template.get("model_marker", ""))
        except CrodevError as exc:
            problems.append(str(exc))

    # tool availability: same early diagnosis as build (§11, user-reported)
    try:
        from dosforge.builder import _check_tools_available
        from dosforge.config import resolve_sdk_dir as _rsd2
        _check_tools_available(root, _rsd2(kit_root),
                               cfg.data.get("toolchain", {}).get("tools", {}))
    except CrodevError as exc:
        problems.append(str(exc))

    path_cfg = cfg.data.get("path", {})
    try:
        check_path_policy(
            root,
            require_ascii=path_cfg.get("require_ascii", True),
            require_short=path_cfg.get("require_short", True),
            forbid_spaces=path_cfg.get("forbid_spaces", True),
        )
    except CrodevError as exc:
        problems.append(str(exc))

    return problems


def list_toolchain_ids(kit_root: Path | str | None) -> list[str]:
    """Discover toolchains: subdirectories of toolchains/ with a
    toolchain.toml inside (§5.1 layout). kit_root None -> sdk default."""
    from dosforge.config import resolve_sdk_dir
    base = resolve_sdk_dir(Path(kit_root) if kit_root else default_kit_root()) / "toolchains"
    if not base.is_dir():
        raise CrodevError("CFG", 5, f"toolchains directory not found: {base}",
                          file=str(base),
                          hint="the SDK layout must contain toolchains/<id>/toolchain.toml")
    return sorted(d.name for d in base.iterdir() if d.is_dir() and (d / "toolchain.toml").is_file())


def list_model_ids(kit_root: Path | str | None, toolchain: str) -> list[str]:
    """Discover models of one toolchain: *.toml files under its models_dir
    (from the toolchain's [model_discovery].models_dir, §9.1)."""
    from dosforge.config import resolve_sdk_dir
    effective_root = Path(kit_root) if kit_root else default_kit_root()
    tc = load_toolchain(effective_root, toolchain)  # CFG-005 unknown
    models_rel = tc.get("model_discovery", {}).get("models_dir",
                                                   f"toolchains/{toolchain}/models")
    base = resolve_sdk_dir(effective_root) / models_rel
    if not base.is_dir():
        raise CrodevError("CFG", 5, f"models directory not found: {base}",
                          file=str(base),
                          hint="check [model_discovery].models_dir in the toolchain config")
    return sorted(p.stem for p in base.glob("*.toml"))


def run_list_json(
    command: str,
    *,
    kit_root: Path | str | None = None,
    toolchain: str | None = None,
) -> str:
    """--json output for discovery commands (§10 all-commands-scriptable, T-11).

    Success: {"ok": true, "toolchains": [...]} / {"ok": true, "models": [...]}.
    Failure: {"ok": false, "error": {code, message, hint}} — user absolute
    paths are redacted per §13.
    """
    try:
        if command == "list-toolchains":
            payload = {"ok": True, "toolchains": list_toolchain_ids(kit_root)}
        elif command == "list-models":
            if not toolchain:
                raise CrodevError("CFG", 13, "list-models requires --toolchain <id>",
                                  file="crodev.toml",
                                  hint="run 'crodev list-toolchains' to see available ids")
            payload = {"ok": True, "models": list_model_ids(kit_root, toolchain)}
        else:
            raise CrodevError("CFG", 14, f"unknown discovery command: {command!r}",
                              hint="use list-toolchains or list-models")
    except CrodevError as exc:
        payload = {
            "ok": False,
            "error": {"code": exc.code, "message": exc.message, "hint": exc.hint or ""},
        }
    return json.dumps(payload, ensure_ascii=False)


def run_dryrun(root: Path | str, *, kit_root: Path | str | None = None) -> None:
    """`crodev --dryrun run`: print every phase command the build WOULD
    run (preprocess output — final text), execute nothing."""
    from dosforge.builder import load_expanded
    lx = load_expanded(root, kit_root)
    print("dryrun: nothing executed. Phases that WOULD run:")
    for name, cmds in lx["phases"].items():
        print(f"  [{name}]")
        for cmd in cmds:
            print(f"    {' '.join(cmd)}")


def run_target(root: Path | str, target: str, rest: list[str], *,
               kit_root: Path | str | None = None,
               dryrun: bool = False) -> None:
    """`crodev run <target> [args...]` — run ONE tool or ONE phase.

    LOAD-TIME contract (user directive): crodev.toml content is fully
    expanded BEFORE any action executes — the executor below sees only
    final text (no {ref}, no macros). CLI args (the only input from
    outside crodev.toml) are evaluated here too, once, same engine.

    target forms:
      tool_name      — run the [tools.<name>] instance: argv =
                       [tools.X.path, *tools.X.args, *args]. type decides
                       the execution path: "dos" tools are wrapped in the
                       [tools.dosbox] mount environment; "windows" run on
                       the host.
      phase:<name>   — run one [build.phases].<name> entry (no build).
    """
    from dosforge.builder import (_run_phase, _resolve, _resolve_tool_path,
                                load_expanded)
    from dosforge.config import default_kit_root as _dkr
    from dosforge.sentinel import SentinelSet, judge_sentinels
    from dosforge.phase import evaluate as _evaluate
    from dosforge.errors import CrodevError

    root = Path(root)
    lx = load_expanded(root, kit_root)
    cfg = lx["cfg"]
    mapping = lx["mapping"]
    define_map = lx["define_map"]
    tools_tbl = lx["tools"]
    model = lx["model"]
    sdk_dir = lx["sdk_dir"]

    if kit_root is None:
        kit_root = _resolve(root, cfg.data.get("kit_root") or _dkr())

    cfg_data = lx["cfg_data"]
    build_dir = _resolve(root, str(mapping.get("obj_dir", "build")))
    build_dir.mkdir(parents=True, exist_ok=True)
    out_rel = mapping.get("output", cfg_data["build"]["output"])
    out_dir = (root / out_rel).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    sent_cfg = cfg_data["build"]["sentinels"]
    sentinels = SentinelSet(
        ok=build_dir / sent_cfg["ok"],
        err=build_dir / sent_cfg["err"],
        exitcode=build_dir / sent_cfg["exitcode"],
    )
    sentinels.clear()
    log_rel = mapping.get("log", cfg_data["build"]["log"])
    # run contract (user directive): NO timeout — tools run as long
    # as they need (build keeps [build].timeout_seconds)
    timeout = None

    def _ev(s: str) -> str:
        # CLI args: the only input outside crodev.toml — evaluated
        # ONCE here (same load-time engine), result final
        out = _evaluate(s, mapping, {})
        return out if isinstance(out, str) else " ".join(out)

    tool_types = {k: (v.get("type", "windows") if isinstance(v, dict)
                      else "windows") for k, v in tools_tbl.items()}

    if target.startswith("phase:"):
        # ---- run one [build.phases] entry (already fully expanded) ----
        phase_name = target[len("phase:"):]
        phases = lx["phases"]
        if phase_name not in phases:
            raise CrodevError(
                "CFG", 3, f"phase {phase_name!r} not found in [build.phases]",
                file="crodev.toml [build.phases]",
                hint=f"available phases: {sorted(phases)}")
        # phases[phase_name] = list of commands; each command =
        # list of tokens (already fully expanded at load time)
        cmds = phases[phase_name]
        first_cmd = cmds[0] if cmds else []
        first_tok = str(first_cmd[0]) if first_cmd else ""
        is_dos = (tool_types.get(first_tok) == "dos") or (first_tok == "dosbox")
        # tokens are FINAL text (preprocess contract) — assembly only
        rendered = [" ".join(cmd) if isinstance(cmd, list) else str(cmd)
                    for cmd in cmds]
        _run_phase(root=root, phase_name=phase_name, rendered=rendered,
                   dryrun=dryrun,
                   tools=tools_tbl, build_dir=build_dir, log_rel=log_rel,
                   sentinels=sentinels, timeout=timeout, sdk_dir=kit_root,
                   is_dos_phase=is_dos, tc_id=cfg.toolchain_id,
                   tool_types=tool_types,
                   tool_tables={k: v for k, v in tools_tbl.items()
                                if isinstance(v, dict)},
                   define_map=define_map)
        verdict = judge_sentinels(sentinels, log_path=root / log_rel)
        if not verdict.success:
            assert verdict.error is not None
            raise verdict.error
        return

    # ---- run one [tools.X] instance ----
    tool_name = target
    tbl = tools_tbl.get(tool_name)
    if tbl is None:
        raise CrodevError(
            "CFG", 5, f"tool {tool_name!r} not found in [tools]",
            file="crodev.toml [tools]",
            hint=f"available tools: {sorted(k for k in tools_tbl)}")
    if not isinstance(tbl, dict):
        raise CrodevError(
            "CFG", 4, f"[tools.{tool_name}] must be a table (path/type/args)",
            file=f"crodev.toml [tools.{tool_name}]",
            hint="new layout: [tools.<name>] with path + type (+args)")
    tool_path = str(tbl.get("path", ""))
    tool_type = str(tbl.get("type", "windows"))
    tool_args = [str(a) for a in tbl.get("args", []) if isinstance(a, str)]

    cli_args = [_ev(a) for a in rest]
    if tool_type == "dos":
        # DOS tool: the executor (_run_phase) owns the dosbox launch
        # (mount env from [tools.dosbox] — ONE assembly point, same as
        # build phases). Here we only shape the command as tokens —
        # dryrun and real execution then show/print the SAME thing.
        if not isinstance(tools_tbl.get("dosbox"), dict):
            raise CrodevError(
                "CFG", 4, f"tool {tool_name!r} is type=dos but [tools.dosbox] "
                          "is not a table (mount args needed)",
                file="crodev.toml [tools.dosbox]",
                hint="type=dos tools run inside the dosbox mount environment")
        # tool_path/tool_args are FINAL text (preprocess expanded
        # [tools.X]) — used directly; only CLI args get the one-time
        # evaluation (they are input from OUTSIDE crodev.toml).
        # NO dosbox shell here: the bare DOS command is the phase
        # script line; _run_phase (dos branch) adds the dosbox launch
        # (mount env) — one assembly point, same as build phases
        rendered = [[tool_path, *tool_args, *cli_args]]
        is_dos = True
    else:
        # windows tool: resolve the exe against the sdk tree, run on
        # host. tool_path/tool_args are FINAL text (preprocess) —
        # only CLI args carry the one-time evaluation. No quoting needed
        # anywhere: host branch runs list argv (CRT handles spaces).
        rp = _resolve_tool_path(root, sdk_dir, tool_path)
        # TOKEN LIST (no join): host branch runs list argv — the CRT
        # quotes space-containing elements; split(" ") here would
        # shred "-c mount d <path>" into bare "-c mount" (empty cmd)
        rendered = [[str(rp)] + tool_args + cli_args]
        is_dos = False
    _run_phase(root=root, phase_name=f"run:{tool_name}", rendered=rendered,
               dryrun=dryrun,
               direct_argv=(tool_type == "dos"),
               tools=tools_tbl, build_dir=build_dir, log_rel=log_rel,
               sentinels=sentinels, timeout=timeout, sdk_dir=kit_root,
               is_dos_phase=is_dos, tc_id=cfg.toolchain_id,
               passthrough=True,
               tool_types=tool_types,
               tool_tables={k: v for k, v in tools_tbl.items()
                            if isinstance(v, dict)},
               define_map=define_map)


def run_command(root: Path | str, *, kit_root: Path | str | None = None) -> dict:
    """`crodev run`: build, then execute the frozen run phase if present.

    With no run phase in [model.phases], run == build. Returns the build
    result dict ({"ok": True, "phases": [...], ...}).
    """
    root = Path(root)
    result = run_build(root, kit_root=kit_root)

    cfg = load_project(root)
    phases = cfg.data.get("model", {}).get("phases", {})
    if "run" in phases:
        # re-execute just the run phase through the same machinery
        from dosforge.builder import _nested, _run_phase, _build_mapping, _resolve, _phase_is_dos
        from dosforge.config import load_model
        from dosforge.sentinel import SentinelSet, judge_sentinels

        if kit_root is None:
            kit_root = _resolve(root, cfg.data.get("kit_root") or default_kit_root())
        model = load_model(kit_root, cfg.toolchain_id, cfg.model_id)
        tools = _nested(cfg.data, "toolchain", "tools")
        mapping = _build_mapping(cfg, model)
        build_dir = _resolve(root, cfg.data["build"]["obj"]).parent
        sent_cfg = cfg.data["build"]["sentinels"]
        sentinels = SentinelSet(
            ok=build_dir / sent_cfg["ok"],
            err=build_dir / sent_cfg["err"],
            exitcode=build_dir / sent_cfg["exitcode"],
        )
        sentinels.clear()
        log_rel = cfg.data["build"]["log"]
        timeout = cfg.data["build"]["timeout_seconds"]

        # FINAL text (preprocess contract) — assembly only
        run_cmds = phases["run"]
        rendered = [" ".join(raw) if isinstance(raw, list) else str(raw)
                    for raw in run_cmds]

        from dosforge.config import resolve_sdk_dir as _rsd3
        _run_phase(root=root, phase_name="run", rendered=rendered, tools=tools,
                   build_dir=build_dir, log_rel=log_rel, sentinels=sentinels,
                   timeout=timeout, sdk_dir=kit_root,
                   is_dos_phase=_phase_is_dos(run_cmds, tools))
        verdict = judge_sentinels(sentinels, log_path=root / log_rel)
        if not verdict.success:
            assert verdict.error is not None
            raise verdict.error

    return result
