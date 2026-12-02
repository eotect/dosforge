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

from crodev.builder import run_build
from crodev.cli import run_clean, run_command, run_verify
from crodev.config import load_project
from crodev.errors import CrodevError
from crodev.init import run_init
from crodev.migrate import migrate_model, migrate_toolchain, upgrade_model_config
from crodev.writer import set_project_field


def _kit_root_from(cfg_data: dict, root: Path) -> Path:
    return (root / cfg_data.get("kit_root", ".")).resolve()


def _print_error(exc: CrodevError, as_json: bool) -> None:
    if as_json:
        doc = {"ok": False,
               "error": {"code": exc.code, "message": exc.message,
                          "file": exc.file, "hint": exc.hint or ""}}
        print(json.dumps(doc, ensure_ascii=False))
    else:
        print(str(exc), file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crodev", description="DOS assembly workbench")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create a project")
    p_init.add_argument("dir")
    p_init.add_argument("--toolchain", required=True)
    p_init.add_argument("--model", required=True)
    p_init.add_argument("--kit-root", required=True)

    sub.add_parser("build", help="execute the build")
    sub.add_parser("run", help="build and run")
    sub.add_parser("clean", help="remove build outputs")
    sub.add_parser("verify", help="validate without building")

    sub.add_parser("upgrade-model-config", help="re-expand frozen config + hashes")

    p_mig = sub.add_parser("migrate-model", help="switch memory model")
    p_mig.add_argument("--to", required=True)
    p_mig.add_argument("--kit-root", required=True)

    p_mit = sub.add_parser("migrate-toolchain", help="switch toolchain")
    p_mit.add_argument("--to", required=True)
    p_mit.add_argument("--kit-root", required=True)

    p_lt = sub.add_parser("list-toolchains", help="list available toolchains")
    p_lt.add_argument("--kit-root", required=True)
    p_lm = sub.add_parser("list-models", help="list models of a toolchain")
    p_lm.add_argument("--toolchain", required=True)
    p_lm.add_argument("--kit-root", required=True)

    p_set = sub.add_parser("set", help="set a whitelisted config field")
    p_set.add_argument("key")
    p_set.add_argument("value")

    args = parser.parse_args(argv)
    root = Path.cwd()

    try:
        if args.command == "init":
            run_init(args.dir, kit_root=args.kit_root, toolchain=args.toolchain, model=args.model)
            print(f"initialized project in {args.dir}")
            return 0

        if args.command in ("list-toolchains", "list-models"):
            from crodev.cli import run_list_json
            print(run_list_json(args.command, kit_root=args.kit_root,
                                toolchain=getattr(args, "toolchain", None)))
            return 0

        cfg_data = load_project(root).data

        if args.command == "build":
            result = run_build(root)
            if args.json:
                print(json.dumps({"ok": True, "phases": result.phases_run}, ensure_ascii=False))
            return 0

        if args.command == "run":
            run_command(root)
            return 0

        if args.command == "clean":
            run_clean(root)
            return 0

        if args.command == "verify":
            problems = run_verify(root)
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
            checklist = migrate_model(root, kit_root=args.kit_root, to_model=args.to)
            print(checklist)
            return 0

        if args.command == "migrate-toolchain":
            checklist = migrate_toolchain(root, kit_root=args.kit_root, to_toolchain=args.to)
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
