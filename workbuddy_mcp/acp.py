"""Read-only local discovery hints for a future ACP/native runner.

This module never connects to a port, never performs an ACP handshake and never returns
secrets from discovery files; it only reports presence, key names and candidate ports.
"""
import json
import os
import subprocess
from pathlib import Path

WORKBUDDY_PROCESS_NAMES = {"workbuddy.exe", "workbuddyai.exe"}
DISCOVERY_FILES = ("editor-sdk-recent-port.json",)
PORT_KEYS = ("port", "httpPort", "acpPort", "gatewayPort")
NOTE = ("Read-only discovery hints only: no port connection, ACP handshake or authentication was "
        "attempted. Secret values from discovery files are never returned. Real ACP trigger/cancel "
        "support still needs a separate verified adapter (see docs/acp-backend-evaluation.md).")


def workbuddy_processes() -> list[str]:
    """Names of running WorkBuddy desktop processes, best effort (Windows tasklist)."""
    if os.name != "nt":
        return []
    try:
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                encoding="mbcs", errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    names = []
    for line in result.stdout.splitlines():
        name = line.split(",", 1)[0].strip().strip('"')
        if name.lower() in WORKBUDDY_PROCESS_NAMES:
            names.append(name)
    return sorted(set(names))


def probe(profile: Path) -> dict:
    """Inspect discovery files and processes without opening sockets or returning secrets."""
    profile = Path(profile)
    files: dict[str, dict] = {}
    ports: list[int] = []
    for name in DISCOVERY_FILES:
        path = profile / name
        entry: dict = {"present": path.is_file()}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                entry["readable"] = False
            else:
                entry["readable"] = True
                if isinstance(data, dict):
                    entry["keys"] = sorted(str(key) for key in data.keys())[:20]
                    for key in PORT_KEYS:
                        value = data.get(key)
                        if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 65536:
                            entry["candidate_port"] = value
                            if value not in ports:
                                ports.append(value)
                            break
                else:
                    entry["shape"] = type(data).__name__
        files[name] = entry
    ipc = profile / "wbipc"
    ipc_names: list[str] = []
    if ipc.is_dir():
        try:
            ipc_names = sorted(path.name for path in ipc.iterdir())[:10]
        except OSError:
            ipc_names = []
    processes = workbuddy_processes()
    return {"verified": False, "connect_attempted": False,
            "workbuddy_running": bool(processes), "processes": processes,
            "discovery_files": files, "candidate_ports": ports,
            "ipc_present": ipc.is_dir(), "ipc_entries": len(ipc_names), "ipc_names": ipc_names,
            "note": NOTE}
