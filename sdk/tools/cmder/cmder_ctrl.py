#!/usr/bin/env python3
"""
cmder_ctrl - Host-side control tool for cmder daemon
Controls cmder.exe running in DOSBox via file-based IPC

Usage:
  cmder_ctrl.exe [-d <dir>] execute "dir c:\\"
  cmder_ctrl.exe [-d <dir>] status
  cmder_ctrl.exe [-d <dir>] exit

The cmder directory is the project directory where cmder daemon was started.
It can be specified via -d <dir> or defaults to the current directory.
"""

import sys
import os
import time
from pathlib import Path

def get_cmder_dir(args_list):
    """Get cmder directory from -d argument or default to current dir."""
    if "-d" in args_list:
        idx = args_list.index("-d")
        if idx + 1 < len(args_list):
            return Path(args_list[idx + 1]).resolve()
    return Path.cwd()

def execute_command(cmd: str, cmder_dir: Path):
    """Send command to cmder daemon and wait for output."""
    cmder_subdir = cmder_dir / "cmder"
    cmder_subdir.mkdir(exist_ok=True)
    
    input_file = cmder_subdir / "input.txt"
    output_file = cmder_subdir / "output.txt"
    
    # Write command to input.txt
    with open(input_file, "w") as f:
        f.write(cmd + "\n")
    
    print(f"[cmder_ctrl] Sent command: {cmd}")
    
    # Wait for output.txt to appear and have content
    timeout = 30
    start = time.time()
    while time.time() - start < timeout:
        if output_file.exists():
            with open(output_file, "r") as f:
                content = f.read().strip()
            if content:
                print(f"[cmder_ctrl] Output:\n{content}")
                return True
        time.sleep(0.2)
    
    print("[cmder_ctrl] Timeout waiting for output")
    return False

def check_status(cmder_dir: Path):
    """Check cmder daemon status."""
    cmder_subdir = cmder_dir / "cmder"
    status_file = cmder_subdir / "status.txt"
    
    if status_file.exists():
        with open(status_file, "r") as f:
            status = f.read().strip()
        print(f"[cmder_ctrl] Status: {status}")
        return status
    else:
        print("[cmder_ctrl] Status file not found")
        return None

def exit_cmder(cmder_dir: Path):
    """Send exit command to cmder daemon."""
    cmder_subdir = cmder_dir / "cmder"
    input_file = cmder_subdir / "input.txt"
    
    with open(input_file, "w") as f:
        f.write("exit\n")
    
    print("[cmder_ctrl] Sent exit command")
    
    # Wait a bit for cmder to process
    time.sleep(1)
    return True

def main():
    if len(sys.argv) < 2:
        print("Usage: cmder_ctrl.py [-d <dir>] [execute|status|exit] [command]")
        sys.exit(1)
    
    # Parse -d argument
    args = sys.argv[1:]
    cmder_dir = get_cmder_dir(args)
    
    # Remove -d and its argument from args
    filtered_args = []
    skip_next = False
    for a in args:
        if skip_next:
            skip_next = False
            continue
        if a == "-d":
            skip_next = True
            continue
        filtered_args.append(a)
    
    if not filtered_args:
        print("Usage: cmder_ctrl.py [-d <dir>] [execute|status|exit] [command]")
        sys.exit(1)
    
    action = filtered_args[0].lower()
    
    if action == "execute":
        if len(filtered_args) < 2:
            print("Usage: cmder_ctrl.py [-d <dir>] execute <command>")
            sys.exit(1)
        cmd = " ".join(filtered_args[1:])
        success = execute_command(cmd, cmder_dir)
        sys.exit(0 if success else 1)
    
    elif action == "status":
        check_status(cmder_dir)
        sys.exit(0)
    
    elif action == "exit":
        exit_cmder(cmder_dir)
        sys.exit(0)
    
    else:
        print(f"Unknown action: {action}")
        print("Usage: cmder_ctrl.py [-d <dir>] [execute|status|exit] [command]")
        sys.exit(1)

if __name__ == "__main__":
    main()