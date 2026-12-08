"""Environment discovery for Proteus 8.x and Arduino CLI on Windows."""
from __future__ import annotations

import os
from pathlib import Path
import winreg

PACKAGE_ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = PACKAGE_ROOT / "templates"
BLANK_TEMPLATE = TEMPLATES_DIR / "blank_default.pdsprj"


def _read_registry_proteus_install() -> Path | None:
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name) as entry:
                            disp, _ = winreg.QueryValueEx(entry, "DisplayName")
                            if "proteus" in str(disp).lower():
                                loc, _ = winreg.QueryValueEx(entry, "InstallLocation")
                                p = Path(str(loc).strip())
                                if (p / "BIN" / "PDS.EXE").exists():
                                    return p
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def find_proteus_home() -> Path:
    candidates: list[Path] = []
    env_home = os.environ.get("PROTEUS_HOME", "").strip()
    if env_home:
        candidates.append(Path(env_home))

    reg_home = _read_registry_proteus_install()
    if reg_home is not None:
        candidates.append(reg_home)

    candidates.extend([
        Path(r"D:\SCC\Proteus 8.6 SP2 Professional\Proteus 8 Professional"),
        Path(r"C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional"),
        Path(r"C:\Program Files\Labcenter Electronics\Proteus 8 Professional"),
        Path(r"D:\Proteus 8 Professional"),
    ])
    for cand in candidates:
        if (cand / "BIN" / "PDS.EXE").exists():
            return cand
    raise FileNotFoundError(
        "Proteus 8 installation not found. Set PROTEUS_HOME to the directory containing BIN\\PDS.EXE."
    )


def find_library_dirs(proteus_home: Path | None = None) -> list[Path]:
    home = proteus_home or find_proteus_home()
    candidates = [
        home / "LIBRARY",
        home / "DATA" / "LIBRARY",
        Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\LIBRARY"),
    ]
    seen: set[Path] = set()
    out: list[Path] = []
    for d in candidates:
        if d.exists() and d.is_dir():
            r = d.resolve()
            if r not in seen:
                seen.add(r)
                out.append(d)
    return out


def find_arduino_cli() -> tuple[Path | None, Path | None]:
    """Return (arduino_cli_exe, arduino_data_dir)."""
    cli_candidates = []
    if os.environ.get("ARDUINO_CLI"):
        cli_candidates.append(Path(os.environ["ARDUINO_CLI"]))
    cli_candidates.extend([
        Path(r"D:\SCC\Arduino\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"),
        Path(r"C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / r"Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe",
    ])
    cli_exe = next((p for p in cli_candidates if p.exists() and p.is_file()), None)
    if cli_exe is None:
        import shutil
        w = shutil.which("arduino-cli")
        if w:
            cli_exe = Path(w)

    data_candidates = []
    if os.environ.get("ARDUINO_DIRECTORIES_DATA"):
        data_candidates.append(Path(os.environ["ARDUINO_DIRECTORIES_DATA"]))
    data_candidates.extend([
        Path(r"D:\SCC\Arduino15"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Arduino15",
    ])
    data_dir = next(
        (d for d in data_candidates if d.exists() and (d / "packages").exists()),
        None,
    )
    return cli_exe, data_dir
