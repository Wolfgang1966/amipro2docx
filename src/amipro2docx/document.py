"""Reads the sections of an Ami Pro file into a :class:`Document`."""

import datetime
import re
from dataclasses import dataclass, field

from .markup import plain_text, read_stream

ENGLISH, GERMAN = 1, 7  # values of [lang]
ANCHORED = 0x180000  # frame flags: frame is positioned by an <:A> / <:t> code
IN_CELL = 0x20  # frame flag: picture belongs to a table cell
MAX_ROWS, MAX_COLUMNS = 20000, 250


class AmiProError(ValueError):
    """The file is not an Ami Pro document, or is damaged."""


def to_int(s, default=0):
    m = re.match(r"\s*(-?\d+)", s or "")
    return int(m[1]) if m else default


def ints(s):
    return [to_int(x) for x in s.split()]


def font_name(name):
    name = name.strip()
    key = name.lower().replace(" ", "")
    if key.startswith("timesnewroman") or key in ("tmsrmn", "times"):
        return "Times New Roman"
    if key.startswith("helvetica") or key in ("arialmt", "helv"):
        return "Arial"
    return name


@dataclass
class Style:
    font: str
    size: int  # twips
    color: int
    flags: int
    align: int
    indent: list  # all lines, first line, remaining lines
    before: int
    after: int
    bullet: str
    level: int


@dataclass(eq=False)
class Frame:
    page: int
    flags: int
    box: list  # left, top, right, bottom in twips
    kind: str = None  # "txt", "tbl" or "isd" (imported picture)
    text: str = ""
    ref: tuple = ("", "")  # object number and extension


@dataclass
class Cell:
    fields: list
    text: str = ""

    @property
    def is_merged_head(self):
        return bool(self.fields[2] & 0x100)

    @property
    def span(self):
        return max(1, self.fields[3]), max(1, self.fields[4])

    @property
    def borders(self):
        return self.fields[6]

    @property
    def frame_index(self):
        f = self.fields
        return f[11] if len(f) > 11 and f[10] == 1 else None


@dataclass
class Table:
    rows: int
    widths: list
    cells: dict = field(default_factory=dict)
    formulas: int = 0


class Document:
    def __init__(self, data, fallback_date=None, language=None):
        self.data = data
        self.warnings = []
        text = re.sub(r"\r+\n", "\n", data.decode("latin-1"))
        split = text.find("\n[edoc]\n")
        if not text.lstrip().startswith("[ver]") or split < 0:
            raise AmiProError("not an Ami Pro document")
        self._head = text[:split + 1]
        self.body, _ = read_stream(text, split + 8)
        version = self._section("ver")
        if version and to_int(version[0]) != 4:
            self.warnings.append("untested format version %s" % version[0].strip())
        # The stored language is that of the spelling checker and often wrong.
        self.language = language or to_int((self._section("lang") or ["0"])[0])
        self._read_description(fallback_date)
        self._read_styles()
        self._read_frames()
        self._read_layout()
        self._read_objects()

    def _section(self, name):
        m = re.search(r"(?:^|\n)\[%s\]\n(.*?)(?=\n\[\w|\Z)" % name, self._head, re.S)
        return m[1].split("\n") if m else []

    def _sections(self, name):
        pattern = r"(?:^|\n)\[%s\]\n(.*?)(?=\n\[\w|\Z)" % name
        return [m[1] for m in re.finditer(pattern, self._head, re.S)]

    def _read_description(self, fallback_date):
        lines = self._section("desc")
        stamps = [to_int(x) for x in lines if re.fullmatch(r"\t\d{9}", x)]
        utc = datetime.timezone.utc
        if stamps:
            self.date = datetime.datetime.fromtimestamp(stamps[0], utc)
        else:
            self.date = fallback_date or datetime.datetime.now(utc)
        self.description = " ".join(
            plain_text(x.strip()) for x in lines
            if x.strip() and not re.fullmatch(r"[\d\s]+", x))

    def _read_styles(self):
        self.styles = {}
        for section in self._sections("tag"):
            lines = section.split("\n")
            sub, current = {}, None
            for line in lines[2:]:
                m = re.match(r"\t\[(\w+)\]$", line)
                if m:
                    current = sub.setdefault(m[1], [])
                elif current is not None:
                    current.append(line.strip("\t"))
            font = sub.get("fnt", []) + [""] * 4
            align = [to_int(x) for x in sub.get("algn", [])] + [0] * 5
            space = [to_int(x) for x in sub.get("spc", [])] + [0] * 6
            special = sub.get("spec", []) + [""] * 4
            self.styles[plain_text(lines[0].strip())] = Style(
                font=font_name(font[0]), size=to_int(font[1], 240),
                color=to_int(font[2]), flags=to_int(font[3]),
                align=align[0] & 15, indent=align[2:5],
                before=space[3], after=space[4],
                bullet=special[2].strip(), level=to_int(special[1]))

    def _read_frames(self):
        self.frames = []
        for section in self._sections("frm"):
            v = [to_int(x) for x in section.split("\n")[:6]]
            v += [0] * (6 - len(v))
            frame = Frame(page=v[0], flags=v[1], box=v[2:6])
            m = re.search(r"(?:^|\n)\t\[(txt|tbl|isd)\]\n", section)
            if m:
                frame.kind = m[1]
                rest = section[m.end():]
                frame.text = read_stream(rest, 0)[0] if m[1] == "txt" else rest
                if m[1] == "isd":
                    ref = [x.strip() for x in rest.split("\n")[:2]] + ["", ""]
                    frame.ref = (ref[0].replace(".X", ""), ref[1].lower())
            self.frames.append(frame)
        self.anchored = [f for f in self.frames if f.flags & ANCHORED]

    def _read_layout(self):
        # Paragraph number at which page 2, 3, ... begins.
        self.page_starts = [to_int(x) for x in self._section("pg")[1:] if x.strip()]
        m = re.search(r"\[lay\]\n.*?\t\[rght\]\n(.*?)\n\t\[", self._head, re.S)
        v = [to_int(x) for x in m[1].split("\n")] if m else []
        v += [0] * (20 - len(v))
        self.height, self.width = v[0] or 16839, v[1] or 11907
        # Without a layout of its own the document used an external style sheet.
        self.margin_bottom, self.margin_top = (v[4], v[6]) if m else (1440, 1440)
        self.columns, self.tabs = [], []
        i = 15
        for number in range(max(1, min(v[14], 8))):
            if i + 3 > len(v):
                break
            left, right, count = v[i:i + 3]
            i += 3
            pairs = list(zip(v[i:i + 2 * count:2], v[i + 1:i + 2 * count:2]))
            if number == 0:
                self.tabs = pairs
            self.columns.append((left, right))
            i += 2 * count
        if not self.columns or self.columns[0][1] <= self.columns[0][0]:
            self.columns = [(1440, self.width - 1440)]
        self.margin_left = max(0, self.columns[0][0])
        self.margin_right = max(0, self.width - self.columns[-1][1])
        self.header = self.footer = None
        parts = r"\n\t\[([hf])rght\]\n(.*?)(?=\n\t\[[hf]rght\]|\n\[\w|\Z)"
        for m in re.finditer(parts, self._head, re.S):
            for stream in re.split(r"\t\[txt\]\n", m[2])[1:]:
                stream = read_stream(stream + "\n", 0)[0]
                if plain_text(stream).strip() or "<:P" in stream:
                    name = "header" if m[1] == "h" else "footer"
                    if getattr(self, name) is None:
                        setattr(self, name, stream)

    def _read_objects(self):
        """[Embedded] maps objects to (offset, size) of data and snapshot."""
        self.objects = {}
        start = self.data.rfind(b"[Embedded]")
        if start < 0:
            return
        for line in self.data[start:].decode("latin-1").split("\n")[1:]:
            p = line.split()
            if len(p) >= 6 and all(x.isdigit() for x in p[2:6]):
                self.objects[p[0], p[1].lower()] = tuple(int(x) for x in p[2:6])

    def object_data(self, ref):
        """Return ``(data, snapshot)`` of an embedded object, or None."""
        if ref not in self.objects:
            return None
        o, n, o2, n2 = self.objects[ref]
        return self.data[o:o + n], self.data[o2:o2 + n2]

    def table(self, frame):
        text = frame.text
        head = ints(text.split("\n")[0]) + [0] * 5
        rows, cols, default_width = head[0], head[1], head[4] or 1000
        widths = {}
        m = re.search(r"\t\t\[w\]\n(.*?)\n\t\t\[e\]", text, re.S)
        for line in m[1].split("\n") if m else []:
            v = ints(line)
            if len(v) > 1:
                widths[v[0]] = v[1]
        table = Table(rows, [])
        data = text.split("\t\t[data]\n", 1)
        data = data[1] if len(data) > 1 else ""
        i = 0
        while i < len(data):
            start = i
            end = data.find("\n", i)
            end = len(data) if end < 0 else end
            line = data[i:end]
            i = end + 1
            if "[e]" in line:
                break
            if line[:1] != "\t":
                # A second stream after a cell holds its formula.
                if line.strip():
                    _, i = read_stream(data, start)
                    table.formulas += 1
                continue
            v = ints(line)
            if len(v) < 8 or not (0 <= v[0] < MAX_ROWS and 0 <= v[1] < MAX_COLUMNS):
                self.warnings.append("unreadable table cell skipped")
                continue
            cell = Cell(v)
            if v[7]:
                cell.text, i = read_stream(data, i)
            table.cells[v[0], v[1]] = cell
        cols = min(max([cols] + [c + 1 for _, c in table.cells]), MAX_COLUMNS)
        table.rows = min(max([rows] + [r + 1 for r, _ in table.cells]), MAX_ROWS)
        table.widths = [max(widths.get(c, default_width), 60) for c in range(cols)]
        if table.formulas:
            self.warnings.append("%d table formula(s) dropped, results kept" % table.formulas)
        return table
