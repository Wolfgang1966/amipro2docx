"""Embedded pictures: turns every supported object into something Word can show.

Everything is done with the standard library.  Ami Draw drawings become WMF
vector graphics, bitmaps are passed through, and for other objects the screen
snapshot stored by Ami Pro is used when there is one.
"""

import struct
import zlib
from dataclasses import dataclass

EGA = [(0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
       (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
       (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
       (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]


@dataclass
class Picture:
    data: bytes
    extension: str
    width: float  # only the ratio of width and height matters
    height: float
    description: str = ""


def load(extension, data, snapshot):
    """Return a :class:`Picture` or None if the object cannot be shown."""
    picture = None
    try:
        if extension == ".sdw":
            picture = drawing(data)
        elif extension == ".bmp" and data[:2] == b"BM":
            width, height = struct.unpack_from("<ii", data, 18)
            picture = Picture(data, "bmp", abs(width), abs(height))
        elif extension == ".wmf" and data[:4] == b"\xd7\xcd\xc6\x9a":
            left, top, right, bottom = struct.unpack_from("<4h", data, 6)
            picture = Picture(data, "wmf", abs(right - left), abs(bottom - top))
        elif extension == ".ole":
            picture = ole_preview(data)
    except (struct.error, IndexError, ValueError, RecursionError):
        picture = None
    if picture is None and snapshot:
        try:
            picture = bitmap_snapshot(snapshot)
        except (struct.error, IndexError):
            picture = None
    return picture


# --- Windows metafiles -----------------------------------------------------

def placeable_header(box, units_per_inch):
    head = struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, *box, units_per_inch, 0)
    checksum = 0
    for word in struct.unpack("<10H", head):
        checksum ^= word
    return head + struct.pack("<H", checksum)


class Metafile:
    """A minimal WMF writer."""

    def __init__(self, left, top, right, bottom):
        self.box = (left, top, right, bottom)
        self.records = []
        self.objects = {}
        self.selected = {}
        self.record(0x0103, "H", 8)  # SetMapMode: anisotropic
        self.record(0x020B, "hh", top, left)  # SetWindowOrg
        self.record(0x020C, "hh", bottom - top, right - left)  # SetWindowExt
        self.record(0x0102, "H", 1)  # SetBkMode: transparent

    def record(self, function, fmt="", *values, tail=b""):
        data = struct.pack("<" + fmt, *values) + tail
        data += b"\0" * (len(data) % 2)
        self.records.append(struct.pack("<IH", 3 + len(data) // 2, function) + data)

    def _select(self, kind, key, function, fmt, *values, tail=b""):
        if (kind, key) not in self.objects:
            self.objects[kind, key] = len(self.objects)
            self.record(function, fmt, *values, tail=tail)
        if self.selected.get(kind) != key:
            self.selected[kind] = key
            self.record(0x012D, "H", self.objects[kind, key])

    def pen(self, width, color):
        self._select("pen", (width, color), 0x02FA, "Hhh4B", 0, width, 0, *color, 0)

    def brush(self, color):
        style, rgb = (1, (0, 0, 0)) if color is None else (0, color)
        self._select("brush", color, 0x02FC, "H4BH", style, *rgb, 0, 0)

    def points(self, function, points):
        flat = [v for p in points for v in p]
        self.record(function, "H%dh" % len(flat), len(points), *flat)

    def polyline(self, points):
        self.points(0x0325, points)

    def polygon(self, points):
        self.points(0x0324, points)

    def round_rect(self, left, top, right, bottom, radius):
        self.record(0x061C, "6h", radius, radius, bottom, right, top, left)

    def text(self, x, y, height, string):
        self._select("font", height, 0x02FB, "5h8B", height, 0, 0, 0, 400,
                     0, 0, 0, 0, 0, 0, 0, 0x22, tail=b"Arial\0")
        data = string.encode("cp1252", "replace")[:255]
        data += b"\0" * (len(data) % 2)
        self.record(0x0521, "H", len(string.encode("cp1252", "replace")[:255]),
                    tail=data + struct.pack("<hh", y, x))

    def getvalue(self):
        records = self.records + [struct.pack("<IH", 3, 0)]
        size = 9 + sum(len(r) for r in records) // 2
        largest = max(len(r) for r in records) // 2
        head = struct.pack("<HHHIHIH", 1, 9, 0x0300, size, len(self.objects), largest, 0)
        return placeable_header(self.box, 1440) + head + b"".join(records)


def ole_preview(data):
    """Extract the metafile that an OLE 1 object carries as its preview."""
    start = data.rfind(b"METAFILEPICT\0")
    if start < 0:
        return None
    width, height, size = struct.unpack_from("<iii", data, start + 13)
    width, height = abs(width), abs(height)
    meta = data[start + 33:start + 25 + size]
    if not width or not height:
        return None
    # The bounding box has to match the coordinates used in the metafile.
    origin = extent = None
    pos = 18
    while pos + 6 <= len(meta) and not (origin and extent):
        words, function = struct.unpack_from("<IH", meta, pos)
        if words < 3:
            break
        if function == 0x020B and not origin:
            origin = struct.unpack_from("<2h", meta, pos + 6)
        elif function == 0x020C and not extent:
            extent = struct.unpack_from("<2h", meta, pos + 6)
        pos += 2 * words
    if origin and extent and extent[1]:
        box = (origin[1], origin[0], origin[1] + extent[1], origin[0] + extent[0])
        inch = max(1, round(abs(extent[1]) * 2540 / width))
    else:
        box = (0, 0, min(width * 1440 // 2540, 32767), min(height * 1440 // 2540, 32767))
        inch = 1440
    return Picture(placeable_header(box, inch) + meta, "wmf", width, height)


# --- Ami Draw --------------------------------------------------------------

LINE, POLYLINE, POLYGON, RECT, SQUARE, ROUND_RECT = 2, 4, 5, 6, 7, 9
CIRCLE, ELLIPSE, ARC, TEXT, GROUP = 10, 11, 12, 13, 14


def _bezier(points, steps=12):
    out = [points[0]]
    for i in range(0, len(points) - 3, 3):
        p = points[i:i + 4]
        for k in range(1, steps + 1):
            t = k / steps
            f = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
            out.append(tuple(round(sum(a * q[n] for a, q in zip(f, p))) for n in (0, 1)))
    return out


def drawing(data):
    """Convert an Ami Draw drawing (``SM`` records) to a metafile."""
    if data[:2] != b"SM":
        return None
    left, top, right, bottom = struct.unpack_from("<4h", data, 12)
    if right <= left or bottom <= top:
        return None
    wmf = Metafile(max(left - 30, -32768), max(top - 30, -32768),
                   min(right + 30, 32767), min(bottom + 30, 32767))
    texts = []

    def points(offset, count):
        v = struct.unpack_from("<%dh" % (2 * count), data, offset)
        return list(zip(v[::2], v[1::2]))

    def pen(offset):
        wmf.pen(max(data[offset], 8), tuple(data[offset + 2:offset + 5]))

    def brush(offset):
        """Fill: foreground colour, background colour, type, pattern."""
        color = tuple(data[offset + 6:offset + 9])
        kind = struct.unpack_from("<H", data, offset + 14)[0]
        if kind == 0:
            wmf.brush(None)
        elif kind == 5:
            wmf.brush(color)
        else:  # shades 1-4; hatch patterns are approximated by a light tint
            k = kind / 6 if kind < 5 else 0.25
            wmf.brush(tuple(int(255 - (255 - c) * k) for c in color))

    def shape(kind, start, end):
        d = start + 16
        if kind == LINE:
            pen(d + 8)
            wmf.polyline(points(d, 2))
        elif kind == POLYLINE:
            pen(d)
            wmf.polyline(points(d + 9, struct.unpack_from("<H", data, d + 7)[0]))
        elif kind == POLYGON:
            count = min(struct.unpack_from("<H", data, d + 24)[0], (end - d - 26) // 4)
            pen(d)
            brush(d)
            wmf.polygon(points(d + 26, count))
        elif kind in (RECT, SQUARE):
            pen(d + 8)
            brush(d + 8)
            wmf.polygon(points(end - 16, 4))
        elif kind in (CIRCLE, ELLIPSE):
            pen(d + 8)
            brush(d + 8)
            wmf.polygon(_bezier(points(end - 52, 13)))
        elif kind == ROUND_RECT:
            (x1, y1), (x2, y2) = points(d, 2)
            pen(d + 8)
            brush(d + 8)
            wmf.round_rect(x1, y1, x2, y2, min(abs(x2 - x1), abs(y2 - y1)) * 2 // 5)
        elif kind == ARC:
            pen(end - 23)
            wmf.polyline(_bezier(points(end - 16, 4)))
        elif kind == TEXT:
            x, y, _, height = struct.unpack_from("<4h", data, d)
            string = data[start + 71:end].split(b"\0")[0].decode("cp1252", "replace")
            texts.append(string)
            wmf.text(x, y, max(height, 1), string)

    def group(pos):
        if data[pos:pos + 2] != b"SM":
            raise ValueError("drawing is damaged")
        count = struct.unpack_from("<H", data, pos + 8)[0]
        pos += 22
        for _ in range(count):
            kind, length = struct.unpack_from("<HH", data, pos)
            if length < 4:
                raise ValueError("drawing is damaged")
            end = pos + length
            if kind == GROUP:
                end = group(end)
            else:
                shape(kind, pos, end)
            pos = end
        return pos

    group(0)
    description = "Drawing: " + " | ".join(texts) if texts else "Drawing"
    return Picture(wmf.getvalue(), "wmf", right - left, bottom - top, description)


# --- Snapshots -------------------------------------------------------------

def png(width, height, rows):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(b"".join(b"\0" + r for r in rows))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def bitmap_snapshot(data):
    """16-colour screen snapshot (``SS``): four bit planes, line by line."""
    if data[:2] != b"SS":
        return None
    width, height, stride = struct.unpack_from("<HHH", data, 2)
    bits = data[18:]
    if (data[8], data[9]) != (1, 4) or not width or not height:
        return None
    if stride * 8 < width or len(bits) < stride * 4 * height:
        return None
    rows = []
    for y in range(height):
        planes = [bits[(y * 4 + k) * stride:][:stride] for k in range(4)]
        row = bytearray()
        for x in range(width):
            shift = 7 - (x & 7)
            index = sum(((planes[k][x >> 3] >> shift) & 1) << k for k in range(4))
            row += bytes(EGA[index])
        rows.append(bytes(row))
    return Picture(png(width, height, rows), "png", width, height)
