"""Live Proteus 8.x desktop window control, PID-isolated simulation control, and clean screenshot capture."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any

import mss
from PIL import Image, ImageDraw, ImageFont
import pyautogui
import pygetwindow as gw
import pyperclip
import win32con
import win32gui
import win32process
import win32ui

from env import PACKAGE_ROOT, find_proteus_home

# Safety: moving mouse to top-left corner aborts PyAutoGUI actions.
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DEFAULT_SCREENSHOT = PACKAGE_ROOT / "screen.png"

# Tracks the PID of the Proteus instance launched by this MCP session so commands
# target the right window without interfering with other open projects or apps.
_SESSION_PID: int | None = None


def _get_process_info(hwnd: int) -> tuple[int, str]:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return 0, ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return int(pid.value), ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return int(pid.value), os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)
    return int(pid.value), ""


def list_proteus_windows(only_session: bool = False) -> list[dict[str, Any]]:
    """List visible top-level windows belonging to Proteus (main window, Oscilloscope, Virtual Terminal, dialogs)."""
    out: list[dict[str, Any]] = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        pid, proc = _get_process_info(hwnd)
        if proc not in {"pds.exe", "isis.exe"}:
            return
        if only_session and _SESSION_PID and pid != _SESSION_PID:
            return
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return
        cls = win32gui.GetClassName(hwnd)
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        if r - l <= 0 or b - t <= 0:
            return
        out.append({
            "hwnd": hwnd,
            "pid": pid,
            "title": title,
            "class": cls,
            "left": l,
            "top": t,
            "width": r - l,
            "height": b - t,
        })

    win32gui.EnumWindows(cb, None)
    out.sort(key=lambda w: w["width"] * w["height"], reverse=True)
    return out


def _select_window_info(window_filter: str = "", prefer_schematic: bool = False) -> dict[str, Any]:
    """Select the best matching Proteus window, preferring the current session PID if active."""
    wins = list_proteus_windows(only_session=False)
    if not wins:
        raise RuntimeError("No running Proteus 8 window found. Launch Proteus first with proteus_launch.")

    session_wins = [w for w in wins if _SESSION_PID and w["pid"] == _SESSION_PID]
    pool = session_wins if session_wins else wins

    wf = window_filter.strip().casefold()
    if wf:
        matched = [w for w in pool if wf in w["title"].casefold()]
        if not matched and pool is session_wins:
            matched = [w for w in wins if wf in w["title"].casefold()]
        if not matched:
            raise RuntimeError(f"No Proteus window matching filter {window_filter!r}. Open: {[w['title'] for w in wins]}")
        return matched[0]

    if prefer_schematic:
        sch_wins = [w for w in pool if " - schematic capture" in w["title"].casefold()]
        if sch_wins:
            return sch_wins[0]
    return pool[0]


def _bring_hwnd_to_front(hwnd: int, maximize: bool = False) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.15)
    if maximize and not user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        time.sleep(0.18)

    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd == hwnd:
        return

    target_hwnd = user32.GetLastActivePopup(hwnd) or hwnd
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    if fg_tid and fg_tid != cur_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, True)
        user32.SetForegroundWindow(target_hwnd)
        user32.AttachThreadInput(cur_tid, fg_tid, False)
    else:
        user32.SetForegroundWindow(target_hwnd)
    time.sleep(0.12)


def launch_proteus(project_path: str = "", wait_ready: bool = True, timeout_sec: float = 15.0) -> dict[str, Any]:
    """Launch Proteus 8 (PDS.EXE) in the desktop session, tracking its PID for isolated session control."""
    global _SESSION_PID
    home = find_proteus_home()
    pds_exe = home / "BIN" / "PDS.EXE"
    if not pds_exe.exists():
        raise FileNotFoundError(f"PDS.EXE not found at {pds_exe}")

    args = [str(pds_exe)]
    expected_stem = ""
    if project_path.strip():
        proj = Path(project_path.strip()).resolve()
        if not proj.exists():
            raise FileNotFoundError(f"Project file not found: {proj}")
        args.append(str(proj))
        expected_stem = proj.stem.lower()

    proc = subprocess.Popen(
        args,
        cwd=str(pds_exe.parent),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    _SESSION_PID = proc.pid

    ready = False
    windows: list[dict[str, Any]] = []
    if wait_ready:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            time.sleep(0.4)
            windows = list_proteus_windows(only_session=True) or list_proteus_windows(only_session=False)
            if expected_stem:
                if any(expected_stem in w["title"].lower() and "schematic capture" in w["title"].lower() for w in windows):
                    ready = True
                    time.sleep(0.8)
                    break
            elif any("proteus 8" in w["title"].lower() for w in windows):
                ready = True
                time.sleep(0.8)
                break
        windows = list_proteus_windows(only_session=True) or list_proteus_windows(only_session=False)

    dialogs = [w for w in windows if w["class"] == "#32770"]
    return {
        "pid": proc.pid,
        "args": args,
        "ready": ready,
        "windows": windows,
        "dialogs": dialogs,
    }


def close_proteus(save: bool = False, force: bool = False) -> dict[str, Any]:
    """Close only the session's Proteus window cleanly (never kills unrelated Proteus instances unless force=True)."""
    global _SESSION_PID
    wins = list_proteus_windows(only_session=bool(_SESSION_PID))
    if not wins:
        wins = list_proteus_windows(only_session=False)
    if not wins:
        return {"closed": False, "reason": "No running Proteus windows found."}

    target = wins[0]
    if save:
        _bring_hwnd_to_front(target["hwnd"])
        pyautogui.hotkey("ctrl", "s")
        time.sleep(0.8)

    win32gui.PostMessage(target["hwnd"], win32con.WM_CLOSE, 0, 0)
    time.sleep(0.8)

    still_open = any(w["hwnd"] == target["hwnd"] for w in list_proteus_windows())
    forced = False
    if still_open and force:
        subprocess.run(["taskkill", "/F", "/PID", str(target["pid"])], capture_output=True)
        forced = True
        still_open = False

    if not still_open and target["pid"] == _SESSION_PID:
        _SESSION_PID = None

    return {
        "closed": not still_open,
        "pid": target["pid"],
        "title": target["title"],
        "saved": save,
        "forced": forced,
    }


def focus_proteus(maximize: bool = True, window_filter: str = "") -> dict[str, Any]:
    """Bring the target Proteus window to the foreground and return its geometry."""
    info = _select_window_info(window_filter)
    _bring_hwnd_to_front(info["hwnd"], maximize=maximize)
    l, t, r, b = win32gui.GetWindowRect(info["hwnd"])
    return {
        "hwnd": info["hwnd"],
        "pid": info["pid"],
        "title": info["title"],
        "left": l,
        "top": t,
        "width": r - l,
        "height": b - t,
    }


def _capture_printwindow(hwnd: int, width: int, height: int) -> Image.Image:
    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    save_bmp = win32ui.CreateBitmap()
    save_bmp.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(save_bmp)
    try:
        res = user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
        if not res:
            res = user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 0)
        if not res:
            raise RuntimeError("PrintWindow returned 0")
        bmpinfo = save_bmp.GetInfo()
        bmpstr = save_bmp.GetBitmapBits(True)
        img = Image.frombuffer(
            "RGB",
            (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
            bmpstr,
            "raw",
            "BGRX",
            0,
            1,
        )
        return img.convert("RGBA")
    finally:
        win32gui.DeleteObject(save_bmp.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)


def _capture_mss(left: int, top: int, width: int, height: int) -> Image.Image:
    with mss.mss() as sct:
        vmon = sct.monitors[0]
        v_left, v_top = int(vmon["left"]), int(vmon["top"])
        v_right = v_left + int(vmon["width"])
        v_bottom = v_top + int(vmon["height"])

        g_left = max(left, v_left)
        g_top = max(top, v_top)
        g_right = min(left + width, v_right)
        g_bottom = min(top + height, v_bottom)
        g_width = max(1, g_right - g_left)
        g_height = max(1, g_bottom - g_top)

        raw = sct.grab({"left": g_left, "top": g_top, "width": g_width, "height": g_height})
        captured = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    canvas.paste(captured.convert("RGBA"), (g_left - left, g_top - top))
    return canvas


def _apply_grid(canvas: Image.Image, grid_step: int) -> Image.Image:
    width, height = canvas.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.load_default()
    for x in range(0, width, grid_step):
        draw.line([(x, 0), (x, height)], fill=(255, 0, 128, 85), width=1)
        label = str(x)
        draw.rectangle([x + 2, 2, x + 2 + len(label) * 6 + 4, 14], fill=(0, 0, 0, 165))
        draw.text((x + 4, 3), label, fill=(255, 255, 0, 235), font=font)
    for y in range(0, height, grid_step):
        draw.line([(0, y), (width, y)], fill=(255, 0, 128, 85), width=1)
        if y > 0:
            label = str(y)
            draw.rectangle([2, y + 2, 2 + len(label) * 6 + 4, y + 14], fill=(0, 0, 0, 165))
            draw.text((4, y + 3), label, fill=(255, 255, 0, 235), font=font)
    return Image.alpha_composite(canvas, overlay)


def screenshot_proteus(
    out_path: str = "",
    with_grid: bool = False,
    grid_step: int = 50,
    window_filter: str = "",
) -> dict[str, Any]:
    """Capture an isolated screenshot of the Proteus window (or simulation popup) using PrintWindow,
    with optional coordinate grid overlay and mss fallback."""
    info = _select_window_info(window_filter)
    hwnd = info["hwnd"]
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    width, height = r - l, b - t
    if width <= 0 or height <= 0:
        raise RuntimeError(f"Invalid window size: {width}x{height}")

    method = "PrintWindow"
    try:
        canvas = _capture_printwindow(hwnd, width, height)
    except Exception:
        method = "mss"
        _bring_hwnd_to_front(hwnd, maximize=(not window_filter.strip()))
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        width, height = r - l, b - t
        canvas = _capture_mss(l, t, width, height)

    if with_grid and grid_step >= 10:
        canvas = _apply_grid(canvas, grid_step)

    dst = Path(out_path).resolve() if out_path.strip() else DEFAULT_SCREENSHOT
    dst.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(dst, format="PNG")
    return {
        "path": str(dst),
        "method": method,
        "title": info["title"],
        "pid": info["pid"],
        "width": width,
        "height": height,
        "with_grid": with_grid,
    }


def sim_control(action: str) -> dict[str, Any]:
    """Control Proteus VSM simulation cleanly without interfering with other apps:
    'play' (F12), 'pause' (Pause), 'step' (F10), or 'stop' (Shift+F12)."""
    act = action.strip().lower()
    info = _select_window_info(prefer_schematic=True)
    hwnd = info["hwnd"]

    direct_vk = {
        "play": win32con.VK_F12,
        "start": win32con.VK_F12,
        "run": win32con.VK_F12,
        "pause": win32con.VK_PAUSE,
        "step": win32con.VK_F10,
    }
    if act in direct_vk:
        vk = direct_vk[act]
        win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, 1)
        win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, 0xC0000001)
        time.sleep(0.65)
        return {
            "action": act,
            "pid": info["pid"],
            "title": info["title"],
            "method": "PostMessage",
            "windows": list_proteus_windows(only_session=bool(_SESSION_PID)),
        }

    if act == "stop":
        _bring_hwnd_to_front(hwnd)
        KEYEVENTF_KEYUP = 0x0002
        user32.keybd_event(win32con.VK_SHIFT, 0, 0, 0)
        time.sleep(0.03)
        user32.keybd_event(win32con.VK_F12, 0, 0, 0)
        time.sleep(0.04)
        user32.keybd_event(win32con.VK_F12, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.03)
        user32.keybd_event(win32con.VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.65)
        return {
            "action": act,
            "pid": info["pid"],
            "title": info["title"],
            "method": "FocusedShiftF12",
            "windows": list_proteus_windows(only_session=bool(_SESSION_PID)),
        }

    raise ValueError(f"Unknown action {action!r}. Choose one of: play, pause, stop, step.")


def gui_click(x: int, y: int, button: str = "left", clicks: int = 1, window_filter: str = "") -> dict[str, Any]:
    btn = button.lower().strip()
    if btn not in {"left", "right", "middle"}:
        raise ValueError("button must be 'left', 'right', or 'middle'")
    info = _select_window_info(window_filter)
    _bring_hwnd_to_front(info["hwnd"])
    l, t, r, b = win32gui.GetWindowRect(info["hwnd"])
    width, height = r - l, b - t
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"Coordinates ({x}, {y}) outside window ({width}x{height}).")
    sx, sy = l + x, t + y
    pyautogui.moveTo(sx, sy, duration=0.06)
    pyautogui.click(x=sx, y=sy, clicks=clicks, interval=0.08, button=btn)
    return {"clicked_relative": [x, y], "clicked_screen": [sx, sy], "button": btn, "window": info["title"]}


def gui_wire(x1: int, y1: int, x2: int, y2: int, window_filter: str = "") -> dict[str, Any]:
    """Draw a wire interactively in Proteus GUI by clicking (x1, y1), moving to (x2, y2), and clicking."""
    info = _select_window_info(window_filter)
    _bring_hwnd_to_front(info["hwnd"])
    l, t, r, b = win32gui.GetWindowRect(info["hwnd"])
    width, height = r - l, b - t
    for px, py in ((x1, y1), (x2, y2)):
        if not (0 <= px < width and 0 <= py < height):
            raise ValueError(f"Coordinates ({px}, {py}) outside window ({width}x{height}).")
    sx1, sy1 = l + x1, t + y1
    sx2, sy2 = l + x2, t + y2
    pyautogui.moveTo(sx1, sy1, duration=0.08)
    pyautogui.click(x=sx1, y=sy1, button="left")
    time.sleep(0.08)
    pyautogui.moveTo(sx2, sy2, duration=0.15)
    pyautogui.click(x=sx2, y=sy2, button="left")
    return {
        "from_relative": [x1, y1],
        "to_relative": [x2, y2],
        "window": info["title"],
    }


def gui_keys(keys: str, window_filter: str = "") -> dict[str, Any]:
    info = _select_window_info(window_filter)
    _bring_hwnd_to_front(info["hwnd"])
    aliases = {"esc": "escape", "del": "delete", "ret": "enter", "return": "enter", "control": "ctrl"}
    parts = [aliases.get(p.strip().lower(), p.strip().lower()) for p in keys.split("+") if p.strip()]
    if not parts:
        raise ValueError("keys must not be empty")
    if len(parts) == 1:
        pyautogui.press(parts[0])
    else:
        pyautogui.hotkey(*parts)
    return {"keys": parts, "window": info["title"]}


def gui_type(text: str, use_clipboard: bool = True, window_filter: str = "") -> dict[str, Any]:
    info = _select_window_info(window_filter)
    _bring_hwnd_to_front(info["hwnd"])
    if use_clipboard:
        pyperclip.copy(text)
        time.sleep(0.05)
        pyautogui.hotkey("ctrl", "v")
    else:
        pyautogui.write(text, interval=0.02)
    return {"length": len(text), "window": info["title"]}


def backup_pdsprj(path: str) -> dict[str, Any]:
    src = Path(path).resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Project file not found: {src}")
    backup_dir = src.parent / "_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = backup_dir / f"{src.stem}_{stamp}{src.suffix}"
    shutil.copy2(src, dst)
    return {"source": str(src), "backup": str(dst), "size_bytes": dst.stat().st_size}
