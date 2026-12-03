"""DOS-side script rendering and DOSBox-X invocation (contract §6.3/§6.4).

render_script() produces a DOS batch file that follows the sentinel
protocol: delete old sentinels, append all output to the build log,
write build.ok+exitcode 0 on success / build.err+nonzero on failure,
and always exit.

run_dosbox() launches DOSBox-X with -c injected mount/script commands
(§6.3), enforces timeout_seconds by killing the process, and returns
the completed process. Callers judge success ONLY via sentinel files
(§15) — the DOSBox exit code is used solely to detect launcher-level
failures (process crashed / could not start), never as build outcome.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from crodev.errors import CrodevError


def render_script(
    commands: list[str],
    sentinels: dict[str, str],
    log: str,
    workdir: str | None = None,
) -> str:
    """Render one DOS batch script following the §6.4 sentinel protocol.

    workdir: optional drive/path the script changes into first (e.g. "c:\"
    after mount c .) so relative paths in commands resolve against the
    project root, mirroring §6.3's `mount c .` + `c:` sequence.
    """
    ok = sentinels["ok"]
    err = sentinels["err"]
    exitcode = sentinels["exitcode"]

    lines: list[str] = [
        "@echo off",
        "rem crodev generated script - sentinel protocol per contract 6.4",
    ]
    if workdir:
        lines.append(f"{workdir}")
    lines += [
        f"if exist {ok} del {ok}",
        f"if exist {err} del {err}",
        f"if exist {exitcode} del {exitcode}",
        # NOTE: the log is truncated once per build by the Windows side
        # (builder) BEFORE any phase header is written — the script only
        # appends, so command headers survive in build.log.
    ]

    for cmd in commands:
        # user directive: echo the executed command into the log first, then
        # run it — build.log becomes a replayable record of the DOS side.
        # NOTE: DOS command.com has no stderr redirect; "2>&1" would be
        # parsed as file arguments, so only stdout is appended.
        lines.append(f"echo [dos] cmd: {cmd} >> {log}")
        lines.append(f"{cmd} >> {log}")
        lines.append("if errorlevel 1 goto failure")

    lines += [
        f"echo 0 > {exitcode}",
        f"type nul > {ok}",
        "exit 0",
        ":failure",
        f"echo 1 > {exitcode}",
        f"type nul > {err}",
        "exit 1",
    ]
    return "\r\n".join(lines) + "\r\n"


def build_dosbox_command(
    dosbox_path: Path,
    mounts: list[tuple[str, Path]],
    script_path: Path,
    dos_script_path: str | None = None,
) -> list[str]:
    """Assemble the DOSBox-X argv per §6.3: -c injected mount + script + exit.

    dos_script_path: the script's path AS SEEN INSIDE DOSBox (e.g.
    "c:\\build\\compile.bat") — a host path in -c is not visible to the
    emulated command.com, which only sees mounted drives.
    """
    argv = [str(dosbox_path)]
    for drive, host_path in mounts:
        argv += ["-c", f"mount {drive} {host_path}"]
    if dos_script_path:
        drive = dos_script_path[0].lower()
        argv += ["-c", drive + ":"]
        argv += ["-c", "cd \\" + dos_script_path[3:].rsplit("\\", 1)[0]]
        argv += ["-c", dos_script_path.rsplit("\\", 1)[-1]]
    else:
        argv += ["-c", str(script_path)]
    argv += ["-c", "exit"]
    return argv


def run_dosbox(
    dosbox_path: Path | str,
    mounts: list[tuple[str, Path]],
    script_path: Path | str,
    timeout_seconds: float,
    dos_script_path: str | None = None,
) -> subprocess.CompletedProcess:
    """Run one DOS-side script inside DOSBox-X with timeout enforcement (§6.3).

    dos_script_path: script path as seen inside DOSBox (mounted drive);
    None -> pass the host path (host-side fakes).
    """
    dosbox_path = Path(dosbox_path)
    script_path = Path(script_path)
    if not dosbox_path.is_file():
        raise CrodevError("DOSBOX", 2, f"DOSBox-X executable not found: {dosbox_path}",
                          file=str(dosbox_path),
                          hint="check [toolchain.tools].dosbox points at dosbox-x.exe")
    if not script_path.is_file():
        raise CrodevError("BUILD", 4, f"DOS-side script missing: {script_path}",
                          file=str(script_path),
                          hint="this is a crodev bug: the build step should have generated the script")

    argv = build_dosbox_command(dosbox_path, mounts, script_path,
                                dos_script_path=dos_script_path)
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8", errors="replace",  # console codepages vary; output is not the verdict
        cwd=str(script_path.parent),  # mirror DOSBox 'mount . + drive change': script dir is the CWD
    )
    try:
        out, errout = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        raise CrodevError("DOSBOX", 1,
                          f"DOSBox-X timed out after {timeout_seconds}s and was terminated",
                          file=str(script_path),
                          hint="raise [build].timeout_seconds or check the DOS script for hangs") from None
    except OSError as exc:
        proc.kill()
        raise CrodevError("DOSBOX", 2, f"DOSBox-X could not be executed: {exc}",
                          file=str(dosbox_path),
                          hint="verify the DOSBox-X installation is runnable on this machine") from exc

    # §15: do NOT interpret the DOSBox exit code as build outcome. A nonzero
    # exit may simply propagate the inner script's failure (which wrote
    # build.err) — the sentinel judge owns the verdict. If no sentinels were
    # written, §6.4 already judges that as "unfinished".
    proc.stdout = out  # type: ignore[assignment]
    proc.stderr = errout  # type: ignore[assignment]
    return proc


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the process and its children (DOSBox spawns emulated processes)."""
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    except OSError:
        proc.kill()
    finally:
        proc.wait(timeout=10)
