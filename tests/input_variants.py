"""Sibling forms of a text line and of a text file, for tests of a parser that must "read it exactly like the canonical form
or refuse, never a different verdict".

Why: a fix that covers the reported input form and misses its siblings came back again and again in review_ledger.py
(kit:orchestrate). ledger-bullet-silent: fixed for `finding` and `status` lines, missed `round:` and `not-run:` lines
(801be4f), then missed a no-break space and the other Unicode spaces (2128732). ledger-other-loop-error: fixed for
malformed records, missed undecodable ones (801be4f), then UTF-16 (2128732). Each fix was tested with the one input the
reviewer had sent.

    line_variants(line)   -> (label, variant line): every `str.isspace()` code point before the list marker, between the
                             marker and the keyword and before the colon or in place of the first space; each list, quote
                             and task-box marker and look-alike markers (`*`, `+`, `1.`, `1)`, `>`, `- [x]`, a bullet
                             character, a heading, bold, no space after the dash); the keyword in lower, upper and title case
    file_variants(text)   -> (label, bytes, readable): the text as UTF-8 (with and without BOM), CRLF, CR, every other line break of str.splitlines(), UTF-16 and UTF-32
                             (both byte orders, with and without BOM), Latin-1, with a NUL byte inserted. `readable` is True
                             for the forms a UTF-8 text reader must read like the plain one (UTF-8, BOM, CRLF); the rest
                             must be refused. Give text with one non-ASCII character, else Latin-1 is the same bytes.
    assert_same_or_refused(test, run, canonical, variants) -> the number of variants checked

`run(lines) -> (exit code, stdout)` takes the lines of the record. The rule: for every variant the result is the canonical
result, or the refusal exit code (default 2). A variant read as something else, or silently dropped, fails the test with the
variant shown (repr, with the code point of a space), so the failure names the form to handle. Stdlib only."""
from __future__ import annotations

import re
import sys
from typing import Callable, Iterable, Iterator

# every str.isspace() code point except the line feed, which ends the line instead of sitting in it
SPACES = [chr(c) for c in range(sys.maxunicode + 1) if chr(c).isspace() and chr(c) != "\n"]
MARKERS = ("", "- ", "* ", "+ ", "1. ", "12) ", "> ", ">", "> - ", "- [ ] ", "- [x] ", "* [X] ", "[x] ", "> 1. [x] ", "\t- ",
           "\u2022 ", "## ", "**", "-", "--- ")
# every str.splitlines() boundary but \n and \r (cr only has its own variant above)
LINE_BREAKS = {"VT": "\x0b", "FF": "\x0c", "FS": "\x1c", "GS": "\x1d", "RS": "\x1e", "NEL": "\x85", "LS": "\u2028",
               "PS": "\u2029"}
CASES = {"lower": str.lower, "upper": str.upper, "title": str.capitalize}
_KEYWORD = re.compile(r"^([A-Za-z-]+)(:?)(.*)$", re.DOTALL)


def line_variants(line: str) -> Iterator[tuple[str, str]]:
    keyword, colon, rest = _KEYWORD.match(line).groups()  # `round: 1` -> round, ":", " 1"; `finding k | ...` -> finding, "", " k | ..."
    for marker in MARKERS:
        yield f"marker {marker!r}", marker + line
    for name, fold in CASES.items():
        yield f"{name} case", fold(keyword) + colon + rest
        yield f"{name} case after a bullet", "- " + fold(keyword) + colon + rest
    for space in SPACES:
        code = f"U+{ord(space):04X}"
        yield f"{code} before the marker", space + "- " + line
        yield f"{code} before the keyword", space + line
        yield f"{code} between the marker and the keyword", "-" + space + line
        yield f"{code} between a numbered marker and the keyword", "1." + space + line
        yield f"{code} before the colon or the first separator", keyword + space + colon + rest
        yield f"{code} in place of the first space", keyword + colon + space + rest.lstrip(" ") if colon else keyword + space + rest.lstrip(" ")
        yield f"{code} after the colon", keyword + colon + rest + space


def file_variants(text: str) -> Iterator[tuple[str, bytes, bool]]:
    data = text.encode("utf-8")
    yield "utf-8", data, True
    yield "utf-8 with BOM", b"\xef\xbb\xbf" + data, True
    yield "crlf", text.replace("\n", "\r\n").encode("utf-8"), True
    yield "no final newline", data.rstrip(b"\n"), True
    yield "cr only", text.replace("\n", "\r").encode("utf-8"), False
    for name, separator in LINE_BREAKS.items():  # every other str.splitlines() boundary: an editor may show a line break
        yield f"{name} line ends", text.replace("\n", separator).encode("utf-8"), False
    for name in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        yield f"{name} without BOM", text.encode(name), False
    yield "utf-16 with BOM (little endian)", b"\xff\xfe" + text.encode("utf-16-le"), False
    yield "utf-16 with BOM (big endian)", b"\xfe\xff" + text.encode("utf-16-be"), False
    yield "utf-32 with BOM (little endian)", b"\xff\xfe\x00\x00" + text.encode("utf-32-le"), False
    yield "utf-32 with BOM (big endian)", b"\x00\x00\xfe\xff" + text.encode("utf-32-be"), False
    yield "latin-1", text.encode("latin-1", "replace"), False
    yield "NUL byte at the start", b"\x00" + data, False
    yield "NUL byte in the middle", data[: len(data) // 2] + b"\x00" + data[len(data) // 2:], False
    yield "NUL byte at the end", data + b"\x00", False


def assert_same_or_refused(test, run: Callable[[list[str]], tuple[int, str]], canonical: list[str],
                           variants: Iterable[tuple[str, int, list[str]]], refused: int = 2) -> int:
    """variants: (label, index of the canonical line to replace, replacement lines)... see `variant_records`."""
    base = run(canonical)
    count = 0
    for label, index, lines in variants:
        record = list(canonical)
        record[index:index + 1] = lines
        verdict = run(record)
        count += 1
        if verdict[0] != refused and verdict != base:
            test.fail(f"read as something else, not refused (exit {refused}): {label}: {lines!r}\n"
                      f"canonical result {base!r}\nvariant result   {verdict!r}")
    return count


def variant_records(canonical: list[str]) -> Iterator[tuple[str, int, list[str]]]:
    """Every line of the record in every line form: (label, index, [variant line])."""
    for index, line in enumerate(canonical):
        for label, variant in line_variants(line):
            yield f"line {index} ({line!r}) with {label}", index, [variant]
