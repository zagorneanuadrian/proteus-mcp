"""Automated verification suite for proteus-mcp-unified (engine, fix86, atomic rollback,
preview rendering, AVR assembler, CLI, and MCP stdio server)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import server


def run_engine_tests() -> None:
    print("1. Testing proteus_info()...")
    info = server.proteus_info()
    assert info["installed"], f"Proteus not detected: {info}"
    assert info["fix86_enabled"] is True
    print(f"   Proteus: {info['proteus_home']} | Libs: {info['library_stats']}")

    with tempfile.TemporaryDirectory(prefix="proteus-unified-test-") as tmp:
        tmp_dir = Path(tmp)
        proj = str(tmp_dir / "TestUnified.pdsprj")
        prev = str(tmp_dir / "TestUnified.png")

        parts = [
            {"device": "LOGICSTATE", "ref": "SW1", "x": -15, "y": 4, "properties": {"STATE": "1"}},
            {"device": "RES", "ref": "R1", "value": "330", "x": 0, "y": 4},
            {"device": "LED-RED", "ref": "D1", "x": 12, "y": -1},
        ]
        spec = dict(
            dest=proj,
            components=parts,
            connections=[{"from": "SW1.Q0", "to": "R1.1"}, {"from": "R1.2", "to": "D1.A"}],
            terminals=[{"pin": "D1.K", "net": "GND"}],
            overwrite=True,
            allow_terminal_fallback=False,
            strict=True,
            preview_out=prev,
        )

        print("2. Testing proteus_build_and_preview() with strict fix86...")
        res = server.proteus_build_and_preview(**spec)
        assert res["fix86"]["origin_first"] is True
        assert res["fix86"]["two_ends"] is True
        assert res["fix86"]["roundtrip"] is True
        assert res["fix86"]["wires"] == 3 and res["fix86"]["parts"] == 3
        assert Path(prev).is_file() and Path(prev).stat().st_size > 1000
        print(f"   Built & previewed OK: {res['fix86']}")

        print("3. Testing atomic rollback on invalid pin & duplicate ref...")
        original_bytes = Path(proj).read_bytes()
        for bad_override, label in [
            ({"connections": [{"from": "SW1.INVALID", "to": "D1.A"}]}, "invalid pin"),
            ({"components": parts + [parts[0]]}, "duplicate ref"),
        ]:
            try:
                server.proteus_build_schematic(**({k: v for k, v in spec.items() if k != "preview_out"} | bad_override))
            except Exception as exc:
                print(f"   Correctly rejected ({label}): {str(exc)[:100]}")
            else:
                raise AssertionError(f"Expected failure for {label}")
            assert Path(proj).read_bytes() == original_bytes, f"File corrupted after {label}!"

        print("4. Testing surgical edits + proteus_verify_project() + proteus_repair86()...")
        step_proj = str(tmp_dir / "Steps.pdsprj")
        server.proteus_create_project(step_proj, overwrite=True)
        server.proteus_place_component(step_proj, **parts[0])
        server.proteus_place_component(step_proj, **parts[1])
        server.proteus_set_component(step_proj, "R1", value="470")
        insp = server.proteus_inspect_project(step_proj)
        assert len(insp["components"]) == 2
        ver = server.proteus_verify_project(proj, strict=True)
        assert ver["ok"] is True
        repaired = str(tmp_dir / "Repaired.pdsprj")
        rep = server.proteus_repair86(proj, repaired, overwrite=True, strict=True)
        assert rep["fix86"]["roundtrip"] is True
        print("   Surgical edits, verify, and repair86 OK.")

        print("5. Testing built-in AVR assembler...")
        asm_code = """
        .equ DDRB = 0x24
        .equ PORTB = 0x25
        start:
            ldi r16, 0xFF
            sts DDRB, r16
            sts PORTB, r16
        loop:
            rjmp loop
        """
        hex_out = str(tmp_dir / "blink.hex")
        asm_res = server.proteus_assemble_avr(code=asm_code, out_path=hex_out)
        assert asm_res["ok"] and Path(hex_out).read_text(encoding="ascii").strip().endswith(":00000001FF")
        print(f"   AVR assembler OK: {asm_res['instructions']} instructions, {asm_res['size_bytes']} bytes.")

        print("6. Testing CLI runner (cli.py tools)...")
        proc = subprocess.run(
            [sys.executable, str(_ROOT / "cli.py"), "tools"],
            capture_output=True,
            text=True,
            check=True,
        )
        tools = json.loads(proc.stdout)
        assert "proteus_build_and_preview" in tools and "proteus_repair86" in tools
        print(f"   CLI OK: {len(tools)} tools exposed.")


async def run_mcp_stdio_test() -> None:
    print("7. Testing real MCP stdio handshake (list_tools)...")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=[str(_ROOT / "server.py")])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            names = [t.name for t in result.tools]
            assert "proteus_build_and_preview" in names
            assert "proteus_repair86" in names
            assert "proteus_assemble_avr" in names
            assert "proteus_focus" in names
            assert "proteus_gui_wire" in names
            print(f"   MCP stdio handshake OK: {len(names)} tools registered.")


if __name__ == "__main__":
    run_engine_tests()
    asyncio.run(run_mcp_stdio_test())
    print("\nALL UNIFIED PROTEUS MCP TESTS PASSED!")
