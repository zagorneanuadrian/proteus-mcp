"""Zero-dependency AVR (.asm -> Intel .hex) assembler for ATmega328P / Arduino UNO labs.
Useful as an offline fallback when avr-gcc / arduino-cli is unavailable or for pure AVR assembly labs."""
from __future__ import annotations

from pathlib import Path
import re
import struct
import sys
from typing import Any


def assemble_text(asm_code: str) -> tuple[str, int, int]:
    """Assemble AVR assembly source text into Intel HEX format.
    Returns (hex_text, instruction_count, size_bytes)."""
    constants: dict[str, int] = {}
    labels: dict[str, int] = {}
    lines: list[tuple[int, str, list[str], int]] = []
    pc = 0

    for line_no, raw in enumerate(asm_code.splitlines(), 1):
        line = raw.partition(";")[0].strip().lower()
        if not line or line in (".cseg", ".org 0"):
            continue
        if line.startswith(".equ "):
            parts = line[5:].split("=", 1)
            if len(parts) != 2:
                raise ValueError(f"Line {line_no}: invalid .equ directive: {raw}")
            name, expr = parts[0].strip(), parts[1].strip()
            if name in constants:
                raise ValueError(f"Line {line_no}: duplicate constant '{name}'")
            constants[name] = int(expr, 0)
        elif line.endswith(":"):
            lbl = line[:-1].strip()
            if lbl in labels:
                raise ValueError(f"Line {line_no}: duplicate label '{lbl}'")
            labels[lbl] = pc
        else:
            tokens = [t for t in re.split(r"[ ,\t]+", line) if t]
            op, args = tokens[0], tokens[1:]
            lines.append((pc, op, args, line_no))
            pc += 2 if op in ("lds", "sts") else 1

    def val(s: str) -> int:
        return constants[s] if s in constants else int(s, 0)

    def reg(s: str) -> int:
        if not re.fullmatch(r"r([0-9]|[12][0-9]|3[01])", s):
            raise ValueError(f"Invalid register '{s}'")
        return int(s[1:])

    rom: list[int] = []
    for pc, op, args, line_no in lines:
        try:
            if len(rom) != pc:
                raise ValueError("Internal PC mismatch")
            if op == "nop":
                rom.append(0x0000)
            elif op == "ret":
                rom.append(0x9508)
            elif op == "reti":
                rom.append(0x9518)
            elif op == "cli":
                rom.append(0x94F8)
            elif op == "sei":
                rom.append(0x9478)
            elif op in ("ldi", "ori", "andi", "cpi"):
                d, k = reg(args[0]), val(args[1])
                if d < 16 or k not in range(256):
                    raise ValueError(f"Register must be r16-r31 and immediate 0-255: {args}")
                base = {"ldi": 0xE000, "ori": 0x6000, "andi": 0x7000, "cpi": 0x3000}[op]
                rom.append(base | ((k & 0xF0) << 4) | ((d - 16) << 4) | (k & 0x0F))
            elif op in ("mov", "or", "and", "eor", "add", "sub", "cp"):
                d, r = reg(args[0]), reg(args[1])
                base = {
                    "mov": 0x2C00,
                    "or": 0x2800,
                    "and": 0x2000,
                    "eor": 0x2400,
                    "add": 0x0C00,
                    "sub": 0x1800,
                    "cp": 0x1400,
                }[op]
                rom.append(base | (d << 4) | (r & 0x0F) | ((r & 0x10) << 5))
            elif op in ("lds", "sts"):
                d_str, a_str = args if op == "lds" else args[::-1]
                rom.extend([(0x9000 if op == "lds" else 0x9200) | (reg(d_str) << 4), val(a_str)])
            elif op in ("in", "out"):
                r_str, a_str = args if op == "in" else args[::-1]
                a = val(a_str)
                if a not in range(64):
                    raise ValueError(f"I/O address out of range (0-63): {a}")
                base = 0xB000 if op == "in" else 0xB800
                rom.append(base | ((a & 0x30) << 5) | (reg(r_str) << 4) | (a & 0x0F))
            elif op in ("sbrc", "sbrs"):
                bit = val(args[1])
                if bit not in range(8):
                    raise ValueError(f"Bit index must be 0-7: {args}")
                rom.append((0xFC00 if op == "sbrc" else 0xFE00) | (reg(args[0]) << 4) | bit)
            elif op in ("dec", "inc", "com", "neg", "swap"):
                d = reg(args[0])
                base = {"dec": 0x940A, "inc": 0x9403, "com": 0x9400, "neg": 0x9401, "swap": 0x9402}[op]
                rom.append(base | (d << 4))
            elif op in ("rjmp", "rcall", "brne", "breq", "brlo", "brsh"):
                if args[0] not in labels:
                    raise ValueError(f"Unknown label '{args[0]}'")
                rel = labels[args[0]] - pc - 1
                limit = 2048 if op in ("rjmp", "rcall") else 64
                if not (-limit <= rel < limit):
                    raise ValueError(f"Relative jump out of range ({rel}) to '{args[0]}'")
                if op == "rjmp":
                    rom.append(0xC000 | (rel & 0x0FFF))
                elif op == "rcall":
                    rom.append(0xD000 | (rel & 0x0FFF))
                else:
                    base = {"brne": 0xF401, "breq": 0xF001, "brlo": 0xF000, "brsh": 0xF400}[op]
                    rom.append(base | ((rel & 0x7F) << 3))
            else:
                raise ValueError(f"Unsupported AVR opcode '{op}'")
        except Exception as exc:
            raise ValueError(f"Line {line_no} ({op} {' '.join(args)}): {exc}") from exc

    data = struct.pack(f"<{len(rom)}H", *rom)
    if not (0 < len(data) <= 32256):
        raise ValueError(f"Assembled firmware size ({len(data)} bytes) does not fit ATmega328P flash (max 32256 bytes)")

    records: list[str] = []
    for addr in range(0, len(data), 16):
        block = data[addr : addr + 16]
        rec = bytes([len(block), addr >> 8, addr & 0xFF, 0]) + block
        checksum = (-sum(rec)) & 0xFF
        records.append(":" + (rec + bytes([checksum])).hex().upper())
    records.append(":00000001FF")
    return "\n".join(records) + "\n", len(lines), len(data)


def assemble_avr(
    source_path: str = "",
    code: str = "",
    out_path: str = "",
) -> dict[str, Any]:
    """Assemble an AVR .asm file or inline assembly code to a Proteus-ready .hex file."""
    if source_path.strip():
        src = Path(source_path).resolve()
        if not src.exists():
            raise FileNotFoundError(f"AVR source file not found: {src}")
        asm_text = src.read_text(encoding="utf-8-sig")
        dst = Path(out_path).resolve() if out_path.strip() else src.with_suffix(".hex")
    elif code.strip():
        if not out_path.strip():
            raise ValueError("When providing inline `code`, you must specify `out_path` (e.g. 'C:\\...\\fw.hex').")
        asm_text = code
        dst = Path(out_path).resolve()
    else:
        raise ValueError("Provide either `source_path` or `code`.")

    hex_text, inst_count, size_bytes = assemble_text(asm_text)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(hex_text, encoding="ascii")
    return {
        "ok": True,
        "hex_path": str(dst),
        "instructions": inst_count,
        "size_bytes": size_bytes,
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python avr_asm.py <source.asm> [output.hex]", file=sys.stderr)
        sys.exit(1)
    res = assemble_avr(source_path=sys.argv[1], out_path=sys.argv[2] if len(sys.argv) > 2 else "")
    print(res)
