"""Proteus 8.x Professional Unified MCP Server.
Combines direct .pdsprj schematic building (proteus-mcp), Proteus 8.6 atomic transactions &
VSM MDF model extraction (SCC_MCP), AVR assembly fallback, Arduino compilation, offline PNG preview,
and PID-isolated live Proteus GUI & simulation control (proteus-gui-mcp + SCC_MCP)."""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

# Ensure local package imports work regardless of CWD
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError

import arduino as ard
import avr_asm
import builder as bld
import env as penv
import fix86
import gui
from lib_index import DEVICE_ALIASES, get_index
import preview
from proteus_lib import dsn, schematic as sch

# Extra helpful UTM / electronics lab aliases
DEVICE_ALIASES.update({
    "LOGIC STATE": "LOGICSTATE",
    "LOGICSTATE": "LOGICSTATE",
    "LOGIC PROBE": "LOGICPROBE (BIG)",
    "LED": "LED-RED",
    "RED LED": "LED-RED",
    "GREEN LED": "LED-GREEN",
    "YELLOW LED": "LED-YELLOW",
    "BLUE LED": "LED-BLUE",
    "SWITCH": "SW-SPST",
    "SERVO": "MOTOR-PWMSERVO",
    "NE555": "555",
})

mcp = FastMCP("proteus")


def _run_safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ToolError:
        raise
    except (ValueError, KeyError, OSError, RuntimeError, dsn.DsnError) as exc:
        raise ToolError(str(exc)) from exc


# ---------------------------------------------------------------------------
# 1. Environment & Library Discovery
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_info() -> dict[str, Any]:
    """Return installed Proteus 8 path, library index stats, Arduino CLI status, AVR assembler status, and open Proteus windows."""
    def _impl():
        home = penv.find_proteus_home()
        pds_exe = home / "BIN" / "PDS.EXE"
        idx = get_index()
        cli_exe, data_dir = penv.find_arduino_cli()
        return {
            "version": "unified-2.0",
            "proteus_home": str(home),
            "pds_exe": str(pds_exe),
            "installed": pds_exe.exists(),
            "blank_template": str(penv.BLANK_TEMPLATE),
            "library_stats": idx.stats(),
            "device_aliases": DEVICE_ALIASES,
            "arduino_cli": str(cli_exe) if cli_exe else None,
            "arduino_data_dir": str(data_dir) if data_dir else None,
            "avr_asm_builtin": True,
            "fix86_enabled": True,
            "open_windows": gui.list_proteus_windows(),
        }
    return _run_safe(_impl)


@mcp.tool()
def proteus_search_library(query: str = "", library: str = "", limit: int = 25) -> dict[str, Any]:
    """Search installed Proteus .LIB device libraries (e.g. 'ARDUINO', 'LM016L', 'POT-HG', 'BUTTON', 'RES', 'OSCILLOSCOPE').
    Leave query empty to return library stats and sample devices."""
    def _impl():
        idx = get_index()
        if not query.strip() and not library.strip():
            return {"stats": idx.stats(), "aliases": DEVICE_ALIASES}
        entries = idx.search_entries(query, library=library, limit=max(1, min(limit, 80)))
        results = []
        for e in entries:
            try:
                meta = idx.parse_metadata(e)
                results.append({
                    "device": e.name,
                    "library": e.library,
                    "pin_count": meta["pin_count"],
                    "prefix": meta["prefix"],
                    "default_value": meta["default_value"],
                    "is_active": meta["is_active"],
                    "category": meta["category"],
                    "description": meta["description"],
                })
            except Exception:
                results.append({"device": e.name, "library": e.library})
        return {
            "query": query,
            "library_filter": library,
            "count": len(results),
            "results": results,
        }
    return _run_safe(_impl)


@mcp.tool()
def proteus_device_info(device: str, library: str = "") -> dict[str, Any]:
    """Inspect a Proteus library device BEFORE placing: exact pin names, pin numbers, sides, relative grid offsets, bbox, and properties."""
    def _impl():
        idx = get_index()
        entry = idx.resolve(device, library)
        meta = idx.parse_metadata(entry)
        meta.pop("props_text", None)
        return meta
    return _run_safe(_impl)


# ---------------------------------------------------------------------------
# 2. Direct Schematic Creation, Declarative Builder, Verification & Preview
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_create_project(
    dest: str,
    overwrite: bool = False,
    rails: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a brand-new blank Proteus 8.6-verified .pdsprj project on disk (sheet grid x: -50..+50, y: -35..+35)."""
    return _run_safe(
        fix86.run_transaction,
        dest,
        lambda tmp: bld.create_project(tmp, overwrite=True, rails=rails),
        strict=False,
        overwrite=overwrite,
        copy_existing=False,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_build_schematic(
    dest: str,
    components: list[dict[str, Any]] | None = None,
    connections: list[dict[str, Any]] | None = None,
    nets: list[dict[str, Any]] | None = None,
    terminals: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    generators: list[dict[str, Any]] | None = None,
    pwl_generators: list[dict[str, Any]] | None = None,
    probes: list[dict[str, Any]] | None = None,
    rails: list[dict[str, Any]] | None = None,
    source: str = "",
    overwrite: bool = False,
    allow_terminal_fallback: bool = True,
    strict: bool = False,
) -> dict[str, Any]:
    """Build a complete, Proteus 8.6-verified .pdsprj schematic atomically in ONE call directly from installed .LIB devices.
    Automatically normalizes $MKRORIGIN, pads 8.6 hidden properties, verifies wire endpoints & DSN roundtrip,
    and extracts required .MDF VSM simulation models alongside the project."""
    def _impl():
        fix86.check_duplicate_refs(components)
        return fix86.run_transaction(
            dest,
            lambda tmp: bld.build_schematic(
                dest=tmp,
                components=components,
                connections=connections,
                nets=nets,
                terminals=terminals,
                labels=labels,
                generators=generators,
                pwl_generators=pwl_generators,
                probes=probes,
                rails=rails,
                source=source.strip() or None,
                overwrite=True,
                allow_terminal_fallback=allow_terminal_fallback,
            ),
            strict=strict,
            overwrite=overwrite,
            copy_existing=False,
            extract_vsm_models=True,
        )
    return _run_safe(_impl)


@mcp.tool()
def proteus_build_and_preview(
    dest: str,
    components: list[dict[str, Any]] | None = None,
    connections: list[dict[str, Any]] | None = None,
    nets: list[dict[str, Any]] | None = None,
    terminals: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    generators: list[dict[str, Any]] | None = None,
    pwl_generators: list[dict[str, Any]] | None = None,
    probes: list[dict[str, Any]] | None = None,
    rails: list[dict[str, Any]] | None = None,
    source: str = "",
    overwrite: bool = True,
    allow_terminal_fallback: bool = True,
    strict: bool = False,
    preview_out: str = "",
    show_grid: bool = True,
    scale: int = 18,
) -> dict[str, Any]:
    """One-shot workflow: build a Proteus 8.6-verified .pdsprj schematic AND immediately render an offline PNG preview."""
    res = proteus_build_schematic(
        dest=dest,
        components=components,
        connections=connections,
        nets=nets,
        terminals=terminals,
        labels=labels,
        generators=generators,
        pwl_generators=pwl_generators,
        probes=probes,
        rails=rails,
        source=source,
        overwrite=overwrite,
        allow_terminal_fallback=allow_terminal_fallback,
        strict=strict,
    )
    res["preview"] = _run_safe(
        preview.render_preview,
        res["project"],
        out_path=preview_out,
        show_grid=show_grid,
        scale=scale,
    )
    return res


@mcp.tool()
def proteus_inspect_project(project: str) -> dict[str, Any]:
    """Inspect an existing .pdsprj project: components, pins, grid positions, properties (incl. HEX PROGRAM), nets, and checks."""
    return _run_safe(bld.inspect_project, project)


@mcp.tool()
def proteus_verify_project(project: str, strict: bool = False) -> dict[str, Any]:
    """Verify ZIP integrity, Proteus 8.6 $MKRORIGIN symbol order, lossless DSN roundtrip, wire endpoints, and schematic checks."""
    return _run_safe(fix86.verify_pdsprj, project, strict=strict)


@mcp.tool()
def proteus_repair86(source: str, dest: str, overwrite: bool = False, strict: bool = False) -> dict[str, Any]:
    """Repair an existing .pdsprj into a Proteus 8.6-compatible copy ($MKRORIGIN order, padded properties, MDF models, verified DSN)."""
    return _run_safe(fix86.repair_pdsprj, source, dest, overwrite=overwrite, strict=strict)


@mcp.tool()
def proteus_render_preview(
    project: str,
    out_path: str = "",
    show_grid: bool = True,
    scale: int = 18,
) -> dict[str, Any]:
    """Render an instant offline PNG visual preview of a .pdsprj schematic (no open Proteus window needed)."""
    return _run_safe(preview.render_preview, project, out_path=out_path, show_grid=show_grid, scale=scale)


# ---------------------------------------------------------------------------
# 3. Surgical Schematic Editing (All Transactional + Proteus 8.6 Verified)
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_place_component(
    project: str,
    device: str,
    x: float,
    y: float,
    ref: str = "",
    value: str | None = None,
    rotation: int = 0,
    mirror: str = "none",
    properties: dict[str, str] | None = None,
    library: str = "",
    show_ref: bool | None = None,
) -> dict[str, Any]:
    """Auto-embed a device from installed .LIB files and place it atomically onto an existing .pdsprj at grid (x, y)."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: bld.place_component(
            project=tmp,
            device=device,
            x=x,
            y=y,
            ref=ref,
            value=value,
            rotation=rotation,
            mirror=mirror,
            properties=properties,
            library=library,
            show_ref=show_ref,
        ),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=True,
    )


@mcp.tool()
def proteus_move_component(project: str, ref: str, x: float, y: float) -> dict[str, Any]:
    """Move a placed component to new grid coordinates (x, y), automatically dragging/rerouting its wires."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.move_part(tmp, ref, x, y),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_delete_component(project: str, ref: str) -> dict[str, Any]:
    """Delete a component (or generator) and tidy all attached wires, terminals, and junctions."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.delete_part(tmp, ref),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_set_component(
    project: str,
    ref: str,
    value: str | None = None,
    properties: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Update a component's displayed value (e.g. '10k') and/or properties (e.g. {'PROGRAM': 'C:\\...\\fw.hex', 'BAUDRATE': '9600'})."""
    def _edit(tmp: str) -> dict[str, Any]:
        res: dict[str, Any] = {"ref": ref}
        if value is not None:
            res["value_result"] = sch.set_value(tmp, ref, value)
        if properties:
            last = None
            for k, v in properties.items():
                last = sch.set_property(tmp, ref, str(k), str(v))
            res["properties_result"] = last
        return res

    return _run_safe(
        fix86.run_transaction,
        project,
        _edit,
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=True,
    )


@mcp.tool()
def proteus_connect(
    project: str,
    a: str,
    b: str,
    via_x: float | None = None,
    via_y: float | None = None,
) -> dict[str, Any]:
    """Auto-route an orthogonal wire between two pins ('REF.PIN', e.g. 'ARD1.13' to 'R1.1')."""
    def _edit(tmp: str) -> dict[str, Any]:
        if via_y is not None:
            return bld.connect_with_row(tmp, a, b, via_y)
        return sch.connect(tmp, a, b, via_x_grid=via_x)

    return _run_safe(
        fix86.run_transaction,
        project,
        _edit,
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_tap(
    project: str,
    pin: str,
    target: str,
    at: list[float] | None = None,
) -> dict[str, Any]:
    """Tap an unconnected pin ('REF.PIN') onto an existing wired net ('WIRED_REF.PIN' or net label) with a junction dot."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.tap(tmp, pin, target, at_grid=at),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_add_terminal(project: str, pin: str, net: str, distance: int = 2) -> dict[str, Any]:
    """Attach a terminal ('GND', 'POWER', 'VCC', '+5V', or any signal net name) to an unconnected pin ('REF.PIN')."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.add_terminal(tmp, pin, net, distance_grid=distance),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_add_wire_label(
    project: str,
    target: str,
    name: str,
    at: list[float] | None = None,
) -> dict[str, Any]:
    """Put a signal name label on an existing wire (by 'REF.PIN' or net name)."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.add_wire_label(tmp, target, name, at_grid=at),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_delete_wire(project: str, pin: str = "", at: list[float] | None = None) -> dict[str, Any]:
    """Delete a wire attached to `pin` ('REF.PIN') or passing through grid coordinate `at` ([x, y])."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.delete_wire(tmp, pin=pin.strip() or None, at_grid=at),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_add_generator(
    project: str,
    pin: str,
    frequency_hz: float,
    name: str = "",
    distance: int = 3,
) -> dict[str, Any]:
    """Attach a digital clock generator ($DCLOCK0) to an unconnected horizontal pin."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: sch.add_generator(tmp, pin, frequency_hz, name=name.strip() or None, distance_grid=distance),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_add_pwl(
    project: str,
    pin: str,
    name: str,
    points: list[list[float]],
    distance: int = 3,
) -> dict[str, Any]:
    """Attach a piecewise-linear voltage generator ($PWLINGEN) with [[time_sec, volts], ...] points."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: bld.add_pwl_generator(tmp, pin, name, points, distance_grid=distance),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_add_probe(
    project: str,
    target: str,
    name: str,
    at: list[float],
    position: list[float],
) -> dict[str, Any]:
    """Add a voltage probe ($VPROBE) tapped at `at` ([x, y]) on `target` net and placed at `position` ([x2, y])."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: bld.add_voltage_probe(tmp, target, name, at, position),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_set_rails(project: str, rails: list[dict[str, Any]]) -> dict[str, Any]:
    """Configure power rail voltages (SCRIPTS/PWRRAILS.DAT), e.g. [{'name': 'VCC', 'volts': 5}]."""
    return _run_safe(
        fix86.run_transaction,
        project,
        lambda tmp: bld.set_rails(tmp, rails),
        overwrite=True,
        copy_existing=True,
        extract_vsm_models=False,
    )


@mcp.tool()
def proteus_backup(path: str) -> dict[str, Any]:
    """Create a timestamped backup copy of a .pdsprj file in a `_backup` subfolder."""
    return _run_safe(gui.backup_pdsprj, path)


# ---------------------------------------------------------------------------
# 4. Firmware Compilation: Arduino (.ino -> .hex) & Built-in AVR (.asm -> .hex)
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_compile_arduino(
    sketch_path: str = "",
    code: str = "",
    sketch_name: str = "firmware",
    out_dir: str = "",
    fqbn: str = "arduino:avr:uno",
) -> dict[str, Any]:
    """Compile an Arduino .ino file or inline C++ sketch to a Proteus-ready .hex file using local arduino-cli."""
    return _run_safe(
        ard.compile_sketch,
        sketch_path=sketch_path,
        code=code,
        sketch_name=sketch_name,
        out_dir=out_dir,
        fqbn=fqbn,
    )


@mcp.tool()
def proteus_assemble_avr(
    source_path: str = "",
    code: str = "",
    out_path: str = "",
) -> dict[str, Any]:
    """Assemble AVR .asm source (file or inline code) to an Intel .hex file with zero external dependencies."""
    return _run_safe(
        avr_asm.assemble_avr,
        source_path=source_path,
        code=code,
        out_path=out_path,
    )


# ---------------------------------------------------------------------------
# 5. Live Proteus 8.x Launch, PID-Isolated Simulation & GUI Control
# ---------------------------------------------------------------------------

@mcp.tool()
def proteus_launch(project: str = "", wait_ready: bool = True) -> dict[str, Any]:
    """Launch Proteus 8 (PDS.EXE) in the desktop session, optionally opening a .pdsprj file and tracking its PID."""
    return _run_safe(gui.launch_proteus, project_path=project, wait_ready=wait_ready)


@mcp.tool()
def proteus_close(save: bool = False, force: bool = False) -> dict[str, Any]:
    """Close only the session's Proteus 8 window cleanly (never kills other open projects unless force=True)."""
    return _run_safe(gui.close_proteus, save=save, force=force)


@mcp.tool()
def proteus_focus(maximize: bool = True, window_filter: str = "") -> dict[str, Any]:
    """Bring the Proteus window to the foreground and return its exact screen coordinates and size."""
    return _run_safe(gui.focus_proteus, maximize=maximize, window_filter=window_filter)


@mcp.tool()
def proteus_windows() -> dict[str, Any]:
    """List all visible Proteus windows including simulation popups (Digital Oscilloscope, Virtual Terminal, dialogs)."""
    return _run_safe(lambda: {"windows": gui.list_proteus_windows()})


@mcp.tool()
def proteus_sim_control(action: str) -> dict[str, Any]:
    """Control live Proteus VSM simulation: 'play' (F12), 'pause', 'step' (F10), or 'stop' (Shift+F12)."""
    return _run_safe(gui.sim_control, action)


@mcp.tool()
def proteus_screenshot(
    out_path: str = "",
    with_grid: bool = False,
    grid_step: int = 50,
    window_filter: str = "",
) -> dict[str, Any]:
    """Capture an isolated screenshot of the Proteus window (or popup like 'Virtual Terminal' / 'Oscilloscope') using PrintWindow."""
    return _run_safe(
        gui.screenshot_proteus,
        out_path=out_path,
        with_grid=with_grid,
        grid_step=grid_step,
        window_filter=window_filter,
    )


@mcp.tool()
def proteus_gui_click(
    x: int,
    y: int,
    button: str = "left",
    clicks: int = 1,
    window_filter: str = "",
) -> dict[str, Any]:
    """Click at (x, y) relative to a live Proteus window (useful for interactive BUTTONs or POT-HGs during simulation)."""
    return _run_safe(gui.gui_click, x=x, y=y, button=button, clicks=clicks, window_filter=window_filter)


@mcp.tool()
def proteus_gui_wire(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    window_filter: str = "",
) -> dict[str, Any]:
    """Draw a wire interactively in Proteus GUI from (x1, y1) to (x2, y2) relative to the window."""
    return _run_safe(gui.gui_wire, x1=x1, y1=y1, x2=x2, y2=y2, window_filter=window_filter)


@mcp.tool()
def proteus_gui_keys(keys: str, window_filter: str = "") -> dict[str, Any]:
    """Send a key or shortcut (e.g. 'f8', 'f12', 'ctrl+s', 'escape') to Proteus."""
    return _run_safe(gui.gui_keys, keys=keys, window_filter=window_filter)


@mcp.tool()
def proteus_gui_type(text: str, use_clipboard: bool = True, window_filter: str = "") -> dict[str, Any]:
    """Type or paste text into the currently focused Proteus dialog or Virtual Terminal."""
    return _run_safe(gui.gui_type, text=text, use_clipboard=use_clipboard, window_filter=window_filter)


if __name__ == "__main__":
    mcp.run()
