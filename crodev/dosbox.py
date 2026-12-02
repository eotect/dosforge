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
) -> str:
    """Render one DOS batch script following the §6.4 sentinel protocol."""
    ok = sentinels["ok"]
    err = sentinels["err"]
    exitcode = sentinels["exitcode"]

    lines: list[str] = [
        "@echo off",
        "rem crodev generated script - sentinel protocol per contract 6.4",
        f"if exist {ok} del {ok}",
        f"if exist {err} del {err}",
        f"if exist {exitcode} del {exitcode}",
        "rem truncate log for this run",
        f"type nul > {log}",
    ]

    for cmd in commands:
        lines.append(f"{cmd} >> {log} 2>&1")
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
) -> list[str]:
    """Assemble the DOSBox-X argv per §6.3: -c injected mount + script + exit."""
    argv = [str(dosbox_path)]
    for drive, host_path in mounts:
        argv += ["-c", f"mount {drive} {host_path}"]
    argv += ["-c", str(script_path)]
    argv += ["-c", "exit"]
    return argv


def run_dosbox(
    dosbox_path: Path | str,
    mounts: list[tuple[str, Path]],
    script_path: Path | str,
    timeout_seconds: float,
) -> subprocess.CompletedProcess:
    """Run one DOS-side script inside DOSBox-X with timeout enforcement (§6.3)."""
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

    argv = build_dosbox_command(dosbox_path, mounts, script_path)
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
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

    if proc.returncode != 0:
        raise CrodevError("DOSBOX", 3,
                          f"DOSBox-X exited with code {proc.returncode} before completing",
                          file=str(dosbox_path),
                          hint="launcher-level failure; the sentinel verdict is unavailable - "
                               "check DOSBox-X configuration (mounts, -c commands)")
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
