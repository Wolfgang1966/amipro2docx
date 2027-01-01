import contextlib
import io
import re
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from amipro2docx import cli, images, tex
from amipro2docx.document import AmiProError, Document
from amipro2docx.markup import MARK, plain_text, tokenize
from amipro2docx.writer import Writer

from . import builder


def convert(data, **options):
    doc = Document(data, **options)
    target = io.BytesIO()
    Writer(doc).save(target)
    return doc, zipfile.ZipFile(target)


def read(package, name="document"):
    xml = package.read("word/%s.xml" % name).decode("utf-8")
    return xml.split("\n", 1)[1]  # without the XML declaration


def text_of(xml):
    lines = re.sub(r"</w:p>", "\n", xml)
    lines = re.sub(r"<w:tab/>", "\t", lines)
    return re.sub(r"<[^>]+>", "", lines)


class MarkupTest(unittest.TestCase):
    def test_character_escapes(self):
        self.assertEqual(plain_text(r"<\D><\V><\\> <\d><\v><\|> <\_>"), "ÄÖÜ äöü ß")
        self.assertEqual(plain_text("</{>x</k> 20</p>"), "»x« 20°")
        self.assertEqual(plain_text("a<<b<;> <[>c] me@@home"), "a<b> [c] me@home")

    def test_line_wrap_and_paragraph(self):
        self.assertEqual(tokenize("one \ntwo\n\nthree"),
                         [("text", "one two"), ("para",), ("text", "three")])

    def test_style_marker_after_single_newline(self):
        self.assertEqual([t[0] for t in tokenize("@A@x\n@A@y")], ["text", "para", "text"])
        self.assertEqual(tokenize("@A@x")[0][1], MARK + "A" + MARK + "x")

    def test_nested_codes_and_blocks(self):
        self.assertEqual(tokenize(r"<:X1,2;A<\_>B>t"), [("code", r":X1,2;A<\_>B"), ("text", "t")])
        self.assertEqual(tokenize("a<:F\nnote\n\n>\nb"),
                         [("text", "a"), ("block", ":F", "note\n\n"), ("text", "b")])


class DocumentTest(unittest.TestCase):
    def test_formatting(self):
        _, z = convert(builder.document(
            "<+!>bold<-!> plain<:f280,2Times New Roman,255,0,0>red<:f> 10<+&>2<-&>\n\n<+B>middle\n"))
        xml = read(z)
        self.assertRegex(xml, r"<w:b/></w:rPr><w:t [^>]*>bold<")
        self.assertRegex(xml, r'<w:color w:val="FF0000"/><w:sz w:val="28"/>')
        self.assertIn('<w:vertAlign w:val="superscript"/>', xml)
        self.assertIn('<w:jc w:val="center"/>', xml)
        self.assertEqual(text_of(xml), "bold plainred 102\nmiddle\n")

    def test_line_endings(self):
        for newline in ("\n", "\r\n", "\r\r\n"):
            _, z = convert(builder.document("one\n\ntwo\n", newline=newline))
            self.assertEqual(text_of(read(z)), "one\ntwo\n")

    def test_styles_and_lists(self):
        styles = (builder.style("Text") + builder.style("H1", "<*:>.", 1, flags=1)
                  + builder.style("H2", "<*:>.<*:>.", 2) + builder.style("B", "<*0>"))
        doc, z = convert(builder.document(
            "@H1@a\n\n@H2@b\n\n@H2@c\n\n@H1@d\n\n@H2@e\n\n@B@f\n\n@Unknown@g\n", styles))
        self.assertEqual(text_of(read(z)),
                         "1.\ta\n1.1.\tb\n1.2.\tc\n2.\td\n2.1.\te\n•\tf\ng\n")
        self.assertEqual(doc.styles["H1"].font, "Arial")
        self.assertIn('<w:name w:val="Ami H1"/>', read(z, "styles"))

    def test_page_header_footer_and_date(self):
        data = builder.document("<:Dj>\n", header="Head\n\n", footer="Page <:P1,0,>\n\n")
        _, z = convert(data)
        self.assertEqual(text_of(read(z)), "7 March 1992\n")
        self.assertIn("Head", read(z, "header"))
        self.assertIn(" PAGE ", read(z, "footer"))
        self.assertIn('w:top="1200" w:right="1440" w:bottom="1300" w:left="1440"', read(z))
        _, z = convert(data, language=7)
        self.assertEqual(text_of(read(z)), "7. März 1992\n")

    def test_missing_layout_gets_usable_margins(self):
        _, z = convert(builder.document("x\n", layout=False))
        self.assertIn('w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"', read(z))

    def test_footnote_and_note(self):
        _, z = convert(builder.document("a<:F\nfoot\n\n>\nb<:N1,X\nremark\n>\n\n"))
        self.assertIn('<w:footnoteReference w:id="1"/>', read(z))
        self.assertIn("foot", read(z, "footnotes"))
        self.assertIn("[Note: remark]", read(z))

    def test_table(self):
        cells = ("\t\t 2 3 0 0 1000 0\n\t\t[w]\n\t\t\t 1 2500 0\n\t\t[e]\n\t\t[data]\n"
                 "\t\t\t 0 0 256 1 2 0 4369 1 0 0 0 0\nhead\n\n>\n"
                 "\t\t\t 0 2 0 0 0 0 0 1 0 0 0 0\nr<\\|>\n\n>\n"
                 "\t\t\t 1 0 0 0 0 0 0 1 0 0 0 0\n5.00\n\n>\nsum(A1..A2)\n\n>\n"
                 "\t\t\t 1 2 0 0 0 0 0 1 0 0 0 0\nend\n\n>\n\t\t[e]\n\t[tble]\n")
        doc, z = convert(builder.document("before\n\n<:t0>\n", frames=builder.frame("tbl", cells)))
        xml = read(z)
        self.assertEqual(re.findall(r'gridCol w:w="(\d+)"', xml), ["1000", "2500", "1000"])
        self.assertIn('<w:gridSpan w:val="2"/>', xml)
        self.assertEqual(text_of(xml).split(), ["before", "head", "rü", "5.00", "end"])
        self.assertEqual(doc.warnings, ["1 table formula(s) dropped, results kept"])

    def test_text_frames(self):
        frames = builder.frame("txt", "fixed\n\n>\n", flags=0x240)
        frames += builder.frame("txt", "anchored\n\n>\n")
        _, z = convert(builder.document("x<:A0>y\n", frames=frames))
        self.assertEqual(text_of(read(z)).split(), ["fixed", "xy", "anchored"])
        self.assertIn('w:x="1440" w:y="2000"', read(z))

    def test_frame_containing_itself(self):
        _, z = convert(builder.document("<:A0>\n", frames=builder.frame("txt", "a<:A0>\n\n>\n")))
        self.assertIn("a", text_of(read(z)))

    def test_embedded_objects(self):
        ref = "\t\t.X%d\n\t\t%s\n\t\t\n"
        frames = builder.frame("isd", ref % (1, ".sdw")) + builder.frame("isd", ref % (2, ".tex"))
        frames += builder.frame("isd", ref % (3, ".bmp"))
        objects = [("1", ".sdw", builder.drawing()),
                   ("2", ".tex", b"Times,18\r\n$10^{-5}$m")]
        doc, z = convert(builder.document("<:A0> <:A1> <:A2>\n", frames=frames, objects=objects))
        self.assertIn('descr="Drawing: Label"', read(z))
        self.assertTrue(z.read("word/media/image1.wmf").startswith(b"\xd7\xcd\xc6\x9a"))
        self.assertIn("10-5m", text_of(read(z)))
        self.assertEqual(doc.warnings, ["picture is not embedded in the file"])

    def test_package_is_well_formed(self):
        _, z = convert(builder.document("x & y \x01<;>\n", header="h\n\n"))
        self.assertIsNone(z.testzip())
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                ElementTree.fromstring(z.read(name))
        self.assertEqual(text_of(read(z)), "x &amp; y &gt;\n")

    def test_damaged_input(self):
        for data in (b"", b"hello", b"[ver]\n\t4\n"):
            with self.assertRaises(AmiProError):
                Document(data)
        whole = builder.document("text<:F\nn\n>\n", frames=builder.frame("tbl", "\t\t 2 2\n"))
        for cut in range(whole.find(b"[edoc]") + 8, len(whole)):
            convert(whole[:cut])


class ImageTest(unittest.TestCase):
    def test_drawing_records(self):
        data = images.load(".sdw", builder.drawing(), b"").data
        pos, functions = 22 + 18, []
        while pos < len(data):
            words, function = struct.unpack_from("<IH", data, pos)
            functions.append(function)
            pos += 2 * words
        self.assertEqual(pos, len(data))
        self.assertEqual(functions[-1], 0)
        for function in (0x0325, 0x0324, 0x0521):  # polyline, polygon, text
            self.assertIn(function, functions)
        self.assertEqual(struct.unpack_from("<I", data, 22 + 6)[0] * 2, len(data) - 22)

    def test_damaged_drawing_falls_back_to_snapshot(self):
        snapshot = b"SS" + struct.pack("<HHHBB", 8, 1, 1, 1, 4) + bytes(8) + b"\xff\0\0\xff"
        for cut in range(len(builder.drawing()) - 1):
            picture = images.load(".sdw", builder.drawing()[:cut], snapshot)
            self.assertIn(picture.extension, ("png", "wmf"))
        picture = images.load(".sdw", b"junk", snapshot)
        self.assertEqual((picture.extension, picture.width, picture.height), ("png", 8, 1))

    def test_unknown_object(self):
        self.assertIsNone(images.load(".xyz", b"junk", b""))


class TexTest(unittest.TestCase):
    def test_simple_equations(self):
        self.assertEqual(tex.to_runs(r"$10^{-5}$m"),
                         [("1", None), ("0", None), ("-5", "superscript"), ("m", None)])
        flat = "".join(t for t, _ in tex.to_runs(r"$\frac{1.000\text{m}}{5.000}=\mu $"))
        self.assertEqual(flat, "1.000m/5.000=µ")

    def test_complex_equation_is_kept_as_source(self):
        self.assertIn(r"\underset", tex.to_runs(r"$\underset{a}{b}$")[0][0])

    def test_incomplete_equation(self):
        for source in ("$x^", r"\frac", "{{{", r"\text", ""):
            tex.to_runs(source)


class CommandLineTest(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "in" / "sub").mkdir(parents=True)
            (root / "in" / "A.SAM").write_bytes(builder.document("a\n"))
            (root / "in" / "sub" / "b.sam").write_bytes(builder.document("b\n"))
            (root / "in" / "bad.sam").write_bytes(b"nonsense")
            code, out, err = self.run_cli(root / "in", "-o", root / "out")
            self.assertEqual((code, out), (1, "2 converted, 0 skipped, 1 failed\n"))
            self.assertIn("not an Ami Pro document", err)
            found = sorted(p.relative_to(root / "out").as_posix()
                           for p in (root / "out").rglob("*") if p.is_file())
            self.assertEqual(found, ["A.docx", "sub/b.docx"])
            _, out, _ = self.run_cli(root / "in", "-o", root / "out")
            self.assertEqual(out, "0 converted, 2 skipped, 1 failed\n")


if __name__ == "__main__":
    unittest.main()
