"""Builds a .docx file from a :class:`~amipro2docx.document.Document`."""

import re
import zipfile
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from . import images, tex
from .document import ENGLISH, GERMAN, IN_CELL, font_name, to_int
from .markup import MARK, plain_text, tokenize

OOXML = "http://schemas.openxmlformats.org/"
REL = OOXML + "officeDocument/2006/relationships/"
CONTENT = "application/vnd.openxmlformats-officedocument.wordprocessingml."
NS = ('xmlns:w="%swordprocessingml/2006/main" '
      'xmlns:r="%sofficeDocument/2006/relationships" '
      'xmlns:wp="%sdrawingml/2006/wordprocessingDrawing"' % (OOXML, OOXML, OOXML))
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
EMU = 635  # per twip
MAX_TAB = 31680
MAX_DEPTH = 5

TAB_TYPES = {1: "left", 2: "center", 3: "right", 4: "decimal"}
STYLE_ALIGN = {2: "right", 4: "center", 8: "both"}
ALIGN_CODES = {"@": "left", "A": "right", "B": "center", "C": "both"}
BULLETS = {"0": "\u2022", "1": "\u25cb", "2": "\u25a0", "3": "\u25a1", "5": "\u25a0",
           "6": "\u25a1", "9": "\u2713", ".": "\u2022", "*": "\u2022"}
NUMBER_CODE = r"<\*([:-?])>"
LOCALES = {ENGLISH: "en-US", GERMAN: "de-DE"}
ENGLISH_MONTHS = ("January February March April May June July August September "
                  "October November December").split()
GERMAN_MONTHS = ("Januar Februar M\u00e4rz April Mai Juni Juli August September "
                 "Oktober November Dezember").split()


def xml_text(s):
    s = s.replace(MARK, "@")
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s), {'"': "&quot;"})


def fonts_xml(name):
    return '<w:rFonts w:ascii="{0}" w:hAnsi="{0}" w:cs="{0}"/>'.format(xml_text(name))


def tabs_xml(tabs):
    items = "".join(
        '<w:tab w:val="%s" w:pos="%d"/>' % (TAB_TYPES.get(kind & 7, "left"), pos)
        for kind, pos in sorted(set(tabs), key=lambda t: t[1]) if 0 < pos < MAX_TAB)
    return "<w:tabs>%s</w:tabs>" % items if items else ""


def indent_xml(left, first, right=None):
    return '<w:ind w:left="%d"%s %s="%d"/>' % (
        left, "" if right is None else ' w:right="%d"' % right,
        "w:hanging" if first < 0 else "w:firstLine", abs(first))


class RunFormat:
    """Character formatting in effect at some point of a paragraph."""

    def __init__(self):
        self.on = set()
        self.reset_font()

    def reset_font(self):
        self.font = self.size = self.color = None

    def set_font(self, args):
        """``size,Xname,r,g,b``; X is a font family digit."""
        v = args.split(",") + [""] * 5
        self.font = font_name(v[1][1:]) if v[1] else None
        self.size = round(to_int(v[0]) / 10) or None
        self.color = None
        if v[2]:
            color = "%02X%02X%02X" % tuple(to_int(x) & 255 for x in v[2:5])
            self.color = None if color == "000000" else color

    def xml(self, vertical=None):
        x = fonts_xml(self.font) if self.font else ""
        for code, element in (("!", "b"), ('"', "i"), ("(", "smallCaps"), ("%", "strike")):
            if code in self.on:
                x += "<w:%s/>" % element
        if self.color:
            x += '<w:color w:val="%s"/>' % self.color
        if self.size:
            size = min(max(self.size, 2), 3276)
            x += '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (size, size)
        for code, value in ((")", "double"), ("#", "single"), ("$", "words")):
            if code in self.on:
                x += '<w:u w:val="%s"/>' % value
                break
        if not vertical and "&" in self.on:
            vertical = "superscript"
        if not vertical and "'" in self.on:
            vertical = "subscript"
        if vertical:
            x += '<w:vertAlign w:val="%s"/>' % vertical
        return "<w:rPr>%s</w:rPr>" % x if x else ""


class Writer:
    def __init__(self, document):
        self.doc = document
        self.media = []  # images.Picture
        self.pictures = {}  # id(frame) -> number in media or None
        self.footnotes = []
        self.counters = {}
        self.sequences = {}
        self.last_style = None
        self.placed = set()
        self.next_id = 0
        self.header, self.footer = document.header, document.footer
        self.style_ids = {n: "Ami%d" % i for i, n in enumerate(document.styles)}

    def warn(self, message):
        self.doc.warnings.append(message)

    # --- pictures ---

    def picture_number(self, frame):
        if id(frame) not in self.pictures:
            number = None
            found = self.doc.object_data(frame.ref)
            if found is None:
                self.warn("picture is not embedded in the file")
            else:
                picture = images.load(frame.ref[1], *found)
                if picture is None:
                    self.warn("cannot show embedded %s object" % frame.ref[1])
                else:
                    self.media.append(picture)
                    number = len(self.media)
            self.pictures[id(frame)] = number
        return self.pictures[id(frame)]

    def picture(self, frame, floating=False):
        number = self.picture_number(frame)
        if number is None:
            return ""
        picture = self.media[number - 1]
        left, top, right, bottom = frame.box
        width, height = max(right - left, 200), max(bottom - top, 200)
        if picture.width and picture.height:
            scale = min(width / picture.width, height / picture.height)
            width, height = picture.width * scale, picture.height * scale
        limit = self.doc.width if floating else max(1000, self.doc.width - 400)
        scale = min(1, limit / width) * EMU
        cx, cy = max(1, int(width * scale)), max(1, int(height * scale))
        self.next_id += 1
        name = 'id="%d" name="Picture%d"' % (self.next_id, self.next_id)
        graphic = (
            '<a:graphic xmlns:a="{m}drawingml/2006/main">'
            '<a:graphicData uri="{m}drawingml/2006/picture">'
            '<pic:pic xmlns:pic="{m}drawingml/2006/picture">'
            "<pic:nvPicPr><pic:cNvPr {name}/><pic:cNvPicPr/></pic:nvPicPr>"
            '<pic:blipFill><a:blip r:embed="img{number}"/>'
            "<a:stretch><a:fillRect/></a:stretch></pic:blipFill>"
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            "</pic:pic></a:graphicData></a:graphic>"
        ).format(m=OOXML, name=name, number=number, cx=cx, cy=cy)
        props = '<wp:docPr %s descr="%s"/>' % (name, xml_text(picture.description))
        extent = '<wp:extent cx="%d" cy="%d"/>' % (cx, cy)
        zero = 'distT="0" distB="0" distL="0" distR="0"'
        if floating:
            inner = (
                '<wp:anchor {zero} simplePos="0" relativeHeight="{z}" behindDoc="0" '
                'locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                '<wp:positionH relativeFrom="page"><wp:posOffset>{x}</wp:posOffset>'
                '</wp:positionH><wp:positionV relativeFrom="page">'
                "<wp:posOffset>{y}</wp:posOffset></wp:positionV>{extent}"
                '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
                '<wp:wrapSquare wrapText="bothSides"/>{props}<wp:cNvGraphicFramePr/>'
                "{graphic}</wp:anchor>"
            ).format(zero=zero, z=self.next_id + 10, x=max(left, 0) * EMU,
                     y=max(top, 0) * EMU, extent=extent, props=props, graphic=graphic)
        else:
            inner = "<wp:inline %s>%s%s%s</wp:inline>" % (zero, extent, props, graphic)
        return "<w:r><w:drawing>%s</w:drawing></w:r>" % inner

    def equation(self, frame):
        found = self.doc.object_data(frame.ref)
        if found is None:
            self.warn("equation is not embedded in the file")
            return []
        # The first line holds font settings, the rest is the equation.
        return tex.to_runs(found[0].decode("cp1252", "replace").split("\n", 1)[-1].strip())

    # --- paragraphs ---

    def list_label(self, style_name, style):
        code = style.bullet
        if not re.search(NUMBER_CODE, code):
            return BULLETS.get(code[2:3], "\u2022")
        level = style.level
        key = level or style_name
        if not level and self.last_style != style_name:
            self.counters[key] = 0
        self.counters[key] = self.counters.get(key, 0) + 1
        if level:
            for other in self.counters:
                if isinstance(other, int) and other > level:
                    self.counters[other] = 0
        depth = level - len(re.findall(NUMBER_CODE, code))

        def number(m):
            nonlocal depth
            depth += 1
            n = self.counters.get(depth if level else key, 0)
            if m[1] in "=>" and 0 < n < 27:
                return chr((64 if m[1] == "=" else 96) + n)
            return str(n)

        return re.sub(NUMBER_CODE, number, code)

    def paragraphs(self, stream, frame="", context="body", depth=0, floats=None):
        """Convert a text stream to a list of paragraph and table elements."""
        split, current = [], []
        for token in tokenize(stream):
            if token[0] == "para":
                split.append(current)
                current = []
            else:
                current.append(token)
        if any(t[0] != "text" or t[1].strip() for t in current):
            split.append(current)
        out = []
        for index, tokens in enumerate(split):
            for f in floats.pop(index, []) if floats else []:
                out += self.floating(f)
            out += Paragraph(self, tokens, frame, context, depth).render()
        return out

    def footnote(self, stream, depth):
        number = len(self.footnotes) + 1
        self.footnotes.append("")
        parts = self.paragraphs(stream, context="footnote", depth=depth + 1)
        while len(parts) > 1 and "<w:t" not in parts[-1].replace("<w:tab", ""):
            parts.pop()
        sup = '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>%s</w:r>'
        xml = "".join(parts) or "<w:p><w:pPr></w:pPr></w:p>"
        xml = xml.replace("</w:pPr>", "</w:pPr>" + sup % "<w:footnoteRef/>", 1)
        self.footnotes[number - 1] = xml
        return sup % ('<w:footnoteReference w:id="%d"/>' % number)

    # --- tables and frames ---

    def table(self, frame, depth):
        table = self.doc.table(frame)
        widths, cells = table.widths, table.cells
        columns = len(widths)
        covered = {}  # cell -> (head row, head column, column span)
        for (r, c), cell in cells.items():
            if cell.is_merged_head:
                rows, cols = cell.span
                for a in range(r, min(r + rows, table.rows)):
                    for b in range(c, min(c + cols, columns)):
                        covered[a, b] = (r, c, cols)
        last = max([r for (r, _), cell in cells.items()
                    if cell.text.strip() or cell.borders or cell.is_merged_head] or [0])
        xml = ""
        for r in range(min(table.rows, last + 1)):
            xml += "<w:tr>"
            c = 0
            while c < columns:
                cell, head, span, merge = cells.get((r, c)), covered.get((r, c)), 1, ""
                if head:
                    span = max(1, min(head[2] - (c - head[1]), columns - c))
                    if head[:2] != (r, c):
                        merge = "<w:vMerge/>"
                    elif cell.span[0] > 1:
                        merge = '<w:vMerge w:val="restart"/>'
                props = '<w:tcW w:w="%d" w:type="dxa"/>' % sum(widths[c:c + span])
                if span > 1:
                    props += '<w:gridSpan w:val="%d"/>' % span
                props += merge + self.cell_borders(cell.borders if cell else 0)
                content = self.cell_content(cells, r, c, span, depth)
                xml += "<w:tc><w:tcPr>%s</w:tcPr>%s</w:tc>" % (props, content)
                c += span
            xml += "</w:tr>"
        grid = "".join('<w:gridCol w:w="%d"/>' % w for w in widths)
        return ('<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
                '<w:tblCellMar><w:left w:w="50" w:type="dxa"/><w:right w:w="50" w:type="dxa"/>'
                "</w:tblCellMar></w:tblPr><w:tblGrid>%s</w:tblGrid>%s</w:tbl>"
                '<w:p><w:pPr><w:spacing w:before="0" w:after="0"/></w:pPr></w:p>'
                % (sum(widths), grid, xml))

    @staticmethod
    def cell_borders(bits):
        xml = ""
        for side, shift in (("top", 8), ("left", 0), ("bottom", 12), ("right", 4)):
            line = (bits >> shift) & 15
            if line:
                xml += '<w:%s w:val="%s" w:sz="%d" w:space="0" w:color="auto"/>' % (
                    side, "double" if 4 <= line <= 7 else "single", 4 if line < 2 else 8)
        return "<w:tcBorders>%s</w:tcBorders>" % xml if xml else ""

    def cell_content(self, cells, r, c, span, depth):
        parts = []
        for k in range(c, c + span):
            cell = cells.get((r, k))
            if cell is None:
                continue
            if cell.text and (k == c or plain_text(cell.text).strip()):
                parts += self.paragraphs(cell.text, context="cell", depth=depth)
            index = cell.frame_index
            if index is not None and 0 <= index < len(self.doc.frames):
                f = self.doc.frames[index]
                if f.kind == "isd" and id(f) not in self.placed:
                    self.placed.add(id(f))
                    parts.append("<w:p>%s</w:p>" % self.picture(f))
        while (len(parts) > 1 and "</w:tbl>" not in parts[-1]
               and not re.search(r"<w:(t|drawing|sym)[ >]", parts[-1])):
            parts.pop()
        return "".join(parts) or "<w:p/>"

    def floating(self, frame):
        """A frame at a fixed position on the page."""
        left, top, right, bottom = frame.box
        self.placed.add(id(frame))
        if frame.kind == "isd":
            if frame.ref[1] == ".tex":
                return []
            picture = self.picture(frame, floating=True)
            return ["<w:p>%s</w:p>" % picture] if picture else []
        if frame.kind == "tbl":
            return [self.table(frame, 1)]
        if frame.kind != "txt":
            return []
        if not plain_text(frame.text).strip() and not re.search("<:[DPAt]", frame.text):
            return []
        position = (
            '<w:framePr w:w="%d" w:h="%d" w:hRule="atLeast" w:hSpace="60" w:wrap="around" '
            'w:vAnchor="page" w:hAnchor="page" w:x="%d" w:y="%d"/>'
            % (min(max(right - left, 300), MAX_TAB), min(max(bottom - top, 100), MAX_TAB),
               max(left, 1), max(top, 1)))
        return self.paragraphs(frame.text, position, context="frame", depth=1)

    # --- parts of the package ---

    def body_xml(self):
        floats = {}
        for frame in self.doc.frames:
            if frame in self.doc.anchored or (frame.flags & IN_CELL and frame.kind == "isd"):
                continue
            page = frame.page - 2
            starts = self.doc.page_starts
            start = starts[page] if 0 <= page < len(starts) else 0
            floats.setdefault(start, []).append(frame)
        body = self.paragraphs(self.doc.body, floats=floats)
        for start in sorted(floats):
            for frame in floats[start]:
                body += self.floating(frame)
        for frame in self.doc.frames:
            if id(frame) not in self.placed:
                lost = self.floating(frame)
                if lost:
                    self.warn("frame without anchor appended at the end")
                    body += lost
        return "".join(body) or "<w:p/>"

    def styles_xml(self):
        locale = LOCALES.get(self.doc.language)
        lang = '<w:lang w:val="%s"/>' % locale if locale else ""
        xml = ("<w:docDefaults><w:rPrDefault><w:rPr>%s<w:sz w:val=\"24\"/>%s</w:rPr>"
               '</w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" '
               'w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
               % (fonts_xml("Times New Roman"), lang))
        for name, s in self.doc.styles.items():
            left, first, rest = s.indent
            para = tabs_xml(self.doc.tabs)
            para += '<w:spacing w:before="%d" w:after="%d"/>' % (
                min(max(s.before, 0), 2000), min(max(s.after, 0), 2000))
            para += indent_xml(left + rest, first - rest)
            para += '<w:jc w:val="%s"/>' % STYLE_ALIGN.get(s.align, "left")
            run = fonts_xml(s.font or "Times New Roman")
            run += ("<w:b/>" if s.flags & 1 else "") + ("<w:i/>" if s.flags & 2 else "")
            if s.color:
                run += '<w:color w:val="%02X%02X%02X"/>' % (
                    s.color & 255, s.color >> 8 & 255, s.color >> 16 & 255)
            run += '<w:sz w:val="%d"/>' % min(max(2, round(s.size / 10)), 3276)
            run += '<w:u w:val="single"/>' if s.flags & 12 else ""
            xml += ('<w:style w:type="paragraph" w:customStyle="1" w:styleId="%s">'
                    '<w:name w:val="Ami %s"/><w:basedOn w:val="Normal"/><w:qFormat/>'
                    "<w:pPr>%s</w:pPr><w:rPr>%s</w:rPr></w:style>"
                    % (self.style_ids[name], xml_text(name), para, run))
        return xml

    def section_xml(self, parts):
        d = self.doc
        xml = "".join('<w:%sReference w:type="default" r:id="%s"/>' % (p, p) for p in parts)
        xml += '<w:pgSz w:w="%d" w:h="%d"%s/>' % (
            d.width, d.height, ' w:orient="landscape"' if d.width > d.height else "")
        xml += ('<w:pgMar w:top="%d" w:right="%d" w:bottom="%d" w:left="%d" '
                'w:header="400" w:footer="400" w:gutter="0"/>'
                % (d.margin_top, d.margin_right, d.margin_bottom, d.margin_left))
        if len(d.columns) > 1:
            gap = max(0, d.columns[1][0] - d.columns[0][1])
            xml += '<w:cols w:num="%d" w:space="%d"/>' % (len(d.columns), gap)
        return "<w:sectPr>%s</w:sectPr>" % xml

    def save(self, target):
        body = self.body_xml()
        extra = {}
        for part, stream in (("header", self.header), ("footer", self.footer)):
            if stream:
                tag = "w:hdr" if part == "header" else "w:ftr"
                content = "".join(self.paragraphs(stream, context="margin")) or "<w:p/>"
                extra[part] = "<%s %s>%s</%s>" % (tag, NS, content, tag)
        margins = list(extra)
        if self.footnotes:
            separators = "".join(
                '<w:footnote w:type="%s" w:id="%d"><w:p><w:r><w:%s/></w:r></w:p></w:footnote>'
                % (kind, number, kind)
                for kind, number in (("separator", -1), ("continuationSeparator", 0)))
            notes = "".join('<w:footnote w:id="%d">%s</w:footnote>' % (i, x)
                            for i, x in enumerate(self.footnotes, 1))
            extra["footnotes"] = "<w:footnotes %s>%s%s</w:footnotes>" % (NS, separators, notes)

        def relations(items):
            return '<Relationships xmlns="%spackage/2006/relationships">%s</Relationships>' % (
                OOXML, "".join('<Relationship Id="%s" Type="%s" Target="%s"/>' % x for x in items))

        pictures = [("img%d" % i, REL + "image", "media/image%d.%s" % (i, p.extension))
                    for i, p in enumerate(self.media, 1)]
        links = [("styles", REL + "styles", "styles.xml")] + pictures
        overrides = [("/word/document.xml", CONTENT + "document.main+xml"),
                     ("/word/styles.xml", CONTENT + "styles+xml"),
                     ("/docProps/core.xml",
                      "application/vnd.openxmlformats-package.core-properties+xml")]
        files = {}
        for part, xml in extra.items():
            files["word/%s.xml" % part] = xml
            files["word/_rels/%s.xml.rels" % part] = relations(pictures)
            links.append((part, REL + part, part + ".xml"))
            overrides.append(("/word/%s.xml" % part, CONTENT + part + "+xml"))
        types = (("rels", "application/vnd.openxmlformats-package.relationships+xml"),
                 ("xml", "application/xml"), ("png", "image/png"),
                 ("bmp", "image/bmp"), ("wmf", "image/x-wmf"))
        files["[Content_Types].xml"] = (
            '<Types xmlns="%spackage/2006/content-types">%s%s</Types>' % (
                OOXML,
                "".join('<Default Extension="%s" ContentType="%s"/>' % t for t in types),
                "".join('<Override PartName="%s" ContentType="%s"/>' % o for o in overrides)))
        core = OOXML + "package/2006/"
        files["_rels/.rels"] = relations([
            ("doc", REL + "officeDocument", "word/document.xml"),
            ("core", core + "relationships/metadata/core-properties", "docProps/core.xml")])
        files["docProps/core.xml"] = (
            '<cp:coreProperties xmlns:cp="%smetadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            "<dc:description>%s</dc:description>"
            '<dcterms:modified xsi:type="dcterms:W3CDTF">%s</dcterms:modified>'
            "</cp:coreProperties>"
            % (core, xml_text(self.doc.description), self.doc.date.strftime("%Y-%m-%dT%H:%M:%SZ")))
        files["word/_rels/document.xml.rels"] = relations(links)
        files["word/styles.xml"] = "<w:styles %s>%s</w:styles>" % (NS, self.styles_xml())
        files["word/document.xml"] = "<w:document %s><w:body>%s%s</w:body></w:document>" % (
            NS, body, self.section_xml(margins))
        for xml in files.values():
            ElementTree.fromstring(xml)  # never write a file that is not well-formed
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            for name in sorted(files, key=lambda n: n != "[Content_Types].xml"):
                z.writestr(name, (XML + files[name]).encode("utf-8"))
            for (_, _, name), picture in zip(pictures, self.media):
                z.writestr("word/" + name, picture.data)


class Paragraph:
    """Converts the tokens of one paragraph."""

    def __init__(self, writer, tokens, frame, context, depth):
        self.w = writer
        self.frame, self.context, self.depth = frame, context, depth
        self.style = None
        if tokens and tokens[0][0] == "text":
            m = re.match(MARK + r"([^\x02\n]+)" + MARK, tokens[0][1])
            if m:
                self.style = m[1]
                tokens = [("text", tokens[0][1][m.end():])] + tokens[1:]
        self.tokens = tokens
        self.format = RunFormat()
        self.runs = []
        self.after = []  # tables and frames that follow the paragraph
        self.visible = False
        self.align = self.indent = self.tabs = None

    def text(self, s, vertical=None):
        props = self.format.xml(vertical)
        font = self.format.font
        if font and re.search("wingdings|symbol", font, re.I):
            for c in s:
                if c in "\t\n":
                    inner = "<w:tab/>" if c == "\t" else "<w:br/>"
                else:
                    inner = '<w:sym w:font="%s" w:char="F0%02X"/>' % (
                        xml_text(font), c.encode("cp1252", "replace")[0])
                self.runs.append("<w:r>%s%s</w:r>" % (props, inner))
            return
        special = {"\t": "<w:tab/>", "\n": "<w:br/>", "\xad": "<w:softHyphen/>"}
        inner = "".join(
            special.get(part) or '<w:t xml:space="preserve">%s</w:t>' % xml_text(part)
            for part in re.split(r"([\t\n\xad])", s) if part)
        if inner:
            self.runs.append("<w:r>%s%s</w:r>" % (props, inner))

    def page_number(self, args):
        """``style,start,prefix``; a leading ``i`` selects roman numerals."""
        roman = args.startswith("i")
        v = args[1 if roman else 0:].split(",", 2)
        if len(v) > 2 and v[2]:
            self.text(plain_text(v[2]))
        props = self.format.xml()
        for inner in ('<w:fldChar w:fldCharType="begin"/>',
                      '<w:instrText xml:space="preserve"> PAGE%s </w:instrText>'
                      % (" \\* roman" if roman else ""),
                      '<w:fldChar w:fldCharType="separate"/>', "<w:t>1</w:t>",
                      '<w:fldChar w:fldCharType="end"/>'):
            self.runs.append("<w:r>%s%s</w:r>" % (props, inner))

    def block(self, code, body):
        kind = code[:2]
        if kind == ":F" and self.context == "body":
            self.runs.append(self.w.footnote(body, self.depth))
        elif kind in (":H", ":h") and self.context == "body":
            text = plain_text(body)
            if text.strip() or "<:P" in body:
                name = "header" if kind == ":H" else "footer"
                current = getattr(self.w, name)
                if current is None:
                    setattr(self.w, name, body)
                elif plain_text(current) != text:
                    self.w.warn("additional %s dropped: %s" % (name, " ".join(text.split())[:80]))
        else:
            self.text(" [Note: %s] " % plain_text(body).strip())
            self.visible = True

    def anchor(self, args):
        anchored = self.w.doc.anchored
        if self.depth >= MAX_DEPTH or not args.strip().isdigit():
            return
        if int(args) >= len(anchored):
            self.w.warn("anchor without frame")
            return
        frame = anchored[int(args)]
        self.w.placed.add(id(frame))
        if frame.kind == "isd":
            if frame.ref[1] == ".tex":
                for text, vertical in self.w.equation(frame):
                    self.text(text, vertical)
            else:
                self.runs.append(self.w.picture(frame))
            self.visible = True
        elif frame.kind == "tbl":
            self.after.append(self.w.table(frame, self.depth + 1))
        elif frame.kind == "txt":
            self.after += self.w.paragraphs(frame.text, context="frame", depth=self.depth + 1)

    def code(self, code, following):
        kind, name, args = code[:1], code[1:2], code[2:]
        if kind in ("+", "-") and name:
            if name in ALIGN_CODES:
                if kind == "+":
                    self.align = ALIGN_CODES[name]
            elif kind == "+":
                self.format.on.add(name)
            else:
                self.format.on.discard(name)
        elif kind != ":":
            return
        elif name == "f":
            if args:
                self.format.set_font(args)
            else:
                self.format.reset_font()
        elif name == "I":
            self.indent = ([to_int(x) for x in args.split(",")] + [0] * 4)[:4]
        elif name == "R":
            v = [to_int(x) for x in args.split(",") if x.strip()]
            self.tabs = list(zip(v[2::2], v[3::2])) if len(v) > 1 else None
        elif name == "X":
            # Sequence field (e.g. figure numbers) whose result was not stored.
            m = re.match(r"\d+,\d+;(Seq .*)", args)
            stored = following and following[0] == "text" and re.match(r"\d", following[1])
            if m and not stored:
                n = self.w.sequences[m[1]] = self.w.sequences.get(m[1], 0) + 1
                self.text(str(n))
        elif name == "p":
            self.runs.append('<w:r><w:br w:type="page"/></w:r>')
        elif name == "P":
            self.page_number(args)
            self.visible = True
        elif name == "D":
            date = self.w.doc.date
            if self.w.doc.language == GERMAN:
                self.text("%d. %s %d" % (date.day, GERMAN_MONTHS[date.month - 1], date.year))
            else:
                self.text("%d %s %d" % (date.day, ENGLISH_MONTHS[date.month - 1], date.year))
            self.visible = True
        elif name in ("A", "t"):
            self.anchor(args)

    def render(self):
        for i, token in enumerate(self.tokens):
            if token[0] == "text":
                self.text(token[1])
                self.visible = self.visible or bool(token[1].strip())
            elif token[0] == "block":
                self.block(token[1], token[2])
            else:
                self.code(token[1], self.tokens[i + 1] if i + 1 < len(self.tokens) else None)
        styles = self.w.doc.styles
        name = self.style if self.style in styles else None
        name = name or next((n for n in ("Text", "Body Text") if n in styles), None)
        style = styles.get(name)
        props = '<w:pStyle w:val="%s"/>' % self.w.style_ids[name] if name else ""
        props += self.frame
        label = ""
        if style and style.bullet and self.visible and self.context != "footnote":
            label = self.w.list_label(self.style, style)
        if self.visible:
            self.w.last_style = self.style
        props += tabs_xml(self.tabs or [])
        if self.indent or label:
            left, first, rest, right = self.indent or style.indent + [0]
            left, first = left + rest, first - rest
            if label and first >= 0:
                left = max(left, 360)
                first = -min(left, max(rest, 360))
            props += indent_xml(left, first, right)
        if self.align:
            props += '<w:jc w:val="%s"/>' % self.align
        if label:
            self.runs.insert(0, "<w:r><w:t>%s</w:t><w:tab/></w:r>" % xml_text(label))
        out = []
        if self.runs or not self.after:
            out.append("<w:p><w:pPr>%s</w:pPr>%s</w:p>" % (props, "".join(self.runs)))
        return out + self.after
