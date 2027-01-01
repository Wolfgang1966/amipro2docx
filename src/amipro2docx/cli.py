"""Command line interface."""

import argparse
import datetime
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .document import ENGLISH, GERMAN, Document
from .writer import Writer


LANGUAGES = {"auto": None, "de": GERMAN, "en": ENGLISH}


def convert(source, target, language=None):
    """Convert one file and return a list of warnings."""
    source, target = Path(source), Path(target)
    modified = datetime.datetime.fromtimestamp(source.stat().st_mtime, datetime.timezone.utc)
    document = Document(source.read_bytes(), modified, language)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Write to a temporary file first so that an error never leaves half a file.
    handle, temporary = tempfile.mkstemp(suffix=".tmp", dir=target.parent)
    os.close(handle)
    try:
        Writer(document).save(temporary)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return document.warnings


def find_jobs(inputs, output):
    """Yield ``(source, target)``; folders keep their structure."""
    for item in map(Path, inputs):
        if item.is_dir():
            base = output or item
            for source in sorted(item.rglob("*")):
                if source.is_file() and source.suffix.lower() == ".sam":
                    yield source, (base / source.relative_to(item)).with_suffix(".docx")
        else:
            yield item, ((output or item.parent) / item.name).with_suffix(".docx")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="amipro2docx", description="Convert Lotus Ami Pro documents (.sam) to Word (.docx).")
    parser.add_argument("input", nargs="+", help=".sam file, or folder to search recursively")
    parser.add_argument("-o", "--output", type=Path, metavar="DIR",
                        help="output folder (default: next to each source file)")
    parser.add_argument("-l", "--language", choices=sorted(LANGUAGES), default="auto",
                        help="language for dates and spell checking (default: from the file)")
    parser.add_argument("-f", "--force", action="store_true", help="overwrite existing files")
    parser.add_argument("-q", "--quiet", action="store_true", help="do not print warnings")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    args = parser.parse_args(argv)

    done = failed = skipped = 0
    written = set()
    for source, target in find_jobs(args.input, args.output):
        if target in written or (target.exists() and not args.force):
            print("%s: skipped, %s exists" % (source, target), file=sys.stderr)
            skipped += 1
            continue
        try:
            warnings = convert(source, target, LANGUAGES[args.language])
        except Exception as error:  # one bad file must not stop a whole archive
            print("%s: failed: %s" % (source, error or type(error).__name__), file=sys.stderr)
            failed += 1
            continue
        done += 1
        written.add(target)
        if not args.quiet:
            for warning in warnings:
                print("%s: warning: %s" % (source, warning), file=sys.stderr)
    print("%d converted, %d skipped, %d failed" % (done, skipped, failed))
    return 1 if failed or not (done or skipped) else 0
