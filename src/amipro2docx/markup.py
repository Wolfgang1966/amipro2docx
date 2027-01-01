"""Tokenizer for the Ami Pro text stream.

The text of a document, frame, table cell or header is plain text with codes in
angle brackets.  :func:`tokenize` turns it into a list of tuples:

``("text", s)``         decoded text; a style marker ``@Name@`` appears as
                        ``MARK + "Name" + MARK``
``("code", s)``         a formatting code without its brackets, e.g. ``+!``
``("block", s, body)``  a code with a nested text stream (footnote, note, ...)
``("para",)``           end of paragraph
"""

import re

MARK = "\x02"
BLOCK_CODES = (":F", ":N", ":H", ":h")  # footnote, note, header, footer
CONTROL = {0x17: "\xad", 0x0A: "\n", 0x09: "\t"}


def _cp1252(number):
    return bytes([number & 0xFF]).decode("cp1252", "replace")


def read_stream(s, start):
    """Return ``(stream, next_index)`` for the stream beginning at *start*.

    A stream ends at a line holding only ``>``; nested blocks end the same way.
    """
    i, depth = start, 0
    while i < len(s):
        end = s.find("\n", i)
        end = len(s) if end < 0 else end
        line = s[i:end]
        if line == ">":
            if depth == 0:
                return s[start:i], min(end + 1, len(s))
            depth -= 1
        else:
            for m in re.finditer(r"<:[FNHh]", line):
                rest = re.sub(r"<[*\\/].>", "", line[m.start() + 1:])
                if ">" not in rest and "<" not in rest:
                    depth += 1
        i = end + 1
    return s[start:], len(s)


def _escape(s, i):
    """Decode a character escape at *i*; return ``(text, length)`` or None."""
    d = s[i + 1:i + 2]
    if d == "<":
        return "<", 2
    if d in (";", "[") and s[i + 2:i + 3] == ">":
        return (">" if d == ";" else "["), 3
    if s[i + 3:i + 4] == ">" and d in ("\\", "/", "*"):
        code = ord(s[i + 2])
        if d == "\\":
            return _cp1252(code + 0x80), 4
        if d == "/":
            return _cp1252(code + 0x40), 4
        return CONTROL.get(code - 0x20, ""), 4
    return None


def tokenize(s):
    i, n = 0, len(s)
    out, buf = [], []

    def flush():
        if buf:
            out.append(("text", "".join(buf)))
            buf.clear()

    while i < n:
        c = s[i]
        if c == "\n":
            # A blank line ends a paragraph, a single newline is only a line
            # wrap in the file - unless a style marker follows it.
            if s[i:i + 2] == "\n\n":
                flush()
                out.append(("para",))
                i += 2
            else:
                if i > 0 and re.match(r"@[^@\n]+@", s[i + 1:i + 60]):
                    flush()
                    out.append(("para",))
                i += 1
        elif c == "@":
            if s[i:i + 2] == "@@":
                buf.append("@")
                i += 2
            else:
                buf.append(MARK)
                i += 1
        elif c != "<":
            buf.append(_cp1252(ord(c)))
            i += 1
        else:
            escape = _escape(s, i)
            if escape:
                buf.append(escape[0])
                i += escape[1]
                continue
            block = s[i + 1:i + 3] in BLOCK_CODES
            j = i + 1
            while j < n:
                if s[j] == "<" and s[j + 1:j + 2] in ("*", "\\", "/"):
                    j += 4
                    continue
                if s[j] == ">" or (block and s[j] == "\n"):
                    break
                j += 1
            code = s[i + 1:j]
            flush()
            if block and s[j:j + 1] == "\n":
                body, i = read_stream(s, j + 1)
                out.append(("block", code, body))
            else:
                out.append(("code", code.replace("\n", "")))
                i = j + 1
    flush()
    return out


def plain_text(s):
    """The text of a stream without codes and style markers."""
    text = "".join(t[1] for t in tokenize(s) if t[0] == "text")
    return re.sub(MARK + r"[^\x02\n]*" + MARK, "", text)
