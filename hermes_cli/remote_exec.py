"""Remote workspace execution (FORGE).

When the terminal backend is ssh (TERMINAL_SSH_* env), workspace paths that
live on the ssh target (e.g. a WSL checkout such as
/home/thinkpadwinbash/workspaces/gridnode-terminal) are served through the
SAME bridge the terminal tool uses. This keeps LIVE BUILD coherent: FILES
and DIFF resolve against the active project wherever it lives, instead of
failing against the local (backend) filesystem.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
from typing import Any, Dict, List, Optional, Tuple

_CONTROL_SOCKET = "/tmp/hermes-ssh/forge-remote.sock"


def ssh_env() -> Dict[str, str]:
    """The configured ssh bridge (mirrors tools.terminal_tool env keys)."""
    host = os.getenv("TERMINAL_SSH_HOST", "").strip()
    user = os.getenv("TERMINAL_SSH_USER", "").strip()
    port = os.getenv("TERMINAL_SSH_PORT", "22").strip() or "22"
    key = os.getenv("TERMINAL_SSH_KEY", "").strip()
    if not (host and user and key):
        return {}
    return {"host": host, "user": user, "port": port, "key": key}


def is_remote_path(path: Optional[str]) -> bool:
    """True when the path lives on the ssh target's home (e.g. WSL)."""
    env = ssh_env()
    if not env or not path:
        return False
    prefix = f"/home/{env['user']}/"
    p = str(path)
    return p == prefix.rstrip("/") or p.startswith(prefix)


def run_remote(argv: List[str], cwd: Optional[str] = None,
               timeout: int = 60, stdin_data: Optional[str] = None) -> Tuple[int, str, str]:
    """Run argv on the remote host (optionally after cd cwd). Never raises
    on a non-zero exit; returns (returncode, stdout, stderr)."""
    env = ssh_env()
    if not env:
        return 127, "", "remote ssh not configured"
    cmd = [
        "ssh", "-p", env["port"], "-i", env["key"],
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ControlMaster=auto",
        "-o", f"ControlPath={_CONTROL_SOCKET}",
        "-o", "ControlPersist=300",
        f"{env['user']}@{env['host']}",
    ]
    remote = shlex.join(argv)
    if cwd:
        remote = f"cd {shlex.quote(str(cwd))} && " + remote
    try:
        kwargs = (
            {"input": stdin_data}
            if stdin_data is not None
            else {"stdin": subprocess.DEVNULL}
        )
        proc = subprocess.run(
            cmd + [remote],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
            **kwargs,
        )
    except subprocess.TimeoutExpired:
        return 124, "", "remote invocation timed out"
    except (OSError, subprocess.SubprocessError):
        return 127, "", "remote invocation failed"
    return proc.returncode, proc.stdout, proc.stderr


_REMOTE_LISTING_SCRIPT = """import json, os, sys, mimetypes
p = sys.argv[1]
try:
    names = sorted(os.listdir(p))
except OSError as e:
    print(json.dumps({"error": str(e)}))
    sys.exit(1)
out = []
for n in names:
    fp = os.path.join(p, n)
    try:
        st = os.lstat(fp)
        d = os.path.isdir(fp)
        out.append({"name": n, "is_directory": d,
                    "size": None if d else st.st_size,
                    "mtime": st.st_mtime,
                    "mime_type": None if d else (mimetypes.guess_type(n)[0] or "application/octet-stream")})
    except OSError:
        pass
print(json.dumps(out))
"""


def remote_listing(path: str, timeout: int = 60) -> List[Dict[str, Any]]:
    """Directory listing on the remote host (same shape as the local
    managed-files entries). Raises OSError when the directory is unreadable."""
    code, out, err = run_remote(
        ["python3", "-", str(path)], stdin_data=_REMOTE_LISTING_SCRIPT, timeout=timeout
    )
    if code != 0:
        raise OSError(err.strip() or out.strip() or "remote listing failed")
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise OSError(f"remote listing returned invalid data: {exc}")
    if isinstance(data, dict) and data.get("error"):
        raise OSError(str(data["error"]))
    return data


def remote_read_text(path: str, timeout: int = 60) -> str:
    """Read a text file on the remote host."""
    code, out, err = run_remote(["cat", str(path)], timeout=timeout)
    if code != 0:
        raise OSError(err.strip() or out.strip() or "remote read failed")
    return out
