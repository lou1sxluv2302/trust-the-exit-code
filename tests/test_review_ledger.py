"""review_ledger.py (kit:orchestrate) run as a real process on records in a throwaway git repository."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402
import input_variants  # noqa: E402

SCRIPT = Path(os.environ.get("KIT_LEDGER_PATH") or Path(__file__).resolve().parents[1] / "plugins" / "kit" / "skills" / "orchestrate" / "review_ledger.py")

# every way a ledger line may be dressed: leading whitespace, blockquote marks, list markers, task boxes
PREFIXES = ("", "  ", "- ", "* ", "+ ", "1. ", "12) ", "> ", ">", "> - ", "- [ ] ", "- [x] ", "* [X] ", "[x] ", "> 1. [x] ", "\t- ")
CASES = {"lower": str.lower, "upper": str.upper, "title": str.capitalize}
# File forms the rule "read like the plain file or exit 2" does not hold for yet, found by tests/input_variants.py on
# 2026-12-21 and left alone on purpose (the lines are split at \n only, an owner decision): a record whose lines end in a bare
# CR is one line, its `loop:` value is the whole file, so it is a record of another loop and is skipped, and the verdict
# is computed from the other records (exit 0 "continue"). Empty: nothing open. Needs the owner's decision.
OPEN_FILE_GAPS = {"cr only"}


class LedgerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        git_env.run_git("init", "-q", cwd=self.repo, check=True, capture_output=True)
        self.reviews = self.repo / ".git" / "kit-reviews"
        self.reviews.mkdir()

    def record(self, name: str, *lines: str, loop: str | None = "t") -> None:
        head = [f"loop: {loop}"] if loop else []
        (self.reviews / f"{name}.md").write_text("\n".join(head + list(lines)) + "\n", encoding="utf-8")

    def run_script(self, *args: str, loop: str | None = "t") -> subprocess.CompletedProcess:
        """Reads loop `t` unless the arguments name a loop or `loop=None`."""
        if loop and "--loop" not in args:
            args = ("--loop", loop, *args)
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True, encoding="utf-8")

    def test_new_findings_continue(self) -> None:
        self.record("a1", "# review", "round: 1", "finding gate:parse | major | open | cmd output")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("gate:parse: round 1: major open", done.stdout)
        self.assertIn("continue: 1 rounds", done.stdout)
        self.assertNotIn("reopened-settled", done.stdout)
        self.assertNotIn("fix-failed", done.stdout)

    def test_settled_finding_raised_again_is_flagged(self) -> None:
        self.record("a1", "round: 1", "finding gate:parse | major | settled-accepted | owner accepted")
        self.record("a2", "round: 2", "finding gate:parse | major | settled-accepted | raised again")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("reopened-settled: gate:parse raised again in round 2", done.stdout)
        self.assertNotIn("fix-failed", done.stdout)
        self.assertIn("round 2: clean", done.stdout)

    def test_contested_finding_raised_again_is_flagged(self) -> None:
        self.record("a1", "round: 1", "finding k1 | minor | settled-contested | file.py:3")
        self.record("a2", "round: 2", "finding k1 | minor | open | again")
        self.assertIn("reopened-settled: k1", self.run_script().stdout)

    def test_fixed_finding_raised_again_means_the_fix_failed(self) -> None:
        self.record("a1", "round: 1", "finding k1 | blocker | open | e", "status k1 | fixed | commit abc")
        self.record("a2", "round: 2", "finding k1 | blocker | open | same scope")
        done = self.run_script()
        self.assertIn("fix-failed: k1 raised again in round 2", done.stdout)
        self.assertNotIn("reopened-settled", done.stdout)
        self.assertIn("round 2: not clean", done.stdout)

    def test_cap_reached_exits_1_and_the_cap_can_be_changed(self) -> None:
        for n in range(1, 6):
            self.record(f"r{n}", f"round: {n}", f"finding k{n} | major | open | e")
        done = self.run_script()
        self.assertEqual(1, done.returncode, done.stdout)
        self.assertIn("cap reached: 5 rounds", done.stdout)
        self.assertEqual(0, self.run_script("--cap", "6").returncode)

    def test_two_clean_rounds_converge_and_a_reviewer_not_run_is_not_clean(self) -> None:
        self.record("r1", "round: 1", "finding k1 | minor | open | e")
        self.record("r2", "round: 2")
        done = self.run_script()
        self.assertIn("converged", done.stdout)
        self.record("r2", "round: 2", "not-run: adversarial-reviewer")
        done = self.run_script()
        self.assertNotIn("converged", done.stdout)
        self.assertIn("round 2: not clean (not run: adversarial-reviewer)", done.stdout)

    def test_unreadable_records_exit_2(self) -> None:
        cases = {
            "finding without round": ["finding k | major | open | e"],
            "bad status": ["round: 1", "finding k | major | done | e"],
            "missing field": ["round: 1", "finding k | major"],
            "round number twice": ["round: 1", "round: 1"],
            "pipes but malformed": ["round: 1", "finding k | major | open"],
            "pipe form before the first round": ["finding k | major | open | e", "round: 1"],
            "gap": ["round: 1", "round: 3"],
            "status for a key never raised": ["round: 1", "status k | fixed | e"],
            "status raised only in a later round": ["round: 1", "status k | fixed | e", "round: 2", "finding k | major | open | e"],
            "status line before the first round": ["status k | fixed | e", "round: 1"],
            "status malformed": ["round: 1", "finding k | major | open | e", "status k | fixed"],
            "status with an unknown status": ["round: 1", "finding k | major | open | e", "status k | done | e"],
            "fixed as the status of a raise": ["round: 1", "finding k | major | fixed | e"],
        }
        for label, lines in cases.items():
            with self.subTest(label):
                self.record("bad", *lines)
                done = self.run_script()
                self.assertEqual(2, done.returncode, done.stdout)
                self.assertIn("could not read", done.stderr)
        (self.reviews / "bad.md").write_bytes(b"\xff\xfe\x00bad")
        self.assertEqual(2, self.run_script().returncode)
        (self.reviews / "bad.md").unlink()
        self.assertEqual(2, self.run_script().returncode)  # no round at all

    def test_named_records_are_read_instead_of_the_folder(self) -> None:
        self.record("a1", "round: 1", "finding k | major | open | e")
        other = self.repo / "other.md"
        other.write_text("loop: t\nround: 1\nfinding z | nit | open | e\n", encoding="utf-8")
        done = self.run_script(str(other))
        self.assertIn("z: round 1", done.stdout)
        self.assertNotIn("k:", done.stdout)

    def test_outside_a_repository_without_dir_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, str(SCRIPT)], cwd=folder, capture_output=True, text=True)
            self.assertEqual(2, done.returncode)

    def test_loops_do_not_mix(self) -> None:
        self.record("a1", "round: 1", "finding k | major | open | e", loop="one")
        self.record("a2", "round: 1", "finding z | nit | open | e", loop="two")
        done = self.run_script("--loop", "two")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("z: round 1", done.stdout)
        self.assertNotIn("k:", done.stdout)
        self.assertEqual(2, self.run_script("--loop", "three").returncode)

    def test_no_loop_argument_lists_the_loops(self) -> None:
        self.record("a1", "round: 1", loop="one")
        self.record("a2", "round: 1", "round: 2", loop="two")
        done = self.run_script("--dir", str(self.reviews), loop=None)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("loop one: 1 rounds", done.stdout)
        self.assertIn("loop two: 2 rounds", done.stdout)
        self.reviews.joinpath("a1.md").unlink()
        self.reviews.joinpath("a2.md").unlink()
        self.assertEqual(2, self.run_script("--dir", str(self.reviews), loop=None).returncode)

    def test_ledger_record_without_loop_line_exits_2_naming_the_file_when_no_loop_is_named(self) -> None:
        self.record("noloop", "round: 1", loop=None)
        done = self.run_script("--dir", str(self.reviews), loop=None)
        self.assertEqual(2, done.returncode, done.stdout)
        self.assertIn("noloop.md", done.stderr)

    def test_with_loop_a_record_without_a_loop_line_exits_2_naming_it(self) -> None:
        # Fails closed: the record could be the named loop's last round, so skipping it could turn a blocker into
        # "converged" (owner decision 2026-12-21: narrow the ledger so nothing is skipped silently).
        self.record("noloop", "round: 1", "finding k | blocker | open | e", loop=None)
        self.record("mine", "round: 1", "finding z | nit | open | e")
        done = self.run_script("--loop", "t")
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn("noloop.md", done.stdout + done.stderr)

    def test_a_broken_record_of_another_loop_does_not_change_the_exit_code(self) -> None:
        self.record("mine", "round: 1", "finding z | nit | open | e")
        self.record("gap", "round: 1", "round: 3", loop="other")
        self.record("bad", "round: 1", "finding k | nosuch | open | e", loop="other2")
        done = self.run_script("--loop", "t")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("skipped 2 records of other loops", done.stderr)
        self.assertEqual(2, self.run_script("--loop", "other").returncode)  # its own loop is still validated
        self.assertEqual(2, self.run_script("--dir", str(self.reviews), loop=None).returncode)

    def test_bulleted_numbered_and_capitalised_ledger_lines_are_read(self) -> None:
        for form in ("- finding k | blocker | open | e", "* finding k | blocker | open | e", "+ finding k | blocker | open | e",
                     "1. finding k | blocker | open | e", "  Finding k | blocker | open | e", "FINDING k | blocker | open | e",
                     "- Finding k | blocker | open | e"):
            self.record("a", "round: 1", form)
            done = self.run_script()
            self.assertIn("k: round 1: blocker open", done.stdout, form)
            self.assertIn("round 1: not clean", done.stdout, form)
        self.record("a", "round: 1", "finding k | major | open | e", "round: 2", "- status k | fixed | c",
                    "2. Status j | open | c")
        done = self.run_script()
        self.assertEqual(2, done.returncode)  # j was never raised: the numbered, capitalised status line was read
        self.assertIn("'j'", done.stderr)
        self.record("a", "round: 1", "finding k | major | open | e", "round: 2", "* Status k | fixed | c")
        self.assertIn("round 2: status fixed", self.run_script().stdout)

    def test_a_malformed_bulleted_ledger_line_is_exit_2_and_prose_stays_free_text(self) -> None:
        self.record("a", "round: 1", "- finding k | huge | open | e")
        done = self.run_script()
        self.assertEqual(2, done.returncode, done.stdout)
        self.assertIn("- finding k | huge | open | e", done.stderr)
        self.record("a", "round: 1", "- status k | nosuch | e")
        self.assertEqual(2, self.run_script().returncode)
        self.record("a", "round: 1", "- finding the cause took two runs", "Status of the loop is fine")
        self.assertEqual(0, self.run_script().returncode)

    def test_every_line_kind_is_read_in_every_prefix_form_and_case(self) -> None:
        for case, fold in CASES.items():  # one record per case: prefix number i is round i + 1 with its own key
            with self.subTest(case=case):
                lines = []
                for i, prefix in enumerate(PREFIXES):
                    def dress(keyword: str, rest: str) -> str:
                        return prefix + fold(keyword) + rest
                    lines += [dress("loop:", " t"), dress("round:", f" {i + 1}"), dress("finding", f" k{i} | blocker | open | e"),
                              dress("not-run:", f" rev{i}"), dress("status", f" k{i} | fixed | c")]
                self.record("a", *lines, loop=None)
                done = self.run_script("--cap", "99")
                self.assertEqual(0, done.returncode, done.stderr)
                for i, prefix in enumerate(PREFIXES):
                    self.assertIn(f"k{i}: round {i + 1}: blocker open; round {i + 1}: status fixed", done.stdout, repr(prefix))
                    self.assertIn(f"round {i + 1}: not clean (not run: rev{i})", done.stdout, repr(prefix))
                self.assertIn(f"{len(PREFIXES)} rounds", done.stdout)

    def test_a_malformed_line_of_any_kind_in_any_prefix_form_is_exit_2(self) -> None:
        cases = {
            "round": ("{p}round: x",), "round zero": ("{p}ROUND: 0",),
            "finding": ("round: 1", "{p}finding k | huge | open | e"),
            "status": ("round: 1", "{p}Status k | nosuch | e"),
            "not-run before round": ("{p}not-run: x",),
            "finding before round": ("{p}finding k | nit | open | e",),
            "second loop": ("{p}Loop: other", "round: 1"),
        }
        for prefix in ("", "- ", "> - [x] ", "1) ", "* [X] "):
            for label, lines in cases.items():
                with self.subTest(prefix=prefix, case=label):
                    self.record("a", *(line.format(p=prefix) for line in lines))
                    done = self.run_script()
                    self.assertEqual(2, done.returncode, done.stdout)
                    self.assertIn("could not read", done.stderr)

    def test_prose_that_only_looks_like_a_keyword_stays_free_text(self) -> None:
        self.record("a", "round: 1", "- Round up the usual suspects", "Loop through the files again", "> not-run is a keyword",
                    "* Status quo is fine", "- [x] finding the cause took two runs", "1. status of the loop is fine",
                    "finding k | nit | open | e")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("k: round 1: nit open", done.stdout)
        self.assertIn("continue: 1 rounds", done.stdout)

    def test_a_bulleted_loop_line_selects_the_record(self) -> None:
        (self.reviews / "a.md").write_text("- Loop: mine\n- Round: 1\n- [x] finding k | nit | open | e\n", encoding="utf-8")
        (self.reviews / "b.md").write_text("* loop: other\n* round: 1\n* finding z | blocker | open | e\n", encoding="utf-8")
        done = self.run_script("--loop", "mine")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("k: round 1: nit open", done.stdout)
        self.assertIn("skipped 1 record of other loops", done.stderr)
        self.assertEqual(0, self.run_script(loop=None, *("--dir", str(self.reviews))).returncode)

    def test_no_record_is_skipped_for_its_encoding_whatever_its_loop(self) -> None:
        """Owner decision 2026-12-21: bytes that are not UTF-8 text are exit 2 for every record, named loop or not."""
        self.record("mine", "round: 1", "finding z | nit | open | e")
        samples = {
            "latin-1": b"loop: x\nround: 1\nfinding k | nit | open | caf\xe9\n",
            "ff fe garbage": b"\xef\xbb\xbf- Loop: y\n\xff\xfe\x00\n",
            "no loop line": b"round: 2\nfinding k | nit | open | caf\xe9\n",
        }
        for label, data in samples.items():
            with self.subTest(label):
                (self.reviews / "bad.md").write_bytes(data)
                for args in (("--loop", "t"), ("--dir", str(self.reviews))):
                    done = self.run_script(*args, loop=None)
                    self.assertEqual(2, done.returncode, (args, done.stdout))
                    self.assertIn("bad.md", done.stderr)

    def test_a_utf8_bom_record_is_still_read(self) -> None:
        (self.reviews / "bom.md").write_bytes(b"\xef\xbb\xbf" + b"loop: t\nround: 1\n")
        self.assertEqual(0, self.run_script().returncode)

    def test_ambiguous_ledger_lines_are_exit_2_not_free_text(self) -> None:
        cases = {
            "bullet char": "\u2022 round: 6", "heading": "## Round: 6", "bold": "**round:** 2",
            "no space after marker": "-round: 2", "bullet finding": "\u2022 finding k | blocker | open | e",
            "heading status": "## status k | fixed | e", "fullwidth colon": "round\uff1a 2",
            "prose with a colon": "the round: was long", "prose with a loop colon": "status of the loop: fine",
            "keyword alone": "round", "finding alone": "- finding",
            "fenced": None,
        }
        for label, line in cases.items():
            with self.subTest(label):
                lines = ["round: 1", "```", "round: 2", "```"] if line is None else ["round: 1", line]
                self.record("a", *lines)
                done = self.run_script()
                self.assertEqual(2, done.returncode, done.stdout)
                self.assertIn("could not read", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
        self.record("a", "round: 1", "~~~", "- finding k | nit | open | e", "~~~")
        self.assertEqual(2, self.run_script().returncode)
        self.record("a", "round: 1", "```text", "loop: t")  # a fence that is never closed
        self.assertEqual(2, self.run_script().returncode)

    def test_an_ambiguous_line_in_a_record_of_another_loop_is_still_exit_2(self) -> None:
        self.record("mine", "round: 1")
        self.record("other", "round: 1", "\u2022 round: 2", loop="other")
        self.record("other2", "\u2022 loop: t", "round: 2", loop=None)
        self.assertEqual(2, self.run_script().returncode)

    def test_prose_that_names_the_words_without_a_colon_or_pipe_stays_free_text(self) -> None:
        self.record("a", "round: 1", "The loop ended and the next round starts; not-run reviewers are listed below",
                    "- finding the cause took two runs", "Status quo", "```", "plain code", "```")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)

    def in_process(self):
        """run(lines) -> (exit code, stdout) of `review_ledger.run` on a record made of those lines (UTF-8, LF)."""
        spec = importlib.util.spec_from_file_location("review_ledger_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        def run(lines: list[str]) -> tuple[int, str]:
            path = self.repo / "matrix.md"
            path.write_bytes("\n".join(lines).encode("utf-8"))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = module.run(["--loop", "t", str(path)])
            return code, out.getvalue()
        return run

    def test_every_line_variant_reads_like_the_canonical_form_or_exits_2(self) -> None:
        """tests/input_variants.py, in-process (about 1400 variants): each ledger line kind with every Unicode space before
        the marker, after it and before the colon, every list, quote and task-box marker and each keyword case gives the
        canonical record's output or exit 2, never a silently dropped or differently read line (801be4f, 2128732)."""
        run = self.in_process()
        canonical = ["loop: t", "round: 1", "finding k | blocker | open | e", "not-run: rev", "status k | fixed | c", "round: 2"]
        base_code, base_out = run(canonical)
        self.assertEqual(0, base_code)
        self.assertIn("round 1: not clean (not run: rev)", base_out)
        self.assertIn("k: round 1: blocker open; round 1: status fixed", base_out)
        self.assertIn("round 2: clean", base_out)
        checked = input_variants.assert_same_or_refused(self, run, canonical, input_variants.variant_records(canonical))
        self.assertGreater(checked, 1000)

    def test_every_file_variant_reads_like_the_canonical_file_or_exits_2(self) -> None:
        """The same record as UTF-8, with a BOM, CRLF, UTF-16 and UTF-32, Latin-1, with a NUL byte (801be4f, 2128732): the
        forms a UTF-8 reader reads are read like the plain file, every other is exit 2 naming the file, in a record of
        the named loop and of another."""
        text = "loop: {}\nround: 2\nfinding k | blocker | open | caf\u00e9\nnot-run: rev\nround: 3\n"
        self.record("mine", "round: 1", "finding z | nit | open | e")
        (self.reviews / "enc.md").write_bytes(text.format("t").encode("utf-8"))
        canonical = self.run_script()
        self.assertEqual(0, canonical.returncode, canonical.stderr)
        for loop in ("t", "other"):
            for label, data, readable in input_variants.file_variants(text.format(loop)):
                if label in OPEN_FILE_GAPS:
                    continue
                for args in (("--loop", "t"), ("--dir", str(self.reviews))):
                    with self.subTest(label, loop=loop, args=args[0]):
                        (self.reviews / "enc.md").write_bytes(data)
                        done = self.run_script(*args, loop=None)
                        self.assertNotIn("Traceback", done.stderr)
                        if readable and loop == "t" and args[0] == "--loop":
                            self.assertEqual((canonical.returncode, canonical.stdout), (done.returncode, done.stdout), done.stderr)
                        elif not readable:
                            self.assertEqual(2, done.returncode, (done.stdout, done.stderr))
                            self.assertIn("enc.md", done.stderr)

    def test_round_value_must_be_ascii_digits_from_1(self) -> None:
        for value in ("\u00b2", "\u0660\u0661", "0", "00", "-1", "1.5", "\uff11"):
            self.record("a", f"round: {value}")
            done = self.run_script()
            self.assertEqual(2, done.returncode, (value, done.stdout, done.stderr))
            self.assertIn("round:", done.stderr)
            self.assertNotIn("Traceback", done.stderr)

    def test_one_record_holds_two_clean_rounds_and_converges(self) -> None:
        self.record("sha", "round: 1", "finding k | minor | open | e", "round: 2", "round: 3")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("round 1: clean", done.stdout)
        self.assertIn("converged: two consecutive clean rounds (3 rounds)", done.stdout)

    def test_lines_belong_to_the_round_they_follow(self) -> None:
        self.record("sha", "round: 1", "not-run: x", "round: 2", "finding k | blocker | open | e")
        out = self.run_script().stdout
        self.assertIn("round 1: not clean (not run: x)", out)
        self.assertIn("round 2: not clean", out)
        self.assertNotIn("round 2: not clean (not run", out)

    def test_round_numbers_stay_unique_across_records(self) -> None:
        self.record("a", "round: 1")
        self.record("b", "round: 1")
        self.assertEqual(2, self.run_script().returncode)

    def test_settled_stays_settled_across_three_rounds(self) -> None:
        self.record("a", "round: 1", "finding k | major | settled-accepted | owner",
                    "round: 2", "finding k | major | open | again",
                    "round: 3", "finding k | major | open | again again", "round: 4")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("reopened-settled: k raised again in round 2", done.stdout)
        self.assertIn("reopened-settled: k raised again in round 3", done.stdout)
        self.assertIn("round 3: clean", done.stdout)
        self.assertIn("converged", done.stdout)

    def test_explicit_fixed_after_settled_changes_the_state(self) -> None:
        self.record("a", "round: 1", "finding k | major | settled-accepted | owner",
                    "round: 2", "status k | fixed | owner changed mind",
                    "round: 3", "finding k | major | open | again")
        done = self.run_script()
        self.assertIn("fix-failed: k raised again in round 3", done.stdout)
        self.assertIn("round 3: not clean", done.stdout)

    def test_a_raised_blocker_counts_against_its_round_whatever_its_status_now(self) -> None:
        self.record("a", "round: 1", "finding k1 | blocker | open | e", "status k1 | fixed | after round 1",
                    "round: 2", "finding k2 | major | open | e", "status k2 | fixed | after round 2")
        done = self.run_script()
        self.assertIn("round 1: not clean", done.stdout)
        self.assertIn("round 2: not clean", done.stdout)
        self.assertNotIn("converged", done.stdout)

    def test_only_minors_and_nits_leave_a_round_clean(self) -> None:
        self.record("a", "round: 1", "finding k1 | minor | open | e", "finding k2 | nit | open | e", "status k2 | fixed | e",
                    "round: 2", "finding k3 | minor | open | e")
        done = self.run_script()
        self.assertIn("round 1: clean", done.stdout)
        self.assertIn("converged", done.stdout)

    def test_same_round_settled_blocker_counts_against_the_round(self) -> None:
        self.record("a", "round: 1", "finding k1 | blocker | settled-contested | evidence",
                    "round: 2", "round: 3")
        done = self.run_script()
        self.assertIn("round 1: not clean", done.stdout)
        self.assertIn("round 2: clean", done.stdout)
        self.assertIn("converged", done.stdout)

    def test_blockers_then_two_clean_rounds_converge(self) -> None:
        self.record("a", "round: 1", "finding k1 | blocker | open | e", "status k1 | fixed | e", "round: 2", "round: 3")
        done = self.run_script()
        self.assertIn("round 1: not clean", done.stdout)
        self.assertIn("converged: two consecutive clean rounds (3 rounds)", done.stdout)

    def test_non_consecutive_rounds_exit_2_naming_the_gap(self) -> None:
        self.record("a", "round: 1")
        self.record("b", "round: 7")
        done = self.run_script()
        self.assertEqual(2, done.returncode, done.stdout)
        self.assertIn("round 2 is missing", done.stderr)

    def test_bom_is_accepted(self) -> None:
        (self.reviews / "bom.md").write_bytes("\ufeffloop: t\nround: 1\nfinding k | nit | open | e\n".encode("utf-8"))
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("k: round 1: nit open", done.stdout)

    def test_free_text_starting_with_finding_is_ignored_but_pipes_must_be_well_formed(self) -> None:
        self.record("a", "finding the cause took two runs", "round: 1", "finding the fix took one run",
                    "finding k | nit | open | e")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("k: round 1: nit open", done.stdout)

    def test_status_after_round_two_does_not_rewrite_round_two(self) -> None:
        """The owner accepts x-bug only after round 2: round 2 raised it unsettled, so it is not clean."""
        self.record("a", "round: 1", "finding x-bug | blocker | open | e",
                    "round: 2", "finding x-bug | blocker | open | again", "status x-bug | settled-accepted | owner, after round 2",
                    "round: 3")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("round 1: not clean", done.stdout)
        self.assertIn("round 2: not clean", done.stdout)
        self.assertIn("round 3: clean", done.stdout)
        self.assertNotIn("reopened-settled", done.stdout)
        self.assertNotIn("converged", done.stdout)

    def test_fix_landing_after_round_two_fails_only_in_round_three(self) -> None:
        self.record("a", "round: 1", "finding k | major | open | e",
                    "round: 2", "finding k | major | open | still", "status k | fixed | commit abc",
                    "round: 3", "finding k | major | open | again")
        done = self.run_script()
        self.assertIn("fix-failed: k raised again in round 3", done.stdout)
        self.assertNotIn("fix-failed: k raised again in round 2", done.stdout)
        self.assertIn("round 2: not clean", done.stdout)
        self.assertIn("round 3: not clean", done.stdout)

    def test_status_line_settles_for_later_rounds_and_open_reopens(self) -> None:
        self.record("a", "round: 1", "finding k | major | open | e", "status k | settled-contested | file.py:3",
                    "round: 2", "finding k | major | open | again", "status k | open | coordinator reopens",
                    "round: 3", "finding k | major | open | again")
        done = self.run_script()
        self.assertIn("reopened-settled: k raised again in round 2", done.stdout)
        self.assertNotIn("reopened-settled: k raised again in round 3", done.stdout)
        self.assertIn("round 2: clean", done.stdout)
        self.assertIn("round 3: not clean", done.stdout)

    def test_status_line_in_the_raising_round_applies_to_later_rounds_only(self) -> None:
        self.record("a", "round: 1", "finding k | blocker | open | e", "status k | settled-accepted | owner",
                    "round: 2", "round: 3")
        done = self.run_script()
        self.assertIn("round 1: not clean", done.stdout)
        self.assertIn("converged", done.stdout)

    def test_free_text_starting_with_status_is_ignored(self) -> None:
        self.record("a", "status of the loop is fine", "round: 1", "status update for the owner")
        self.assertEqual(0, self.run_script().returncode)


if __name__ == "__main__":
    unittest.main()
