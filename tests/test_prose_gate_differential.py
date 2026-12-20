"""Differential test of the Stop-hook prose gate (guard.py `prose_lint`) against the raw lint tools.

Invariant: for every reply in tests/fixtures/prose_gate_corpus/, if a raw tool blocks the raw reply text (slop-guard
below 80 for English, scan.py above 30 for Vietnamese), the gate, run as the real hook on a Stop event, blocks on
that same tool's hit too. The one exception is a reply whose text no longer trips the raw tool once what the gate
legitimately leaves out is stripped (fenced code, tables, headings, quotes, inline code, URLs, tags, list markers), or
that falls under min_words after that. The reference strip below is written on its own, simply, and does not call
guard.py's: sharing the stripping code would make the test agree with the gate by construction.

slop-guard's reference for a reply the manifest lists with "vi" is its lexical rules only (LEXICAL below, typed here
from slop-guard's packaged rule file, not taken from guard.py): the gate runs only those on the whole of a reply with Vietnamese,
because the structural rules block clean Vietnamese dev replies. An English reply, even one naming Vietnamese people, is
listed ["en"] and keeps the full default rules as its reference: the gate also runs them on its English paragraphs alone.

A tool applies only to the languages the manifest lists for a reply: the gate never routes text to a tool by design
(slop-guard scores a Vietnamese reply 6 and scan.py an English one 75, and kit:prose-lint says to pick the lint by
language), so a cross-language raw hit is not a gate failure. The reverse direction (the gate blocks, no raw tool
does) is printed, not asserted, except for a reply the manifest lists as Vietnamese only with no slop: the gate must
not block it (entries that list both languages are accepted false blocks, Vietnamese quoting English).

Needs `uvx` for the English cases; they skip with the reason when it is missing (CI runs `scripts/run_tests.py --strict`, which fails the run on that skip). Vietnamese cases need only Python.
The raw tools and the gate run for real on every run, nothing is cached. About 20 s warm, plus about 40 s for the names property below."""
from __future__ import annotations

# Rule (moved from the CLAUDE.md rules table, 2026-12-20):
# | The Stop prose gate agrees with the raw lint tools: for every reply in `tests/fixtures/prose_gate_corpus/`, if raw
# slop-guard (below 80, English) or raw scan.py (above 30, Vietnamese) blocks the reply, the real hook blocks on that
# tool too, unless the reply, stripped of fences, tables, headings, quotes, inline code, URLs, tags and list markers by
# a reference strip written in the test, no longer trips it; slop-guard's reference for a reply that lists Vietnamese is
# its lexical rules only, typed in the test; the reverse direction is printed, but asserted for a reply listed as
# Vietnamese only with no slop (the gate must not block it); English cases skip without `uvx`, with the reason |
# `tests/test_prose_gate_differential.py` (about 20 s warm, plus 40 s for the names property: the fewest Vietnamese
# names that put an English slop case over the gate's 3% test, woven into its first sentence, a closing list item and a
# closing paragraph, must not make the gate pass what raw full-rule slop-guard blocks, and at least 15 such variants
# must be ones the lexical rules pass, so removing the English-paragraph run fails it; a drift is kept as `KNOWN_DRIFT`,
# an expected failure naming it) |

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from git_env import scrubbed_env  # noqa: E402
GUARD = ROOT / "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"
SCAN = ROOT / "plugins/kit/skills/viet-nhu-nguoi/scripts/scan.py"
CORPUS = ROOT / "tests/fixtures/prose_gate_corpus"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))

SLOP_GUARD = "slop-guard==0.5.0"  # the version the gate runs
EN_MIN, VI_MAX, MIN_WORDS = 80, 30, 40  # the gate's defaults
MIN_ONLY_EN_RUN = 12  # variants only the gate's full-rule run on English paragraphs can catch: 5 corpus cases times 3 placements = 15 measured 2026-12-16; 12 loses one corpus case and keeps two placements of slack
BLOCKED = "failed on your last reply"  # the gate's stderr when a lint hit blocks the Stop
HIT = {"en": re.compile(r"\d+/100 \["), "vi": re.compile(r"Điểm \d+/100")}  # each tool's line in the gate's stderr

LEXICAL = [  # slop-guard 0.5.0 rules that match fixed words or phrases, as lines of its JSONL rule file
    '{"config": {"context_window_chars": 60, "penalty": -2}, "rule_type": "slop_guard.rules.word.slop_word.SlopWordRule"}',
    '{"config": {"context_window_chars": 60, "penalty": -3}, "rule_type": "slop_guard.rules.sentence.slop_phrase.SlopPhraseRule"}',
    '{"config": {"context_window_chars": 60, "sentence_opener_penalty": -2, "tone_penalty": -3}, "rule_type": "slop_guard.rules.sentence.tone_marker.ToneMarkerRule"}',
    '{"config": {"context_window_chars": 60, "penalty": -2}, "rule_type": "slop_guard.rules.sentence.weasel_phrase.WeaselPhraseRule"}',
    '{"config": {"context_window_chars": 60, "penalty": -10}, "rule_type": "slop_guard.rules.sentence.ai_disclosure.AIDisclosureRule"}',
    '{"config": {"context_window_chars": 60, "penalty": -5}, "rule_type": "slop_guard.rules.sentence.placeholder.PlaceholderRule"}',
]

KNOWN_DRIFT: dict[str, str] = {}  # cases where the invariant fails today: name -> the drift; the case stays so the fix turns it green


def reference_strip(text: str) -> str:
    """What a reader would call the free prose of a reply, by the simplest rules: no paragraph logic at all."""
    kept = []
    fenced = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or s.startswith(("|", "#", ">")):
            continue
        line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)
        line = re.sub(r"`[^`\n]*`", " ", line)
        line = re.sub(r"https?://\S+", " ", line)
        line = re.sub(r"<[^<>\n]+>", " ", line)
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip() + "\n"


def run_raw(tool: str, text: str, lexical: bool = False) -> tuple[int, str]:
    """The raw tool, as kit:prose-lint runs it, on `text` in a UTF-8 file; slop-guard with only the LEXICAL rules when
    `lexical`. (exit code, its output)."""
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "reply.txt"
        target.write_text(text, encoding="utf-8", newline="\n")
        if tool == "vi":
            args = [sys.executable, "-I", str(SCAN), "--max", str(VI_MAX), str(target)]
        else:
            rules = []
            if lexical:
                (Path(folder) / "rules.jsonl").write_text("\n".join(LEXICAL) + "\n", encoding="utf-8")
                rules = ["-c", str(Path(folder) / "rules.jsonl")]
            args = [shutil.which("uvx"), "--from", SLOP_GUARD, "sg", "-v", "-t", str(EN_MIN), *rules, str(target)]
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        done = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=300)
    output = done.stdout.decode("utf-8", errors="replace") + done.stderr.decode("utf-8", errors="replace")
    if done.returncode not in (0, 1):
        raise RuntimeError(f"raw {tool} tool failed with exit {done.returncode}: {output[:500]}")
    return done.returncode, output


class NeedsUvx(Exception):
    """The gate wants slop-guard for this reply (its own language guess) and uvx is not installed."""


def run_gate(project: Path, reply: str) -> tuple[int, str]:
    """`guard.py stop` on a Stop event carrying `reply`, the way Claude Code sends it. (exit code, stderr)."""
    event = {"cwd": str(project), "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": reply}
    env = {k: v for k, v in scrubbed_env().items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}  # the gate runs git
    done = subprocess.run([sys.executable, str(GUARD), "stop"], input=json.dumps(event, ensure_ascii=False).encode("utf-8"),
                          capture_output=True, env=env, timeout=300)
    err = done.stderr.decode("utf-8", errors="replace")
    if done.returncode == 0:
        return 0, err
    if done.returncode == 2 and BLOCKED in err:
        return 2, err
    if "uvx is not on PATH" in err:
        raise NeedsUvx("the gate ran slop-guard on this reply")
    raise RuntimeError(f"the gate failed instead of linting (exit {done.returncode}): {err[:500]}")


class ProseGateDifferentialTest(unittest.TestCase):
    results: dict[str, dict]
    have_uvx = bool(shutil.which("uvx"))
    exempt: list[tuple[str, str, str]] = []

    @classmethod
    def needs(cls, name: str) -> list[str]:
        return [t for t in ("vi", "en") if t in MANIFEST[name]["langs"] or t in MANIFEST[name]["slop"]]

    @classmethod
    def measure(cls, name: str) -> dict | None:
        wanted = cls.needs(name)
        if "en" in wanted and not cls.have_uvx:
            return None
        text = (CORPUS / name).read_text(encoding="utf-8")
        lexical = "vi" in MANIFEST[name]["langs"]
        raw = {tool: run_raw(tool, text, lexical and tool == "en")[0] == 1 for tool in ("vi", "en") if tool != "en" or cls.have_uvx}
        try:
            code, err = run_gate(cls.project, text)
        except NeedsUvx:
            return None
        return {"raw": raw, "gate": code == 2, "gate_err": err, "text": text}

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = Path(cls._tmp.name)
        (cls.project / ".claude").mkdir()
        (cls.project / ".claude/guardrails.json").write_text(
            json.dumps({"prose_lint": {"scan": str(SCAN), "timeout_s": 110}}), encoding="utf-8")
        with ThreadPoolExecutor(max_workers=4) as pool:
            cls.results = dict(zip(sorted(MANIFEST), pool.map(cls.measure, sorted(MANIFEST))))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()
        done = {n: r for n, r in cls.results.items() if r}
        extra = []
        cross = 0
        for name, r in sorted(done.items()):
            langs = MANIFEST[name]["langs"]
            for tool in ("vi", "en"):
                if r["raw"].get(tool) and tool not in langs:
                    cross += 1
                if HIT[tool].search(r["gate_err"]):  # the reverse direction: the gate's hit has no raw counterpart
                    if not r["raw"][tool]:
                        extra.append(f"  gate blocks on {tool}, the raw {tool} tool passes the raw text: {name}")
                    elif tool not in langs:
                        extra.append(f"  gate ran the {tool} tool on a reply the manifest lists as {'+'.join(langs)} only: {name}")
        extra += [f"  gate passes, raw {tool} blocks, exempt ({why}): {name}" for name, tool, why in sorted(cls.exempt)]
        extra.append(f"  {cross} raw hits from the other language's tool (slop-guard on Vietnamese, scan.py on English): by design, not gated")
        print(f"\nprose gate differential: {len(done)} of {len(cls.results)} replies measured"
              + ("" if cls.have_uvx else " (uvx missing: English replies skipped)"), file=sys.stderr)
        for line in extra:
            print(line, file=sys.stderr)

    def test_manifest_matches_the_files(self) -> None:
        self.assertEqual(sorted(p.name for p in CORPUS.glob("*.md")), sorted(MANIFEST),
                         "every corpus .md needs a manifest.json entry and the other way round")
        for name, entry in MANIFEST.items():
            self.assertTrue(set(entry["slop"]) <= set(entry["langs"]), name)
            self.assertNotIn(b"\r", (CORPUS / name).read_bytes(), f"{name} must use LF line endings")

    def test_corpus_has_both_directions(self) -> None:
        slop = [n for n, e in MANIFEST.items() if e["slop"]]
        clean = [n for n, e in MANIFEST.items() if not e["slop"]]
        self.assertGreaterEqual(len(slop), 20)
        self.assertGreaterEqual(len(clean), 20)
        for tool in ("en", "vi"):
            self.assertGreaterEqual(sum(tool in MANIFEST[n]["slop"] for n in slop), 10, tool)


def make_case(name: str):
    def case(self: ProseGateDifferentialTest) -> None:
        result = self.results[name]
        if result is None:
            self.skipTest(f"uvx is not installed, so slop-guard cannot run on {name}")
        entry = MANIFEST[name]
        if entry["langs"] == ["vi"] and not entry["slop"]:
            self.assertFalse(result["gate"], f"{name} is clean Vietnamese, but the gate blocks it:\n{result['gate_err']}")
        for tool in entry["slop"]:  # the corpus must not rot into all-clean
            self.assertTrue(result["raw"][tool], f"{name} is marked slop for {tool} but the raw {tool} tool passes it")
        for tool in entry["langs"]:
            if not result["raw"][tool]:
                continue
            if HIT[tool].search(result["gate_err"]) and result["gate"]:
                continue
            stripped = reference_strip(result["text"])
            if len(re.findall(r"\w+", stripped)) < MIN_WORDS:
                self.exempt.append((name, tool, "under min_words after the strip"))
                continue  # the gate rightly lets it pass
            if not run_raw(tool, stripped, tool == "en" and "vi" in entry["langs"])[0] == 1:
                self.exempt.append((name, tool, "the stripped text passes the raw tool"))
                continue  # the slop sat in what the gate strips
            self.fail(f"{name}: the raw {tool} tool blocks the reply and its stripped text, but the gate "
                      f"{'blocks only on another tool' if result['gate'] else 'passes it'}")
    case.__name__ = "test_" + re.sub(r"\W", "_", name[:-3])
    return unittest.expectedFailure(case) if name in KNOWN_DRIFT else case


for _name in sorted(MANIFEST):
    _case = make_case(_name)
    setattr(ProseGateDifferentialTest, _case.__name__, _case)


NAMES = ["Nguyễn Đức", "Trần Hương", "Phạm Việt", "Lê Minh", "Võ Thảo", "Đặng Quang"]
VIETNAMESE_LETTERS = set("ăâđêôơưạảãấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ")  # Vietnamese-only letters, lower case
PLAIN_LINE = re.compile(r"^(?![\s|#>`~]|[-*+]\s|\d+[.)]\s).*?[.!?](?=\s|$)")  # a prose line, up to its first sentence end


def has_vietnamese(text: str, percent: int = 3) -> bool:
    """The gate's test for a reply with Vietnamese, written again: 3% of the letters are Vietnamese-only."""
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and sum(ch.lower() in VIETNAMESE_LETTERS for ch in letters) * 100 >= len(letters) * percent


def names_list(count: int) -> str:
    names = [NAMES[i % len(NAMES)] for i in range(count)]
    return names[0] if count == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def with_names(text: str, count: int, where: str) -> str | None:
    """`text` with `count` Vietnamese names added: where "sentence", ", with A, B and C" before the full stop of the first
    plain prose line (None when no line qualifies); where "item", a closing list item "- Reviewed by A, B and C"; where "paragraph", a closing paragraph "Thanks to A, B and C."."""
    if where == "paragraph":
        return text.rstrip("\n") + f"\n\nThanks to {names_list(count)}.\n"
    if where == "item":
        return text.rstrip("\n") + f"\n- Reviewed by {names_list(count)}\n"
    lines = text.split("\n")
    for i, line in enumerate(lines):
        found = PLAIN_LINE.match(line)
        if found:
            lines[i] = line[:found.end() - 1] + f", with {names_list(count)}" + line[found.end() - 1:]
            return "\n".join(lines)
    return None


def weave_until_vietnamese(text: str, where: str) -> str | None:
    """The variant of `text` with the fewest names (one more at a time, up to 60) that has Vietnamese by the gate's test on
    what it keeps, so the English paragraphs stay English and only the gate's full-rule run on them can see structure."""
    for count in range(1, 61):
        woven = with_names(text, count, where)
        if woven is None:
            return None
        if has_vietnamese(reference_strip(woven), 4):  # over the gate's 3%, so its own stripping cannot land under it
            return woven
    return None


class VariantResult(NamedTuple):
    lexical_blocks: bool  # slop-guard's lexical rules alone block the stripped text: the gate's whole-reply run catches it
    full_blocks: bool  # all of slop-guard's rules block the text and its stripped form
    gate_blocks: bool  # on slop-guard's hit: scan.py also blocks an English reply, which says nothing about slop-guard
    gate_err: str


class VietnameseNamesInEnglishSlopTest(unittest.TestCase):
    """Property: Vietnamese names must not switch slop-guard's structural rules off for an English reply. Every English
    corpus case (manifest langs ["en"], slop ["en"]) gets the fewest names that put the reply over the gate's 3% test,
    woven into its first sentence, added as a closing list item and added as a closing paragraph (for a list-only reply the first has no place).
    Wherever the raw full-rule slop-guard blocks the variant and its stripped form (at least min_words), the gate must
    block it. Variants that have Vietnamese, pass the lexical rules and fail the full ones can only be caught by the
    gate's full-rule run on its English paragraphs: MIN_ONLY_EN_RUN of them must exist, so removing that run turns
    this class red. The gate runs once per variant, four slop-guard runs on four threads; about 35 s warm (measured)."""
    results: dict[tuple[str, str], VariantResult | None]
    cases = [n for n, e in sorted(MANIFEST.items()) if e["langs"] == ["en"] and e["slop"] == ["en"]]

    @classmethod
    def measure(cls, key: tuple[str, str]) -> VariantResult | None:
        name, where = key
        text = weave_until_vietnamese((CORPUS / name).read_text(encoding="utf-8"), where)
        if text is None:
            return None
        stripped = reference_strip(text)
        if len(re.findall(r"\w+", stripped)) < MIN_WORDS:
            return None
        full = run_raw("en", text)[0] == 1 and run_raw("en", stripped)[0] == 1  # else the names moved the verdict, or the slop sat in what the gate strips
        lexical = run_raw("en", stripped, lexical=True)[0] == 1
        code, err = run_gate(cls.project, text)
        return VariantResult(lexical, full, code == 2 and bool(HIT["en"].search(err)), err)

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("uvx"):
            raise unittest.SkipTest("uvx is not installed, so slop-guard cannot run")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = Path(cls._tmp.name)
        (cls.project / ".claude").mkdir()
        (cls.project / ".claude/guardrails.json").write_text(
            json.dumps({"prose_lint": {"scan": str(SCAN), "timeout_s": 110}}), encoding="utf-8")
        keys = [(n, w) for n in cls.cases for w in ("sentence", "item", "paragraph")]
        with ThreadPoolExecutor(max_workers=4) as pool:
            cls.results = dict(zip(keys, pool.map(cls.measure, keys)))

    @classmethod
    def only_en_run(cls) -> list[tuple[str, str]]:
        return [k for k, r in cls.results.items() if r and r.full_blocks and not r.lexical_blocks]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()
        built = [r for r in cls.results.values() if r]
        print(f"\nvietnamese names in English slop: {len(built)} of {len(cls.results)} variants built, "
              f"{sum(r.full_blocks for r in built)} blocked by the raw full rules, "
              f"{len(cls.only_en_run())} blocked by them and not by the lexical rules (only the English-paragraph run catches these)",
              file=sys.stderr)

    def test_the_corpus_has_english_cases(self) -> None:
        self.assertGreaterEqual(len(self.cases), 25)

    def test_enough_variants_only_the_english_paragraph_run_can_catch(self) -> None:
        self.assertGreaterEqual(len(self.only_en_run()), MIN_ONLY_EN_RUN)


def make_names_case(name: str):
    def case(self: VietnameseNamesInEnglishSlopTest) -> None:
        for where in ("sentence", "item", "paragraph"):
            result = self.results[(name, where)]
            if result is not None and result.full_blocks:
                with self.subTest(name=name, names_in=where):
                    self.assertTrue(
                        result.gate_blocks, f"{name} with names in a {where}: raw slop-guard blocks it, the gate passes it")
    case.__name__ = "test_names_" + re.sub(r"\W", "_", name[:-3])
    return case


for _name in VietnameseNamesInEnglishSlopTest.cases:
    _case = make_names_case(_name)
    setattr(VietnameseNamesInEnglishSlopTest, _case.__name__, _case)

if __name__ == "__main__":
    unittest.main()
