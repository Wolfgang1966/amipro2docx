# The Ami Pro file format, as far as this converter knows it

These are observations from documents of version 4, not an official
specification. Names of fields are guesses based on their effect.

## Overall structure

A `.sam` file is text in Windows code page 1252, divided into sections such as
`[name]`. Lines end with CR LF, sometimes CR CR LF. Most values stand on a line
of their own, indented with tabs. Lengths are in twips (1/1440 inch).

| Section | Content |
| --- | --- |
| `[ver]` | format version |
| `[sty]` | external style sheet |
| `[lang]` | language: 1 English, 7 German (often not the language of the text) |
| `[desc]` | description, time stamps (Unix time), statistics |
| `[tag]` | one paragraph style each |
| `[frm]` | one frame each: page, flags, left, top, right, bottom, content |
| `[lay]` | page layout |
| `[pg]` | paragraph number at which each page starts |
| `[edoc]` | the text, up to a line containing only `>` |
| `[Embedded]` | index of binary objects, at the end of the file |

## Text

An empty line ends a paragraph. A single line break is only a wrap in the file,
unless the next line starts with a style marker. `@Name@` at the start of a
paragraph selects its style; `@@` is a literal at sign.

### Characters

| Code | Meaning |
| --- | --- |
| `<\c>` | character `c` + 0x80, e.g. `<\d>` = ä |
| `</c>` | character `c` + 0x40 |
| `<*c>` | control character `c` - 0x20: `<**>` line break, `<*7>` soft hyphen |
| `<<` `<;>` `<[>` | `<`, `>` and `[` |

### Attributes

`<+x>` switches on, `<-x>` switches off.

| x | Meaning | x | Meaning |
| --- | --- | --- | --- |
| `!` | bold | `'` | subscript |
| `"` | italic | `(` | small capitals |
| `#` | underline | `)` | double underline |
| `$` | word underline | `@` `A` | align left, right |
| `%` | strikethrough | `B` `C` | centre, justify |
| `&` | superscript | | |

### Other codes

| Code | Meaning |
| --- | --- |
| `<:fsize,Xname,r,g,b>` | font; X is a family digit; `<:f>` returns to the style |
| `<:Iall,first,rest,right>` | indents |
| `<:R1,n,type,pos,...>` | tabs: 1 left, 2 centre, 3 right, 4 decimal |
| `<:p<* >>` | page break |
| `<:Pstyle,start,prefix>` | page number |
| `<:D...>` | date |
| `<:An>` `<:tn>` | anchor of frame or table n, counting only anchored frames |
| `<:Xn,m;Seq name>` | sequence number |
| `<:F` | footnote: text follows from the next line up to a line with `>` |
| `<:N` | note, same form |
| `<:H` `<:h` | header and footer set within the text, same form |
| `<:#...>` | cached line layout, can be ignored |

## Frames

Flag bits 0x180000 mark frames that are anchored in the text; 0x20 marks
pictures in table cells. The content is `[txt]` (a text stream), `[tbl]` (a
table) or `[isd]` (object number `.Xn` and its type).

### Tables

`[tbl]` starts with rows, columns, two more values and the default column
width. `[h]` and `[w]` list differing row heights and column widths. `[data]`
has one line per cell:

    row column flags rowspan colspan ? borders hasText ? ? objects frame

Flag 0x100 marks the first cell of a merged area. `borders` has four bits each
for left, right, top and bottom, from the lowest. If `hasText` is set, a text
stream follows; a second stream is the formula.

## Embedded objects

Each line of `[Embedded]` is

    number .type offset length snapshotOffset snapshotLength

| Type | Content |
| --- | --- |
| `.sdw` | Ami Draw drawing |
| `.bmp` `.wmf` | ordinary Windows files |
| `.tex` | equation: a line with font settings, then a TeX dialect |
| `.ole` | OLE 1 object, often with a `METAFILEPICT` preview |

### Ami Draw

A little-endian file of nested groups. A group has a 22-byte header: `SM`, the
number of records at offset 8 and the bounding box at offset 12. Each record
starts with type, length and bounding box (16 bytes in total).

| Type | Shape | Type | Shape |
| --- | --- | --- | --- |
| 2 | line | 9 | rounded rectangle |
| 4 | polyline | 10, 11 | circle, ellipse |
| 5 | polygon | 12 | arc (Bézier curve) |
| 6, 7 | rectangle, square | 13 | text |
| | | 14 | group; its `SM` header follows the record |

### Snapshots

`SS`, width, height, bytes per line (16 bits each), planes and bits per pixel
(1 and 4), then from offset 18 the picture: for every line four bit planes.
