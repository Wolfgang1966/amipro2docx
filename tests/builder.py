"""Builds small synthetic Ami Pro files; no real documents are used in the tests."""

import struct

LAYOUT = ("[lay]\n\tStandard\n\t516\n\t[rght]\n\t\t16839\n\t\t11907\n\t\t2\n\t\t1440\n\t\t1300\n"
          "\t\t2\n\t\t1200\n\t\t1440\n\t\t0\n\t\t1\n\t\t0\n\t\t1\n\t\t0\n\t\t2\n\t\t1\n"
          "\t\t1440\n\t\t10467\n\t\t1\n\t\t1\n\t\t720\n"
          "\t[hrght]\n\t[lyfrm]\n\t\t1\n\t[txt]\n%s>\n\t[frght]\n\t[lyfrm]\n\t\t1\n\t[txt]\n%s>\n[elay]\n")


def style(name, bullet="", level=0, flags=0, size=240):
    return ("[tag]\n\t%s\n\t2\n\t[fnt]\n\t\tArial MT\n\t\t%d\n\t\t0\n\t\t%d\n\t[algn]\n\t\t1\n\t\t2\n"
            "\t\t0\n\t\t360\n\t\t360\n\t[spc]\n\t\t33\n\t\t273\n\t\t2\n\t\t72\n\t\t36\n\t\t2\n\t\t100\n"
            "\t[spec]\n\t\t0\n\t\t%d\n\t\t%s\n\t\t0\n" % (name, size, flags, level, bullet))


def frame(kind, content, flags=0x180044, page=1, box=(1440, 2000, 5440, 4000)):
    values = "".join("\t%d\n" % v for v in (page, flags) + tuple(box))
    return "[frm]\n%s\t[%s]\n%s" % (values, kind, content)


def document(body, styles="", frames="", header="", footer="", layout=True, objects=(),
             language=1, newline="\r\n"):
    text = "[ver]\n\t4\n[sty]\n\t\n[lang]\n\t%d\n[desc]\n\tA test\n\t700000000\n\t1\n" % language
    text += (styles or style("Text")) + frames
    text += LAYOUT % (header, footer) if layout else ""
    text += "[l1]\n\t0\n[pg]\n\t1\n\t9 0 0\n[edoc]\n" + body + "\n>\n"
    data = text.replace("\n", newline).encode("latin-1")
    index = ""
    for name, extension, content in objects:
        index += "%s %s %d %d 0 0 \n" % (name, extension, len(data), len(content))
        data += content
    return data + ("\n[Embedded]\n" + index + "00000001\n").encode("latin-1")


def drawing():
    """A line, a filled rectangle and a text inside a group."""
    def rec(kind, data):
        return struct.pack("<HH4h2H", kind, 16 + len(data), 0, 0, 1000, 500, 0, 0) + data

    def group(records):
        head = b"SM" + struct.pack("<5H4hH", 0x0102, 0, 0, len(records), 0, 0, 0, 1000, 500, 0)
        return head + b"".join(records)

    pen = bytes([20, 0, 255, 0, 0, 0])
    fill = bytes([0, 0, 255, 0, 255, 255, 255, 0]) + struct.pack("<H", 5) + bytes(8)
    line = rec(2, struct.pack("<4h", 0, 0, 1000, 500) + pen + b"\0")
    rect = rec(6, struct.pack("<4h", 10, 10, 90, 90) + pen + fill
               + struct.pack("<8h", 10, 10, 90, 10, 90, 90, 10, 90))
    text = rec(13, struct.pack("<4h", 100, 100, 300, 200) + bytes(47) + b"Label\0\0")
    nested = struct.pack("<HH4h", 14, 18, 0, 0, 1000, 500) + bytes(6) + group([text])
    return group([line, rect, nested])
