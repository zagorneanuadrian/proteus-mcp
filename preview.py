"""Fast offline PNG renderer for Proteus 8.x .pdsprj schematics (for instant layout verification)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from proteus_lib import devices, dsn, schematic as sch

GRID = dsn.GRID


def _load_font(size: int) -> ImageFont.ImageFont:
    for name in ("consola.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_preview(
    project: str | Path,
    out_path: str | Path = "",
    show_grid: bool = True,
    scale: int = 18,
    margin_grid: int = 4,
) -> dict[str, Any]:
    """Render a crisp PNG preview of the schematic directly from ROOT.DSN without launching Proteus."""
    proj = Path(project).resolve()
    sheet = sch.load(proj)
    w_raw, h_raw = sheet.size()
    half_w = w_raw / 2 / GRID
    half_h = h_raw / 2 / GRID

    min_x, max_x = -half_w - margin_grid, half_w + margin_grid
    min_y, max_y = -half_h - margin_grid, half_h + margin_grid

    px_w = int(round((max_x - min_x) * scale))
    px_h = int(round((max_y - min_y) * scale))

    def to_px(gx: float, gy: float) -> tuple[int, int]:
        return int(round((gx - min_x) * scale)), int(round((max_y - gy) * scale))

    def raw_px(pt: list[int]) -> tuple[int, int]:
        return to_px(pt[0] / GRID, pt[1] / GRID)

    img = Image.new("RGB", (px_w, px_h), (247, 245, 236))
    draw = ImageDraw.Draw(img)
    font_sm = _load_font(max(9, int(scale * 0.55)))
    font_md = _load_font(max(11, int(scale * 0.72)))
    font_lg = _load_font(max(13, int(scale * 0.90)))

    # Grid lines & major coordinates
    if show_grid:
        for gx in range(int(min_x), int(max_x) + 1):
            x, _ = to_px(gx, 0)
            if gx % 10 == 0:
                col = (205, 200, 185)
            elif gx % 5 == 0:
                col = (224, 220, 206)
            else:
                col = (237, 234, 222)
            draw.line([(x, 0), (x, px_h)], fill=col, width=1)
            if gx % 10 == 0:
                draw.text((x + 2, 4), str(gx), fill=(110, 105, 90), font=font_sm)
                draw.text((x + 2, px_h - 16), str(gx), fill=(110, 105, 90), font=font_sm)

        for gy in range(int(min_y), int(max_y) + 1):
            _, y = to_px(0, gy)
            if gy % 10 == 0:
                col = (205, 200, 185)
            elif gy % 5 == 0:
                col = (224, 220, 206)
            else:
                col = (237, 234, 222)
            draw.line([(0, y), (px_w, y)], fill=col, width=1)
            if gy % 10 == 0:
                draw.text((4, y + 2), str(gy), fill=(110, 105, 90), font=font_sm)
                draw.text((px_w - 30, y + 2), str(gy), fill=(110, 105, 90), font=font_sm)

    # Sheet border (classic Proteus blue frame)
    bx0, by0 = to_px(-half_w, half_h)
    bx1, by1 = to_px(half_w, -half_h)
    draw.rectangle([bx0, by0, bx1, by1], outline=(25, 45, 165), width=2)

    # Draw components
    for comp in sheet.components():
        dev_name = comp["device"]
        ref_txt = comp["labels"][0]["text"] or sheet.name_of(comp)
        val_txt = comp["labels"][1]["text"]
        try:
            ps = [p for p in devices.pins(sheet, comp) if not p["hidden"]]
        except dsn.DsnError:
            ps = []

        if ps:
            anchors = []
            for p in ps:
                L = devices.GLYPH_LENGTH.get(p["glyph"], 2 * GRID)
                a = [p["xy"][0] - p["out"][0] * L, p["xy"][1] - p["out"][1] * L]
                anchors.append(a)
            xs = [a[0] / GRID for a in anchors]
            ys = [a[1] / GRID for a in anchors]
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
            if x1 - x0 < 1.2:
                x0 -= 0.7
                x1 += 0.7
            if y1 - y0 < 1.2:
                y0 -= 0.7
                y1 += 0.7
            # Account for single-edge visual bodies & Arduino headroom (matches route.py)
            up_dev = dev_name.upper()
            outs = {tuple(p["out"]) for p in ps}
            if len(outs) == 1 and len(ps) >= 2:
                ox, oy = next(iter(outs))
                if "LM016" in up_dev or "LM044" in up_dev or "LCD" in up_dev:
                    depth, side_pad = 9.0, 2.5
                elif up_dev == "$IVIRTUAL TERMINAL":
                    depth, side_pad = 14.0, 1.5
                elif up_dev.startswith("$I"):
                    depth, side_pad = 11.0, 1.5
                else:
                    depth, side_pad = 3.0, 0.5
                if ox != 0:
                    x0, x1 = min(x0, x0 - depth * ox), max(x1, x1 - depth * ox)
                    y0, y1 = y0 - side_pad, y1 + side_pad
                elif oy != 0:
                    y0, y1 = min(y0, y0 - depth * oy), max(y1, y1 - depth * oy)
                    x0, x1 = x0 - side_pad, x1 + side_pad
            elif "ARDUINO" in up_dev:
                y1 = max(y1, comp["origin"][1] / GRID + 13.0)
                y0 = min(y0, comp["origin"][1] / GRID - 10.5)
            elif len(ps) >= 4:
                x0 -= 0.5
                x1 += 0.5
                y0 -= 0.5
                y1 += 0.5
            # Special nice fill tints by component category
            if "ARDUINO" in up_dev:
                fill = (20, 130, 150)
                outline = (10, 70, 90)
                txt_col = (255, 255, 255)
            elif "LM016" in up_dev or "LCD" in up_dev:
                fill = (115, 130, 55)
                outline = (55, 65, 25)
                txt_col = (255, 255, 230)
            elif dev_name.startswith("$I"):
                fill = (232, 224, 196)
                outline = (110, 45, 25)
                txt_col = (90, 25, 15)
            else:
                fill = (242, 238, 195)
                outline = (145, 30, 30)
                txt_col = (120, 20, 20)

            p0 = to_px(x0, y1)
            p1 = to_px(x1, y0)
            draw.rectangle([p0[0], p0[1], p1[0], p1[1]], fill=fill, outline=outline, width=2)
            # Draw device name inside larger parts
            if (p1[0] - p0[0]) > 70 and (p1[1] - p0[1]) > 40:
                cx, cy = (p0[0] + p1[0]) // 2, (p0[1] + p1[1]) // 2
                draw.text((p0[0] + 6, cy - 8), dev_name[:22], fill=txt_col, font=font_md)

            # Draw pins
            for p, a in zip(ps, anchors):
                pa = raw_px(a)
                pe = raw_px(p["xy"])
                draw.line([pa, pe], fill=(155, 25, 25), width=2)
                if not p["connected"]:
                    draw.rectangle([pe[0] - 2, pe[1] - 2, pe[0] + 2, pe[1] + 2], outline=(180, 30, 30))
                # Pin label near anchor
                lbl = p["number"] or p["name"]
                if len(ps) > 4 and len(lbl) > 6:
                    lbl = p["number"] or p["name"][:5]
                dx, dy = p["out"]
                tx = pa[0] - dx * 16 - (8 if dx > 0 else 0)
                ty = pa[1] + dy * 10 - 5
                draw.text((tx, ty), lbl, fill=(35, 35, 35) if fill != (20, 130, 150) else (245, 250, 255), font=font_sm)

            # Component reference & value above/below box
            draw.text((p0[0], p0[1] - int(scale * 1.1)), ref_txt, fill=(10, 35, 160), font=font_lg)
            if val_txt:
                draw.text((p0[0], p1[1] + 3), val_txt, fill=(30, 80, 30), font=font_md)
        else:
            cx, cy = raw_px(comp["origin"])
            draw.rectangle([cx - 20, cy - 12, cx + 20, cy + 12], fill=(242, 238, 195), outline=(145, 30, 30), width=2)
            draw.text((cx - 18, cy - 26), ref_txt, fill=(10, 35, 160), font=font_md)

    # Draw wires
    for w in sheet.wires():
        pts = [raw_px(p) for p in w["points"]]
        col = (0, 60, 180) if w["flags"] == 1 else (0, 125, 20)
        width = 4 if w["flags"] == 1 else 2
        if len(pts) >= 2:
            draw.line(pts, fill=col, width=width)
        for lab in w["labels"]:
            lx, ly = raw_px(lab["xy"])
            draw.text((lx + 2, ly - 12), lab["text"], fill=(0, 95, 25), font=font_md)

    # Draw junctions
    for o in sheet.objects:
        if o["type"] == "junction":
            jx, jy = raw_px(o["origin"])
            r = max(3, scale // 5)
            draw.ellipse([jx - r, jy - r, jx + r, jy + r], fill=(0, 125, 20), outline=(0, 75, 10))

    # Draw terminals
    for o in sheet.objects:
        if o["type"] == "terminal":
            tx, ty = raw_px(o["origin"])
            dev = o["device"]
            txt = o["label"]["text"]
            if dev == "$TERGROUND":
                draw.line([(tx - 10, ty), (tx + 10, ty)], fill=(0, 110, 20), width=2)
                draw.line([(tx - 6, ty + 4), (tx + 6, ty + 4)], fill=(0, 110, 20), width=2)
                draw.line([(tx - 2, ty + 8), (tx + 2, ty + 8)], fill=(0, 110, 20), width=2)
                if txt:
                    draw.text((tx + 8, ty - 6), txt, fill=(0, 90, 20), font=font_sm)
            elif dev == "$TERPOWER":
                draw.line([(tx, ty + 8), (tx, ty - 8)], fill=(190, 20, 20), width=2)
                draw.polygon([(tx, ty - 12), (tx - 6, ty - 4), (tx + 6, ty - 4)], outline=(190, 20, 20))
                draw.text((tx + 8, ty - 12), txt or "+5V", fill=(180, 20, 20), font=font_sm)
            else:
                draw.ellipse([tx - 4, ty - 4, tx + 4, ty + 4], outline=(0, 90, 170), width=2)
                lx, ly = raw_px(o["label"]["xy"])
                draw.text((min(tx, lx) - 10, ly - 8), txt, fill=(0, 60, 150), font=font_md)

    # Draw instruments (generators & probes)
    for o in sheet.objects:
        if o["type"] == "instrument":
            ix, iy = raw_px(o["origin"])
            name = o["labels"][0]["text"] or o["device"]
            is_probe = o["device"] == "$VPROBE"
            col = (200, 100, 0) if is_probe else (140, 0, 160)
            draw.ellipse([ix - 8, iy - 8, ix + 8, iy + 8], fill=(255, 250, 220), outline=col, width=2)
            draw.text((ix + 10, iy - 10), name, fill=col, font=font_md)

    out = Path(out_path).resolve() if str(out_path).strip() else proj.with_suffix(".preview.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, format="PNG")
    return {
        "preview_path": str(out),
        "project": str(proj),
        "width_px": px_w,
        "height_px": px_h,
        "sheet_grid_bounds": {"x": [-half_w, half_w], "y": [-half_h, half_h]},
    }
