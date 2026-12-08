"""Fast indexer and metadata reader for installed Proteus 8.x .LIB device libraries."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import struct
from typing import Any

from env import find_library_dirs
from proteus_lib import devices as dev_mod
from proteus_lib.dsn import DsnError, GRID

# Lower priority number wins when multiple libraries define the same device name (e.g. DEVICE.LIB vs DEVIEEE.LIB).
_PREFERRED_LIBS = [
    "SYSDVC.LIB",
    "ArduinoTEP.LIB",
    "DEVICE.LIB",
    "ACTIVE.LIB",
    "DISPLAY.LIB",
    "ANALOG.LIB",
    "TTL.LIB",
    "CMOS.LIB",
    "MICRO.LIB",
    "AVR.LIB",
    "PIC16.LIB",
    "PIC18.LIB",
    "MEMORY.LIB",
    "OPTICAL.LIB",
    "TRANSDUCERS.LIB",
    "TRANSISTORS.LIB",
    "DIODES.LIB",
    "SWITCHES.LIB",
    "CONNECTORS.LIB",
    "RELAYS.LIB",
    "OPAMP.LIB",
    "COMPARATOR.LIB",
    "ADC.LIB",
    "DAC.LIB",
    "ASIMMDLS.LIB",
    "DSIMMDLS.LIB",
]
_PREFERRED_RANK = {name.upper(): idx for idx, name in enumerate(_PREFERRED_LIBS)}

# Friendly aliases -> exact Proteus library device names.
DEVICE_ALIASES = {
    "OSCILLOSCOPE": "$IOSCILLOSCOPE",
    "SCOPE": "$IOSCILLOSCOPE",
    "DIGITAL OSCILLOSCOPE": "$IOSCILLOSCOPE",
    "VIRTUAL TERMINAL": "$IVIRTUAL TERMINAL",
    "VTERM": "$IVIRTUAL TERMINAL",
    "TERMINAL": "$IVIRTUAL TERMINAL",
    "SERIAL TERMINAL": "$IVIRTUAL TERMINAL",
    "LOGIC ANALYSER": "$ILOGIC ANALYSER",
    "LOGIC ANALYZER": "$ILOGIC ANALYSER",
    "I2C DEBUGGER": "$II2C DEBUGGER",
    "SPI DEBUGGER": "$ISPI DEBUGGER",
    "DC VOLTMETER": "$IDC VOLTMETER",
    "VOLTMETER": "$IDC VOLTMETER",
    "DC AMMETER": "$IDC AMMETER",
    "AMMETER": "$IDC AMMETER",
    "AC VOLTMETER": "$IAC VOLTMETER",
    "AC AMMETER": "$IAC AMMETER",
    "SIGNAL GENERATOR": "$ISIGNAL GENERATOR",
    "COUNTER TIMER": "$ICOUNTER TIMER",
    "PATTERN GENERATOR": "$IPATTERN GENERATOR",
    "WATTMETER": "$IWATTMETER",
    "ARDUINO UNO R3": "ARDUINO UNO",
    "ARDUINO_UNO": "ARDUINO UNO",
    "UNO": "ARDUINO UNO",
    "RESISTOR": "RES",
    "CAPACITOR": "CAP",
    "PUSH BUTTON": "BUTTON",
    "PUSHBUTTON": "BUTTON",
    "POTENTIOMETER": "POT-HG",
    "POT": "POT-HG",
    "LCD 16X2": "LM016L",
    "LCD16X2": "LM016L",
    "16X2 LCD": "LM016L",
}


@dataclass(frozen=True)
class LibEntry:
    name: str
    library: str
    lib_path: Path
    offset: int
    timestamp: int
    priority: int


def _lib_priority(filename: str) -> int:
    up = filename.upper()
    if up in _PREFERRED_RANK:
        return _PREFERRED_RANK[up]
    if "IEEE" in up or "IPC7351" in up:
        return 900
    return 500


class LibraryIndex:
    """Lazy, cached index of all DEVICE LIBRARY (.LIB) files in Proteus."""

    def __init__(self, lib_dirs: list[Path] | None = None):
        self.lib_dirs = lib_dirs if lib_dirs is not None else find_library_dirs()
        self._entries: dict[str, list[LibEntry]] = {}
        self._lib_files: list[Path] = []
        self._loaded = False

    def ensure_loaded(self) -> None:
        if self._loaded:
            return
        seen_paths: set[Path] = set()
        for lib_dir in self.lib_dirs:
            if not lib_dir.exists():
                continue
            for lf in sorted(lib_dir.glob("*.LIB")):
                res = lf.resolve()
                if res in seen_paths:
                    continue
                seen_paths.add(res)
                try:
                    with lf.open("rb") as f:
                        hdr = f.read(32)
                        if len(hdr) != 32 or not hdr.startswith(b"DEVICE LIBRARY\x1a\x00"):
                            continue
                        _, _, _, count, _flags, _ = struct.unpack("<16sIIHHI", hdr)
                        if not (0 < count < 50000):
                            continue
                        table = f.read(count * 80)
                except OSError:
                    continue
                self._lib_files.append(lf)
                prio = _lib_priority(lf.name)
                for i in range(count):
                    rec = table[i * 80 : (i + 1) * 80]
                    if len(rec) < 80:
                        break
                    name = rec[:64].split(b"\x00", 1)[0].decode("latin-1").strip()
                    if not name:
                        continue
                    off, ts, _, _ = struct.unpack_from("<IIII", rec, 64)
                    entry = LibEntry(
                        name=name,
                        library=lf.name,
                        lib_path=lf,
                        offset=off,
                        timestamp=ts,
                        priority=prio,
                    )
                    self._entries.setdefault(name.upper(), []).append(entry)
        for lst in self._entries.values():
            lst.sort(key=lambda e: (e.priority, e.library.upper()))
        self._loaded = True

    def stats(self) -> dict[str, Any]:
        self.ensure_loaded()
        return {
            "library_dirs": [str(d) for d in self.lib_dirs],
            "device_libraries": len(self._lib_files),
            "unique_devices": len(self._entries),
            "total_records": sum(len(v) for v in self._entries.values()),
        }

    def resolve(self, device: str, library: str = "") -> LibEntry:
        self.ensure_loaded()
        raw = device.strip()
        key = raw.upper()
        if key in DEVICE_ALIASES and key not in self._entries:
            key = DEVICE_ALIASES[key].upper()
        candidates = self._entries.get(key)
        if not candidates:
            # Try stripping leading/trailing whitespace or replacing underscores with spaces
            alt = key.replace("_", " ")
            candidates = self._entries.get(alt) or self._entries.get(DEVICE_ALIASES.get(alt, "").upper())
        if not candidates:
            suggestions = [e.name for e in self.search_entries(raw, limit=8)]
            raise KeyError(
                f"Device {device!r} not found in installed Proteus libraries."
                + (f" Closest matches: {suggestions}" if suggestions else "")
            )
        if library.strip():
            want = library.strip().upper()
            if not want.endswith(".LIB"):
                want_lib = want + ".LIB"
            else:
                want_lib = want
            for c in candidates:
                if c.library.upper() in (want, want_lib):
                    return c
            raise KeyError(
                f"Device {device!r} not found in library {library!r}. Available in: {[c.library for c in candidates]}"
            )
        return candidates[0]

    def read_blob(self, entry: LibEntry) -> bytes:
        with entry.lib_path.open("rb") as f:
            f.seek(entry.offset)
            sz_raw = f.read(4)
            if len(sz_raw) != 4:
                raise DsnError(f"Truncated device blob for {entry.name} in {entry.library}")
            sz = struct.unpack("<I", sz_raw)[0]
            f.seek(entry.offset)
            blob = f.read(sz)
            if len(blob) != sz:
                raise DsnError(f"Truncated device blob for {entry.name} ({len(blob)}/{sz})")
            return blob

    def search_entries(self, query: str, library: str = "", limit: int = 30) -> list[LibEntry]:
        self.ensure_loaded()
        q = query.strip().upper()
        lib_filter = library.strip().upper()
        if lib_filter and not lib_filter.endswith(".LIB"):
            lib_filter_lib = lib_filter + ".LIB"
        else:
            lib_filter_lib = lib_filter

        alias_target = DEVICE_ALIASES.get(q, "").upper()
        tokens = [t for t in re.split(r"[\s\-_/]+", q) if t]

        scored: list[tuple[int, int, str, LibEntry]] = []
        for up_name, entries in self._entries.items():
            entry = entries[0]
            if lib_filter:
                matched = next((e for e in entries if e.library.upper() in (lib_filter, lib_filter_lib)), None)
                if matched is None:
                    continue
                entry = matched
            if not q:
                scored.append((5, entry.priority, up_name, entry))
                continue
            if up_name == q or (alias_target and up_name == alias_target):
                rank = 0
            elif up_name.startswith(q):
                rank = 1
            elif q in up_name:
                rank = 2
            elif tokens and all(t in up_name for t in tokens):
                rank = 3
            elif lib_filter and q in entry.library.upper():
                rank = 4
            else:
                continue
            scored.append((rank, entry.priority, up_name, entry))
        scored.sort(key=lambda x: (x[0], x[1], len(x[2]), x[2]))
        return [item[3] for item in scored[:limit]]

    def parse_metadata(self, entry: LibEntry, blob: bytes | None = None) -> dict[str, Any]:
        blob = blob if blob is not None else self.read_blob(entry)
        sz, script_off, pins_n = struct.unpack_from("<IIH", blob, 0)
        script = blob[4 + script_off :].rstrip(b"\x00").decode("latin-1", errors="replace")

        sections: dict[str, list[str]] = {}
        cur: str | None = None
        for line in script.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("{*") and s.endswith("}"):
                cur = s[2:-1].upper()
                sections.setdefault(cur, [])
            elif s.startswith("*"):
                cur = s[1:].upper()
                sections.setdefault(cur, [])
            elif cur is not None:
                sections[cur].append(s)

        dev_lines = sections.get("DEVICE", [])
        is_active = any("ACTIVE=" in l.upper() for l in dev_lines)
        prefix = ""
        for l in dev_lines:
            m = re.match(r"\{?PREFIX=([^}]+)\}?", l, re.I)
            if m:
                prefix = m.group(1).strip()

        index_info: dict[str, str] = {}
        for l in sections.get("INDEX", []):
            m = re.match(r"\{([^=}]+)=([^}]*)\}", l)
            if m:
                index_info[m.group(1).strip().upper()] = m.group(2).strip()

        propdefs: dict[str, str] = {}
        for l in sections.get("PROPDEFS", []):
            m = re.match(r"\{([^=}]+)=([^}]*)\}", l)
            if m:
                propdefs[m.group(1).strip()] = m.group(2).strip()

        comp_props: list[str] = []
        comp_props_dict: dict[str, str] = {}
        default_val = ""
        for l in sections.get("COMPONENT", []):
            m = re.match(r"\{([^=}]+)=([^}]*)\}", l)
            if not m:
                continue
            k, v = m.group(1).strip(), m.group(2).strip()
            if k.upper() == "VALUE":
                default_val = v
            elif k.upper() == "PACKAGE" and v.upper() == "NULL":
                continue
            else:
                comp_props.append(f"{{{k}={v}}}")
                comp_props_dict[k] = v

        # Parse pin table directly from blob!
        pins_info: list[dict[str, Any]] = []
        bbox_grid: list[float] | None = None
        try:
            raw_table = dev_mod.parse_pin_table_from_blob(blob, pins_n)
            computed = dev_mod.pins_from_table(raw_table, [0, 0], 0, 0, device_name=entry.name)
            dir_names = {(-1, 0): "left", (1, 0): "right", (0, 1): "up", (0, -1): "down"}
            vis_xs, vis_ys = [], []
            for p in computed:
                gx, gy = round(p["xy"][0] / GRID, 3), round(p["xy"][1] / GRID, 3)
                if not p["hidden"]:
                    vis_xs.append(gx)
                    vis_ys.append(gy)
                pins_info.append({
                    "slot": p["slot"],
                    "name": p["name"],
                    "number": p["number"],
                    "side": dir_names.get(tuple(p["out"]), str(p["out"])),
                    "rel_grid": [gx, gy],
                    "hidden": p["hidden"],
                    "bus": p["bus"],
                })
            if vis_xs and vis_ys:
                bbox_grid = [min(vis_xs), min(vis_ys), max(vis_xs), max(vis_ys)]
        except DsnError:
            pass

        return {
            "device": entry.name,
            "library": entry.library,
            "lib_path": str(entry.lib_path),
            "timestamp": entry.timestamp,
            "blob_bytes": len(blob),
            "pin_count": pins_n,
            "is_active": is_active,
            "prefix": prefix,
            "default_value": default_val,
            "category": index_info.get("CAT", ""),
            "subcategory": index_info.get("SUBCAT", ""),
            "description": index_info.get("DESC", ""),
            "manufacturer": index_info.get("MFR", ""),
            "default_properties": comp_props_dict,
            "props_text": "\n".join(comp_props) + ("\n" if comp_props else ""),
            "configurable_properties": {
                k: v for k, v in propdefs.items() if "HIDDEN" not in v.upper()
            },
            "bbox_rel_grid": bbox_grid,
            "pins": pins_info,
        }


_GLOBAL_INDEX: LibraryIndex | None = None


def get_index() -> LibraryIndex:
    global _GLOBAL_INDEX
    if _GLOBAL_INDEX is None:
        _GLOBAL_INDEX = LibraryIndex()
    return _GLOBAL_INDEX
