"""dosforge CLI entry point (contract §10, §16).

Thin argv -> function dispatch. All commands support --json where noted;
errors print to stderr with actionable CRODEV-<CATEGORY>-<NNN> codes.
"""
from __future__ import annotations

import sys
import argparse
import json
from pathlib import Path

from dosforge import __version__
from dosforge.builder import run_build
from dosforge.cli import run_clean, run_command, run_verify
from dosforge.config import load_project
from dosforge.errors import CrodevError
from dosforge.init import run_init
from dosforge.migrate import migrate_model, migrate_toolchain, upgrade_model_config
from dosforge.writer import set_project_field


def _sdk_dir_from(cfg_data: dict, root: Path, override: str | None = None) -> Path:
    # 命令行 --sdk 优先（全局参数，覆盖项目冻结值与默认解析链）
    if override:
        p = Path(override)
        return p.resolve() if p.is_absolute() else (root / override).resolve()
    explicit = cfg_data.get("sdk_dir")
    if explicit:
        explicit_path = Path(str(explicit))
        if explicit_path.is_absolute():
            return explicit_path.resolve()
        return (root / str(explicit)).resolve()
    from dosforge.config import default_sdk_dir
    return default_sdk_dir()


def _print_error(exc: CrodevError, as_json: bool) -> None:
    if as_json:
        doc = {"ok": False,
               "error": {"code": exc.code, "message": exc.message,
                          "file": exc.file, "hint": exc.hint or ""}}
        print(json.dumps(doc, ensure_ascii=False))
    else:
        print(str(exc), file=sys.stderr)


def _default_or_frozen(root: Path) -> Path:
    """sdk_dir resolution for out-of-project commands (list-*): the project's
    frozen sdk_dir when cwd is a project, else the sdk/ default."""
    from dosforge.config import default_sdk_dir
    cfg_file = root / "dosforge.toml"
    if cfg_file.is_file():
        import tomllib
        try:
            with open(cfg_file, "rb") as f:
                data = tomllib.load(f)
            if data.get("sdk_dir"):
                return _sdk_dir_from(data, root)
        except Exception:
            pass
    return default_sdk_dir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dosforge", description="Forge DOS programs on modern platforms")
    parser.add_argument("--version", "-V", action="version",
                        version=f"dosforge {__version__}",
                        help="print the version and exit")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--dryrun", action="store_true",
                        help="print the commands that WOULD run, execute "
                             "nothing (supported by run)")
    # --sdk 是全局参数（user directive）：SDK 根目录，覆盖项目冻结值
    # 与默认解析链（user sdk -> 包内兜底）。对所有命令生效，体现在 --help。
    parser.add_argument("--sdk", dest="sdk", default=None,
                        help="SDK root directory. Overrides the project's frozen "
                             "sdk_dir and the default resolution chain "
                             "(user sdk dir -> bundled sdk). Applies to all commands.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create a project")
    p_init.add_argument("dir")
    p_init.add_argument("--toolchain", required=True)
    p_init.add_argument("--model", required=True)

    p_reinit = sub.add_parser(
        "reinit", help="regenerate crodev.toml from its own toolchain/model")
    p_reinit.add_argument("dir", nargs="?", default=".",
                          help="project directory (default: current directory)")

    sub.add_parser("build", help="execute the build")
    p_run = sub.add_parser("run", help="build and run; or run one tool/phase")
    p_run.add_argument("target", nargs=argparse.REMAINDER,
                       help="tool_name [args...] — run a [tools.X] instance; "
                            "or 'phase:<name>' — run one [build.phases] entry; "
                            "empty = build + run phase")
    sub.add_parser("clean", help="remove build outputs")
    sub.add_parser("rebuild", help="clean, then build from scratch")
    sub.add_parser("verify", help="validate without building")

    sub.add_parser("upgrade-model-config", help="re-expand frozen config + hashes")

    p_mig = sub.add_parser("migrate-model", help="switch memory model")
    p_mig.add_argument("--to", required=True)

    p_mit = sub.add_parser("migrate-toolchain", help="switch toolchain")
    p_mit.add_argument("--to", required=True)

    p_lt = sub.add_parser("list-toolchains", help="list available toolchains")
    p_lm = sub.add_parser("list-models", help="list models of a toolchain")
    p_lm.add_argument("--toolchain", required=True)

    p_set = sub.add_parser("set", help="set a whitelisted config field")
    p_set.add_argument("key")
    p_set.add_argument("value")

    sub.add_parser("resolve",
                   help="print the fully resolved dosforge.toml (all "
                        "definitions & phases evaluated; output can "
                        "replace the original file)")
    p_export = sub.add_parser("export",
                              help="export the fully expanded config "
                                   "(load-time evaluation result) to a "
                                   "new file")
    p_export.add_argument("file", help="destination .toml path (must not "
                                       "already exist unless --force)")
    p_export.add_argument("--force", action="store_true",
                          help="overwrite the destination if it exists")

    args = parser.parse_args(argv)
    root = Path.cwd()

    try:
        if args.command == "init":
            run_init(args.dir, sdk_dir=args.sdk, toolchain=args.toolchain, model=args.model)  # None -> sdk default
            print(f"initialized project in {args.dir}")
            return 0

        if args.command == "reinit":
            from dosforge.init import run_reinit
            backup, new_cfg = run_reinit(args.dir, sdk_dir=args.sdk)
            print(f"backed up to {backup}")
            print(f"regenerated {new_cfg}")
            return 0

        if args.command in ("list-toolchains", "list-models"):
            from dosforge.cli import run_list_json
            sdk = args.sdk or _default_or_frozen(root)
            print(run_list_json(args.command, sdk_dir=sdk,
                                toolchain=getattr(args, "toolchain", None)))
            return 0

        cfg_data = load_project(root).data

        if args.command == "resolve":
            from dosforge.cli import run_resolve
            sdk_dir = _sdk_dir_from(cfg_data, root, args.sdk)
            print(run_resolve(root, sdk_dir=sdk_dir))
            return 0

        if args.command == "export":
            from dosforge.cli import run_export
            sdk_dir = _sdk_dir_from(cfg_data, root, args.sdk)
            run_export(root, args.file, sdk_dir=sdk_dir, force=args.force)
            return 0

        if args.command == "build":
            sdk_dir = _sdk_dir_from(cfg_data, root, args.sdk)
            result = run_build(root, sdk_dir=sdk_dir)
            if args.json:
                print(json.dumps({"ok": True, "phases": result["phases"]}, ensure_ascii=False))
            return 0

        if args.command == "rebuild":
            # clean + build: obj_dir and output are wiped first, so stale
            # objects can never mask a source change
            run_clean(root)
            sdk_dir = _sdk_dir_from(cfg_data, root, args.sdk)
            result = run_build(root, sdk_dir=sdk_dir)
            if args.json:
                print(json.dumps({"ok": True, "phases": result["phases"]}, ensure_ascii=False))
            return 0

        if args.command == "run":
            sdk_dir = _sdk_dir_from(cfg_data, root, args.sdk)
            if getattr(args, "target", None):
                from dosforge.cli import run_target
                run_target(root, args.target[0], list(args.target[1:]),
                           sdk_dir=sdk_dir, dryrun=args.dryrun)
                return 0
            if args.dryrun:
                from dosforge.cli import run_dryrun
                run_dryrun(root, sdk_dir=sdk_dir)
                return 0
            result = run_command(root, sdk_dir=sdk_dir)
            if args.json:
                print(json.dumps({"ok": True, "phases": result["phases"]}, ensure_ascii=False))
            else:
                phases = " → ".join(result["phases"])
                print(f"run ok: {phases}")
            return 0

        if args.command == "clean":
            run_clean(root)
            if not args.json:
                print("cleaned build outputs")
            return 0

        if args.command == "verify":
            sdk_dir = _sdk_dir_from(cfg_data, root, args.sdk)
            problems = run_verify(root, sdk_dir=sdk_dir)
            if args.json:
                print(json.dumps({"ok": not problems, "problems": problems}, ensure_ascii=False))
            else:
                for p in problems:
                    print(p, file=sys.stderr)
            return 0 if not problems else 1

        if args.command == "upgrade-model-config":
            upgrade_model_config(root, sdk_dir=_sdk_dir_from(cfg_data, root, args.sdk))
            print("model configuration re-expanded and hashes refreshed")
            return 0

        if args.command == "migrate-model":
            sdk = _sdk_dir_from(cfg_data, root, args.sdk)
            checklist = migrate_model(root, sdk_dir=sdk, to_model=args.to)
            print(checklist)
            return 0

        if args.command == "migrate-toolchain":
            sdk = _sdk_dir_from(cfg_data, root, args.sdk)
            checklist = migrate_toolchain(root, sdk_dir=sdk, to_toolchain=args.to)
            print(checklist)
            return 0

        if args.command == "set":
            value: object = args.value
            if value.isdigit():
                value = int(value)
            set_project_field(root, args.key, value)
            return 0

        parser.error(f"unhandled command {args.command!r}")  # pragma: no cover
        return 2
    except CrodevError as exc:
        _print_error(exc, args.json)
        return 1


if __name__ == "__main__":
    sys.exit(main())