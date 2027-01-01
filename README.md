# amipro2docx

Converts documents written with **Lotus Ami Pro** (`.sam`), a Windows word
processor of the early 1990s, to Word files (`.docx`).

The goal is to get the *content* of old documents back in an editable form with
most of its formatting. It is not a pixel-perfect reproduction.

- Needs Python 3.9 or later and nothing else
- Converts single files or whole folder trees
- Never changes the original files

**Status: beta.** The format was worked out from one private collection of 127
documents, all of format version 4. Please keep your originals and check the
results.

## Usage

Without installing, from a copy of this repository:

    cd src
    python3 -m amipro2docx /path/to/documents -o /path/to/output

Or install it with `python3 -m pip install .` and run:

    amipro2docx letter.sam              # writes letter.docx next to it
    amipro2docx old-documents -o new    # whole folder, keeps subfolders

| Option | Meaning |
| --- | --- |
| `-o DIR` | output folder (default: next to each source file) |
| `-f` | overwrite existing files |
| `-l de`, `-l en` | language for dates and spell checking (default: as stored in the file) |
| `-q` | do not print warnings |

Content that could not be carried over is reported as a warning. The exit code
is 1 if a file failed or none was found.

## What is converted

- Text with fonts, sizes, colours, bold, italic, underline, super/subscript
- Paragraph styles, alignment, indents, tabs, bullets and numbering
- Tables with merged cells and borders
- Text frames and pictures, anchored or at fixed positions
- Footnotes, headers, footers, page numbers, page size and margins
- Ami Draw drawings (as vector graphics), BMP and WMF pictures
- Previews of embedded OLE objects
- Simple equations as text, complex ones as their TeX-like source

## Known limits

- Line and page breaks can differ from the original.
- Table formulas are dropped; their last results are kept.
- Only one header and one footer per document; others are reported and dropped.
- Date fields become the fixed modification date stored in the document.
- Notes are inserted into the text as `[Note: ...]`.
- Numbers in lists are written as plain text, not as Word numbering.
- Columns use the width of Word's equal columns.
- Hatched fills in drawings become light solid fills.
- Linked pictures that are not stored in the file are missing.
- External style sheets (`.sty`) are not read.
- Password-protected documents are untested.

## Development

    python3 -m pip install -e .
    python3 -m unittest

The tests build small synthetic documents (see `tests/builder.py`). Please do
not attach private documents to issues; a minimal example is more useful.
What is known about the file format is described in
[docs/FORMAT.md](docs/FORMAT.md).

## License

[MIT](LICENSE)

This project is not affiliated with the owners of the Ami Pro or Word
trademarks.
