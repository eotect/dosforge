#!/usr/bin/env python
"""crodev CLI entry point (contract §10, §16).

Thin argv -> function dispatch. All commands support --json where noted;
errors print to stderr with actionable CRODEV-<CATEGORY>-<NNN> codes.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dosforge.builder import run_build
from dosforge.cli import run_clean, run_command, run_verify
from dosforge.config import load_project
from dosforge.errors import CrodevError
from dosforge.init import run_init
from dosforge.migrate import migrate_model, migrate_toolchain, upgrade_model_config
from dosforge.writer import set_project_field


def _kit_root_from(cfg_data: dict, root: Path) -> Path:
    explicit = cfg_data.get("kit_root")
    if explicit:
        # If explicit path is absolute, use it directly; otherwise resolve relative to project root
        explicit_path = Path(str(explicit))
        if explicit_path.is_absolute():
            return explicit_path.resolve()
        return (root / str(explicit)).resolve()
    from dosforge.config import default_kit_root
    return default_kit_root()


def _print_error(exc: CrodevError, as_json: bool) -> None:
    if as_json:
        doc = {"ok": False,
               "error": {"code": exc.code, "message": exc.message,
                          "file": exc.file, "hint": exc.hint or ""}}
        print(json.dumps(doc, ensure_ascii=False))
    else:
        print(str(exc), file=sys.stderr)


def _default_or_frozen(root: Path) -> Path:
    """kit_root resolution for out-of-project commands (list-*): the project's
    frozen kit_root when cwd is a project, else the sdk/ default."""
    from dosforge.config import default_kit_root
    cfg_file = root / "crodev.toml"
    if cfg_file.is_file():
        import tomllib
        try:
            with open(cfg_file, "rb") as f:
                data = tomllib.load(f)
            if data.get("kit_root"):
                return _kit_root_from(data, root)
        except Exception:
            pass
    return default_kit_root()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dosforge", description="Forge DOS programs on modern platforms")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--dryrun", action="store_true",
                        help="print the commands that WOULD run, execute "
                             "nothing (supported by run)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create a project")
    p_init.add_argument("dir")
    p_init.add_argument("--toolchain", required=True)
    p_init.add_argument("--model", required=True)
    p_init.add_argument("--kit-root", default=None,
                        help="SDK root (default: <crodev.py directory>/sdk)")

    sub.add_parser("build", help="execute the build")
    p_run = sub.add_parser("run", help="build and run; or run one tool/phase")
    p_run.add_argument("target", nargs=argparse.REMAINDER,
                       help="tool_name [args...] — run a [tools.X] instance; "
                            "or 'phase:<name>' — run one [build.phases] entry; "
                            "empty = build + run phase")
    sub.add_parser("clean", help="remove build outputs")
    sub.add_parser("verify", help="validate without building")

    sub.add_parser("upgrade-model-config", help="re-expand frozen config + hashes")

    p_mig = sub.add_parser("migrate-model", help="switch memory model")
    p_mig.add_argument("--to", required=True)
    p_mig.add_argument("--kit-root", default=None,
                       help="SDK root (default: the project's kit_root, else <program home>/sdk)")

    p_mit = sub.add_parser("migrate-toolchain", help="switch toolchain")
    p_mit.add_argument("--to", required=True)
    p_mit.add_argument("--kit-root", default=None,
                       help="SDK root (default: the project's kit_root, else <program home>/sdk)")

    p_lt = sub.add_parser("list-toolchains", help="list available toolchains")
    p_lt.add_argument("--kit-root", default=None,
                      help="SDK root (default: <crodev.py directory>/sdk)")
    p_lm = sub.add_parser("list-models", help="list models of a toolchain")
    p_lm.add_argument("--toolchain", required=True)
    p_lm.add_argument("--kit-root", default=None,
                      help="SDK root (default: <crodev.py directory>/sdk)")

    p_set = sub.add_parser("set", help="set a whitelisted config field")
    p_set.add_argument("key")
    p_set.add_argument("value")

    sub.add_parser("resolve",
                   help="print the fully resolved crodev.toml (all "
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
            run_init(args.dir, kit_root=args.kit_root, toolchain=args.toolchain, model=args.model)  # None -> sdk default
            print(f"initialized project in {args.dir}")
            return 0

        if args.command in ("list-toolchains", "list-models"):
            from dosforge.cli import run_list_json
            kit = args.kit_root or _default_or_frozen(root)
            print(run_list_json(args.command, kit_root=kit,
                                toolchain=getattr(args, "toolchain", None)))
            return 0

        cfg_data = load_project(root).data

        if args.command == "resolve":
            from dosforge.cli import run_resolve
            kit_root = _kit_root_from(cfg_data, root)
            print(run_resolve(root, kit_root=kit_root))
            return 0

        if args.command == "export":
            from dosforge.cli import run_export
            kit_root = _kit_root_from(cfg_data, root)
            run_export(root, args.file, kit_root=kit_root, force=args.force)
            return 0

        if args.command == "build":
            kit_root = _kit_root_from(cfg_data, root)
            result = run_build(root, kit_root=kit_root)
            # builder already prints the human-readable summary
            # (build.log + "build ok: ..." + output path); --json adds the
            # machine-readable line only
            if args.json:
                print(json.dumps({"ok": True, "phases": result["phases"]}, ensure_ascii=False))
            return 0

        if args.command == "run":
            kit_root = _kit_root_from(cfg_data, root)
            if getattr(args, "target", None):
                from dosforge.cli import run_target
                run_target(root, args.target[0], list(args.target[1:]),
                           kit_root=kit_root, dryrun=args.dryrun)
                return 0
            if args.dryrun:
                from dosforge.cli import run_dryrun
                run_dryrun(root, kit_root=kit_root)
                return 0
            result = run_command(root, kit_root=kit_root)
            # builder already printed the build summary; add the run verdict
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
            kit_root = _kit_root_from(cfg_data, root)
            problems = run_verify(root, kit_root=kit_root)
            if args.json:
                print(json.dumps({"ok": not problems, "problems": problems}, ensure_ascii=False))
            else:
                for p in problems:
                    print(p, file=sys.stderr)
            return 0 if not problems else 1

        if args.command == "upgrade-model-config":
            upgrade_model_config(root, kit_root=_kit_root_from(cfg_data, root))
            print("model configuration re-expanded and hashes refreshed")
            return 0

        if args.command == "migrate-model":
            kit = args.kit_root or _kit_root_from(cfg_data, root)
            checklist = migrate_model(root, kit_root=kit, to_model=args.to)
            print(checklist)
            return 0

        if args.command == "migrate-toolchain":
            kit = args.kit_root or _kit_root_from(cfg_data, root)
            checklist = migrate_toolchain(root, kit_root=kit, to_toolchain=args.to)
            print(checklist)
            return 0

        if args.command == "set":
            # best-effort typed value: int if it looks like one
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