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

from crodev.builder import run_build
from crodev.config import default_kit_root, load_project, load_toolchain
from crodev.errors import CrodevError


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
    # literal string (single quotes) — no escaping needed except quotes
    if '"' in s and "'" not in s:
        return f"'{s}'"
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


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
    from crodev.builder import resolve_config
    root = Path(root)
    cfg_data, define_map, resolved_phases = resolve_config(root, kit_root)

    from crodev.phase import evaluate as _eval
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
    from crodev.config import load_model, load_toolchain
    from crodev.pathpolicy import check_path_policy
    from crodev.template import check_model_marker

    try:
        toolchain = load_toolchain(kit_root, cfg.toolchain_id)
        model = load_model(kit_root, cfg.toolchain_id, cfg.model_id)
    except CrodevError as exc:
        problems.append(str(exc))
        return problems

    try:
        from crodev.config import resolve_sdk_dir as _rsd
        check_model_marker(_rsd(kit_root) / model["template"]["path"],
                           model["template"]["model_marker"])
    except CrodevError as exc:
        problems.append(str(exc))

    # tool availability: same early diagnosis as build (§11, user-reported)
    try:
        from crodev.builder import _check_tools_available
        from crodev.config import resolve_sdk_dir as _rsd2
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
    from crodev.config import resolve_sdk_dir
    base = resolve_sdk_dir(Path(kit_root) if kit_root else default_kit_root()) / "toolchains"
    if not base.is_dir():
        raise CrodevError("CFG", 5, f"toolchains directory not found: {base}",
                          file=str(base),
                          hint="the SDK layout must contain toolchains/<id>/toolchain.toml")
    return sorted(d.name for d in base.iterdir() if d.is_dir() and (d / "toolchain.toml").is_file())


def list_model_ids(kit_root: Path | str | None, toolchain: str) -> list[str]:
    """Discover models of one toolchain: *.toml files under its models_dir
    (from the toolchain's [model_discovery].models_dir, §9.1)."""
    from crodev.config import resolve_sdk_dir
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
        from crodev.builder import _nested, _run_phase, _build_mapping, _resolve, _phase_is_dos
        from crodev.config import load_model
        from crodev.sentinel import SentinelSet, judge_sentinels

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

        from crodev.phase import render_command
        run_cmds = phases["run"]
        rendered: list[str] = []
        for raw in run_cmds:
            if isinstance(raw, list):
                raw = " ".join(raw)
            rc = render_command(raw, mapping)
            rendered.extend(rc if isinstance(rc, list) else [rc])

        from crodev.config import resolve_sdk_dir as _rsd3
        _run_phase(root=root, phase_name="run", rendered=rendered, tools=tools,
                   build_dir=build_dir, log_rel=log_rel, sentinels=sentinels,
                   timeout=timeout, sdk_dir=kit_root,
                   is_dos_phase=_phase_is_dos(run_cmds, tools))
        verdict = judge_sentinels(sentinels, log_path=root / log_rel)
        if not verdict.success:
            assert verdict.error is not None
            raise verdict.error

    return result
