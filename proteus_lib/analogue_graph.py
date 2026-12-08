"""Build an unrun analogue time graph using the installed 8.6 tutorial format."""

import struct

from . import dsn, pdsprj, schematic

MARKER = b"\x28\x11ANALOGUE ANALYSIS"


def graph_style(template):
    data = pdsprj.entries(template)["ROOT.DSN"]
    start = data.find(MARKER)
    if start < 0:
        raise dsn.DsnError("The graph template has no supported analogue time graph.")
    r = dsn.Reader(data, start + len(MARKER))
    options = r.read(r.u32() - 4)
    if r.pstr() != "TIME":
        raise dsn.DsnError("The graph template uses a different time scale.")
    r.read(80)
    left, right = r.text(), r.text()
    flags, count, pad = r.read(4), r.u16(), r.u8()
    if not 0 < count <= 16 or pad:
        raise dsn.DsnError("The graph template needs at least one analogue trace.")
    labels = []
    for index in range(count):
        labels.append(r.text())
        if r.pstr() != "P1":
            raise dsn.DsnError("The graph template uses a compound trace.")
        r.pstr()
        r.pstr()
        r.read(10)
        for _ in range(r.u32()):
            r.read(r.u32() * 16)
        if index + 1 < count and r.u8() != 0:
            raise dsn.DsnError("Unsupported template trace separator.")
    return options, left, right, flags, labels


def add_graph(project, template, signals, bounds, seconds):
    sheet = schematic.load(project)
    instruments = {o["labels"][0]["text"]: o for o in sheet.objects if o["type"] == "instrument"}
    options, left, right, flags, label_styles = graph_style(template)
    chart = [
        MARKER, struct.pack("<I", len(options) + 4), options,
        dsn._pstr("TIME"),
        struct.pack("<4i", *(round(coordinate * dsn.GRID) for coordinate in bounds)),
        struct.pack("<8d", 0, seconds, 0, seconds, 0, float("inf"), 5.5, float("-inf")),
        dsn.pack_text(left), dsn.pack_text(right), flags, struct.pack("<HB", len(signals), 0),
    ]
    removed_data = struct.pack("<8xHI", 16, 0)
    for index, name in enumerate(signals):
        inst = instruments[name]
        label = {**label_styles[min(index, len(label_styles) - 1)], "text": name}
        chart.extend([dsn.pack_text(label), dsn._pstr("P1"), dsn._pstr(inst["id"]), dsn._pstr(name), removed_data])
        if index + 1 < len(signals):
            chart.append(bytes([0]))
    chart.append(bytes([1, 0, 1]))
    record = b"".join(chart)
    reader = dsn.Reader(record)
    chart_object = dsn.read_analogue_graph(reader)
    if reader.offset != len(record):
        raise dsn.DsnError("Analogue graph did not round-trip.")
    sheet.objects.append(chart_object)
    schematic.save(project, sheet)
