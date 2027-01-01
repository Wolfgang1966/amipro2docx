"""Ami Pro equations are a TeX dialect; renders the simple ones as text runs."""

import re

SYMBOLS = {
    "subseteq": "\u2286", "times": "\u00d7", "cup": "\u222a", "cap": "\u2229",
    "lambda": "\u03bb", "forall": "\u2200", "in": "\u2208", "leq": "\u2264",
    "geq": "\u2265", "emptyset": "\u2205", "quad": "  ", "cdot": "\u00b7",
    "mu": "\u00b5", "pi": "\u03c0", "alpha": "\u03b1", "beta": "\u03b2",
    "rightarrow": "\u2192", "infty": "\u221e", "int": "\u222b",
    "left": "", "right": "", "to": "", "of": "",
}
UNSUPPORTED = ("\\underset", "\\root", "\\matrix", "\\overset")


def to_runs(source):
    """Return a list of ``(text, None | "superscript" | "subscript")``."""
    if any(x in source for x in UNSUPPORTED):
        return [("[Formula, LaTeX: %s]" % source, None)]
    tokens = re.findall(r"\\text\s*\{[^}]*\}|\\[A-Za-z]+|\\.|[^\s]", source)
    pos = 0

    def flat(runs):
        return "".join(t for t, _ in runs)

    def sequence(stop):
        nonlocal pos
        runs = []
        while pos < len(tokens):
            token = tokens[pos]
            pos += 1
            if token == stop:
                break
            runs += item(token)
        return runs

    def argument():
        nonlocal pos
        if pos >= len(tokens):
            return []
        token = tokens[pos]
        pos += 1
        return item(token)

    def item(token):
        if token in "^_":
            return [(flat(argument()), "superscript" if token == "^" else "subscript")]
        if token == "{":
            return sequence("}")
        if token == "\\frac":
            parts = [flat(argument()), flat(argument())]
            parts = [p if re.fullmatch(r"[\w.,]+", p) else "(%s)" % p for p in parts]
            return [("/".join(parts), None)]
        if token.startswith("\\text"):
            return [(token[token.index("{") + 1:-1], None)] if "{" in token else []
        if token[0] == "\\":
            return [(SYMBOLS.get(token[1:], token[1:]), None)]
        return [] if token in "$}" else [(token, None)]

    try:
        return sequence(None)
    except RecursionError:
        return [("[Formula, LaTeX: %s]" % source, None)]
