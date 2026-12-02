"""DOS-side script rendering and DOSBox-X invocation (contract §6.3/§6.4).

render_script() produces a DOS batch file that follows the sentinel
protocol: delete old sentinels, append all output to the build log,
write build.ok+exitcode 0 on success / build.err+nonzero on failure,
and always exit.

run_dosbox() launches DOSBox-X with -c injected mount/script commands
(§6.3), enforces timeout_seconds by killing the process, and returns
the sentinel verdict. Callers must NOT look at the DOSBox exit code.
"""
from __future__ import annotations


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
        f"rem crodev generated script - sentinel protocol per contract §6.4",
        f"if exist {ok} del {ok}",
        f"if exist {err} del {err}",
        f"if exist {exitcode} del {exitcode}",
        f"rem truncate log for this run",
        f"type nul > {log}",
    ]

    for cmd in commands:
        lines.append(f"{cmd} >> {log} 2>&1")
        lines.append(f"if errorlevel 1 goto failure")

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
