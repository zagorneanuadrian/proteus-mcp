"""Proteus 8.6 compatibility layer: atomic transactions, $MKRORIGIN ordering,
hidden property padding, integrity verification, and .MDF VSM model extraction."""
from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from typing import Any, Callable
import zipfile

import env
from proteus_lib import dsn, pdsprj, schematic as sch


def check_duplicate_refs(components: list[dict[str, Any]] | None) -> None:
    """Reject duplicate component reference designators before building."""
    if not components:
        return
    seen: set[str] = set()
    dups: list[str] = []
    for spec in components:
        ref = str(spec.get("ref") or "").strip().upper()
        if not ref:
            continue
        if ref in seen:
            dups.append(ref)
        seen.add(ref)
    if dups:
        raise ValueError(f"Duplicate component ref(s): {', '.join(sorted(set(dups)))}")


def extract_models(project: Path | str, destination: Path | str) -> dict[str, bytes]:
    """Resolve MODFILE references from installed Proteus MODELS/*.LML libraries.
    Never overwrites existing user .MDF files with different contents."""
    dest_dir = Path(destination)
    models_dir = env.find_proteus_home() / "MODELS"
    needed: set[str] = set()
    for comp in sch.components(str(project), with_pins=False):
        raw_mod = str(comp.get("properties", {}).get("MODFILE", "")).strip().upper()
        name = raw_mod.removesuffix(".MDF")
        if name and re.fullmatch(r"[A-Z0-9_-]+", name):
            if not (models_dir / f"{name}.MDF").exists():
                needed.add(name)

    output: dict[str, bytes] = {}
    if not needed or not models_dir.is_dir():
        return output

    for lml_path in sorted(models_dir.glob("*.LML")):
        if not needed:
            break
        try:
            with lml_path.open("rb") as src:
                header = src.read(32)
                if len(header) < 32 or not header.startswith(b"MODEL LIBRARY\x1a"):
                    continue
                count = struct.unpack_from("<H", header, 24)[0]
                index = src.read(count * 32)
                for offset in range(0, len(index), 32):
                    if offset + 24 > len(index):
                        break
                    name = index[offset : offset + 20].split(b"\x00", 1)[0].decode("latin1").upper()
                    if name not in needed:
                        continue
                    data_off = struct.unpack_from("<I", index, offset + 20)[0]
                    src.seek(data_off)
                    len_bytes = src.read(4)
                    if len(len_bytes) < 4:
                        continue
                    length = struct.unpack_from("<I", len_bytes, 0)[0]
                    if not (0 < length < 16_777_216):
                        continue
                    data = src.read(length)
                    if len(data) != length or not data.startswith(b"LISA MODEL DESCRIPTION"):
                        continue
                    output[f"{name}.MDF"] = data
                    needed.remove(name)
        except OSError:
            continue

    missing = [name for name in sorted(needed) if not (dest_dir / f"{name}.MDF").is_file()]
    if missing:
        raise ValueError(f"Missing local VSM model file(s): {', '.join(m + '.MDF' for m in missing)}")
    return output


def normalize_dsn(raw: bytes) -> bytes:
    """Place $MKRORIGIN first in the ROOT.DSN symbol table without shifting DSN addresses."""
    limit = dsn.parse(raw).circuit
    start = pos = raw.index(b"\xfe\xff", 0, limit) + 2
    records: list[tuple[bytes, bytes]] = []
    while pos < limit and raw[pos]:
        name_len = raw[pos]
        name = raw[pos + 1 : pos + 1 + name_len]
        size = struct.unpack_from("<I", raw, pos + 5 + name_len)[0]
        end = pos + 5 + name_len + size
        if size < 4 or end > limit:
            raise ValueError("Invalid symbol block in ROOT.DSN")
        records.append((name, raw[pos:end]))
        pos = end
    if raw[pos : pos + 3] != b"\x00\xfe\xff":
        raise ValueError("Unrecognized ROOT.DSN symbol table terminator")
    key = b"$MKRORIGIN"
    if sum(n == key for n, _ in records) != 1:
        raise ValueError("Missing unique $MKRORIGIN symbol in ROOT.DSN")
    ordered = b"".join(rec for name, rec in sorted(records, key=lambda item: item[0] != key))
    out = raw[:start] + ordered + raw[pos:]
    if len(out) != len(raw) or out[limit:] != raw[limit:]:
        raise ValueError("ROOT.DSN structure changed unexpectedly during normalization")
    return out


def fix_pdsprj(path: Path | str) -> dict[str, bool]:
    """Apply Proteus 8.6 binary fixes in place: $MKRORIGIN ordering & hidden property padding."""
    proj = str(path)
    raw = pdsprj.entries(proj)["ROOT.DSN"]
    normalized = normalize_dsn(raw)
    reordered = raw != normalized
    if reordered:
        pdsprj.replace(proj, {"ROOT.DSN": normalized})

    sheet = sch.load(proj)
    padded = False
    for part in sheet.components():
        if not part.get("props_inline") and 0 < part.get("props_n", 0) < 256:
            # Proteus 8.6 loader compatibility: pad short non-inline property blocks with trailing newlines.
            part["props"] = part["props"].ljust(260, b"\n")
            part["props_n"] = len(part["props"])
            padded = True
    if padded:
        sheet.reschedule()
        sch.save(proj, sheet)
    return {"origin_reordered": reordered, "props_padded": padded}


def verify_pdsprj(path: Path | str, strict: bool = False) -> dict[str, Any]:
    """Verify ZIP integrity, Proteus 8.6 symbol order, lossless DSN roundtrip, wire endpoints, and schematic checks."""
    proj = str(path)
    with zipfile.ZipFile(proj) as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Corrupted .pdsprj archive entry: {bad}")

    raw = pdsprj.entries(proj)["ROOT.DSN"]
    if raw != normalize_dsn(raw):
        raise ValueError("Symbol table order is not compatible with Proteus 8.6 ($MKRORIGIN must be first)")

    sheet = dsn.parse(raw)
    if sheet.build() != raw:
        raise ValueError("ROOT.DSN failed lossless roundtrip verification")

    ptr_counts = Counter(ptr for obj in sheet.objects for ptr in obj.get("pointers", []) if ptr)
    wires = sheet.wires()
    dangling_wires = sum(1 for w in wires if ptr_counts[w["start"]] != 2)
    if dangling_wires:
        raise ValueError(f"Found {dangling_wires} wire(s) without two valid connected endpoints")

    checks = sch.check(proj)
    if strict:
        power_nets = {"VCC", "VDD", "VSS", "GND", "POWER", "+5V", "+3V3", "+3.3V", "+12V"}
        singles = [
            s for s in checks.get("single_use_names", [])
            if str(s.get("name", "")).upper() not in power_nets
        ]
        if singles or checks.get("outside_sheet_border") or checks.get("pin_table_unreadable"):
            raise ValueError(f"Strict schematic validation failed: {checks}")

    return {
        "ok": True,
        "origin_first": True,
        "two_ends": True,
        "roundtrip": True,
        "wires": len(wires),
        "parts": len(sheet.components()),
        "checks": checks,
    }


def run_transaction(
    dest: str | Path,
    fn: Callable[[str], dict[str, Any]],
    *,
    strict: bool = False,
    overwrite: bool = False,
    copy_existing: bool = False,
    extract_vsm_models: bool = True,
) -> dict[str, Any]:
    """Execute a schematic creation/edit atomically in a temp folder, apply fix86 + verify + MDF extraction.
    If anything fails, the target .pdsprj is left completely untouched."""
    dst = Path(dest).resolve()
    if dst.suffix.lower() != ".pdsprj":
        raise ValueError("Target file must have a .pdsprj extension")
    if copy_existing:
        if not dst.exists():
            raise FileNotFoundError(f"Project file not found: {dst}")
    elif not overwrite and dst.exists():
        raise FileExistsError(f"Project already exists (pass overwrite=True to replace): {dst}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="proteus-tx-", dir=dst.parent) as tmp_dir:
        tmp_path = Path(tmp_dir) / dst.name
        if copy_existing:
            shutil.copyfile(dst, tmp_path)

        result = fn(str(tmp_path))
        if not isinstance(result, dict):
            result = {"result": result}

        fix_info = fix_pdsprj(tmp_path)
        verify_info = verify_pdsprj(tmp_path, strict=strict)

        extracted_models: list[str] = []
        if extract_vsm_models:
            extra = extract_models(tmp_path, dst.parent)
            for mod_name, data in extra.items():
                target_mod = dst.parent / mod_name
                if target_mod.exists() and target_mod.read_bytes() != data:
                    raise ValueError(f"Conflicting local VSM model already exists: {mod_name}")
            for mod_name, data in extra.items():
                target_mod = dst.parent / mod_name
                if not target_mod.exists():
                    staged = tmp_path.parent / mod_name
                    staged.write_bytes(data)
                    os.replace(staged, target_mod)
            extracted_models = sorted(extra.keys())

        result["fix86"] = {
            **fix_info,
            "origin_first": verify_info["origin_first"],
            "two_ends": verify_info["two_ends"],
            "roundtrip": verify_info["roundtrip"],
            "wires": verify_info["wires"],
            "parts": verify_info["parts"],
            "models_extracted": extracted_models,
        }
        result["project"] = str(dst)

        if overwrite or copy_existing:
            os.replace(tmp_path, dst)
        else:
            os.rename(tmp_path, dst)

    return result


def repair_pdsprj(source: str, dest: str, overwrite: bool = False, strict: bool = False) -> dict[str, Any]:
    """Repair an existing .pdsprj into a Proteus 8.6-compatible copy with verified symbols, properties, and MDF models."""
    src = Path(source).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Source project not found: {src}")
    if src.suffix.lower() != ".pdsprj":
        raise ValueError("Source file must have a .pdsprj extension")

    def _copy(tmp_path: str) -> dict[str, Any]:
        shutil.copyfile(src, tmp_path)
        return {"source": str(src)}

    return run_transaction(dest, _copy, strict=strict, overwrite=overwrite, copy_existing=False, extract_vsm_models=True)
