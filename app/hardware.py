"""Hardware detection and inference-backend selection."""

import json
import platform
import subprocess
import sys

from .paths import user_dir

CACHE = user_dir() / "hardware.json"


def _query():
    # One PowerShell call keeps startup fast while still getting exact fields.
    command = (
        "$cpu = Get-CimInstance Win32_Processor | "
        "Select-Object Name,NumberOfCores,NumberOfLogicalProcessors; "
        "$gpus = Get-CimInstance Win32_VideoController | "
        "Select-Object Name,DriverVersion,AdapterRAM; "
        "$vram = Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\"
        "{4d36e968-e325-11ce-bfc1-08002be10318}\\*' -ErrorAction SilentlyContinue | "
        "Where-Object { $_.'HardwareInformation.qwMemorySize' } | "
        "ForEach-Object { [PSCustomObject]@{ Name=$_.DriverDesc; "
        "VRAM=[uint64]$_.'HardwareInformation.qwMemorySize' } }; "
        "[PSCustomObject]@{ cpu=$cpu; gpus=$gpus; vram=$vram } | "
        "ConvertTo-Json -Compress -Depth 5")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout.strip()
        return json.loads(out) if out else {}
    except Exception:
        return {}


def _as_list(value):
    if isinstance(value, dict):
        return [value]
    return value or []


def _board():
    raw = _query()
    cpus = _as_list(raw.get("cpu"))
    gpus = _as_list(raw.get("gpus"))
    vram = {v["Name"]: v["VRAM"] for v in _as_list(raw.get("vram")) if v.get("Name")}

    cpu = cpus[0] if cpus else {}
    cpu_info = {
        "name": (cpu.get("Name") or platform.processor() or platform.machine()).strip(),
        "cores": cpu.get("NumberOfCores"),
        "threads": cpu.get("NumberOfLogicalProcessors"),
    }

    gpu_list = []
    for g in gpus:
        name = (g.get("Name") or "").strip()
        low = name.lower()
        if not name or any(k in low for k in ("virtual", "remote", "basic display")):
            continue
        size = vram.get(name) or g.get("AdapterRAM")
        gpu_list.append({
            "name": name,
            "vram_gb": round(size / 2 ** 30, 1) if size else None,
            "driver": g.get("DriverVersion"),
        })

    return {
        "cpu": cpu_info,
        "gpus": gpu_list,
    }


def detect() -> dict:
    if sys.platform == "darwin":
        from .mac_runtime import hardware

        return hardware()

    import onnxruntime as ort

    board = None
    try:
        board = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        board = None
    if not board:
        board = _board()
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(board, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    providers = ort.get_available_providers()
    dml = "DmlExecutionProvider" in providers
    return {
        **board,
        "providers": providers,
        "dml_available": dml,
        "recommended": "dml" if dml else "cpu",
    }
