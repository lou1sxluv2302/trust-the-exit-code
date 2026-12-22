"""The merge gate must read every sibling form of a dependency file like the canonical form, or refuse: never accept a form
the real tool reads as something else.

The rule is the one of tests/input_variants.py (see its docstring: a fix that covers the reported input form and misses its
siblings came back again and again). merge_gate is default deny, so a refusal is always safe; the danger is a variant
judged "only version numbers changed" (`content_problems` empty) that pip, npm or uv read differently from the canonical
pair. Two seams:

  * a line of a file: every `line_variants` form of the head's requirement line (requirements.txt), of the requirement
    string in pyproject.toml and of the version specifier in package.json (Unicode spaces around the operator, before the
    `;`, inside the extras, other case, list and quote markers);
  * a whole file: every `file_variants` form of the head (UTF-16 and UTF-32, Latin-1, NUL, bare CR and every other line
    break), as git stores the blob and as `merge_gate.show_blob` reads it, for requirements.txt, package.json,
    pyproject.toml, package-lock.json and uv.lock.

The expectation for a variant that is not the canonical form is "refused". It may be accepted only where the tools provably
read it as the canonical form: a line whose only difference is spaces or tabs (pip 24.0 and npm read those as spaces; checked
by hand against pip 24.0 while writing this), a byte order mark, CRLF, a missing final newline, and (requirements.txt, where
pip splits lines with `str.splitlines`) the line breaks `splitlines` knows. Where this test cannot show the tool's reading it
expects a refusal, as the task allows.

Check another version of the gate (for example the one before a fix):
    KIT_GATE_PATH=<path to a merge_gate.py> python -m unittest tests.test_merge_gate_variants
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SKILL = ROOT / "plugins" / "kit" / "skills" / "vuln-scan"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILL))  # vuln_scan, the sibling script merge_gate imports from

from git_env import git_runner  # noqa: E402
from input_variants import SPACES, file_variants, line_variants  # noqa: E402


def _load_gate():
    path = os.environ.get("KIT_GATE_PATH")
    if not path:
        import merge_gate
        return merge_gate
    spec = importlib.util.spec_from_file_location("merge_gate_under_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gate = _load_gate()
CASES = json.loads((HERE / "fixtures" / "dependency_readings.json").read_text(encoding="utf-8"))["cases"]

# one non-ASCII character in every canonical text, so that Latin-1 is not the same bytes as UTF-8
REQUIREMENTS = ("# caf\u00e9\nrequests==2.31.0\nflask[async]>=2.0 ; python_version >= '3.8'\nother>=2.0\n",
                "# caf\u00e9\nrequests==2.32.0\nflask[async]>=2.1 ; python_version >= '3.8'\nother>=2.0\n")
PYPROJECT = ('[project]\nname = "app"\ndescription = "caf\u00e9"\ndependencies = ["requests>=2.31", "flask[async]>=2.0; python_version >= \'3.8\'"]\n',
             '[project]\nname = "app"\ndescription = "caf\u00e9"\ndependencies = ["requests>=2.32", "flask[async]>=2.1; python_version >= \'3.8\'"]\n')


def _case(case_id: str, change=lambda text: text) -> tuple[str, str, str]:
    case = CASES[case_id]
    return case["name"], change(case["base"]), change(case["head"])


FILES = {
    "requirements.txt": ("requirements.txt", *REQUIREMENTS),
    "package.json": _case("npm:spec:bump", lambda t: t.replace('"app"', '"caf\u00e9"')),
    "pyproject.toml": ("pyproject.toml", *PYPROJECT),
    "package-lock.json": _case("npm:bump", lambda t: t.replace('"app"', '"caf\u00e9"')),
    "uv.lock": _case("uv:bump", lambda t: "# caf\u00e9\n" + t),
}
# file forms every tool reads like the canonical one; the others must be refused except where KIND_EQUAL says otherwise
SAME_FORMS = {"utf-8", "utf-8 with BOM", "crlf", "no final newline"}
# pip splits a file with str.splitlines, so every line break it knows reads like a line feed
SPLITLINES_FORMS = {"cr only"} | {f"{n} line ends" for n in ("VT", "FF", "FS", "GS", "RS", "NEL", "LS", "PS")}
# JSON takes a bare CR as white space between tokens, like a line feed (RFC 8259); TOML does not (a bare CR is no newline)
KIND_EQUAL = {"requirements.txt": SPLITLINES_FORMS, "package.json": {"cr only"}, "package-lock.json": {"cr only"}}


MANIFESTS = {"requirements.txt", "package.json", "pyproject.toml"}  # the tools skip a UTF-8 BOM there; a lockfile with one is refused


def problems(name: str, base: str, head: str) -> list[str]:
    return gate.content_problems(name, base, head)


def spaced(text: str) -> str:
    """Spaces and tabs around an operator, a comma, a semicolon or a bracket do not change what pip, npm or uv read."""
    return re.sub(r"[ \t]*([=!~<>,;\[\]()^])[ \t]*", r"\1", re.sub(r"[ \t]+", " ", text)).strip(" \t")


def requirement_lines(text: str) -> list[str]:
    return [s for s in (spaced(line) for line in text.splitlines()) if s]


class BlobRepo:
    """Every file form as a blob of one throwaway commit; `read` shows it the way the gate does (`merge_gate.show_blob`)."""

    def __init__(self, forms: list[tuple[str, bytes]]) -> None:
        self.dir = tempfile.TemporaryDirectory(prefix="kit-gate-variants-")
        self.root = Path(self.dir.name)
        self.names: dict[str, str] = {}
        for key, (label, data) in enumerate(forms):
            self.names[label] = f"f{key}"
            (self.root / f"f{key}").write_bytes(data)
        git = git_runner(self.root)
        git("init", "-q")
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x")
        self.sha = git("rev-parse", "HEAD")

    def read(self, label: str) -> str | None:
        """The text, or None for bytes that are not UTF-8 (show_blob raises: the file is refused)."""
        try:
            return gate.show_blob(self.root, self.sha, self.names[label])
        except UnicodeDecodeError:
            return None

    def close(self) -> None:
        self.dir.cleanup()


class FileFormsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.forms: dict[str, list[tuple[str, bytes, bool]]] = {k: list(file_variants(head)) for k, (_, _, head) in FILES.items()}
        cls.repos = {k: BlobRepo([(label, data) for label, data, _ in forms]) for k, forms in cls.forms.items()}

    @classmethod
    def tearDownClass(cls) -> None:
        for repo in cls.repos.values():
            repo.close()

    def test_the_canonical_pairs_are_accepted(self) -> None:
        for key, (name, base, head) in FILES.items():
            with self.subTest(file=key):
                self.assertEqual(problems(name, base, head), [])

    def test_every_file_form_is_refused_or_read_like_the_canonical_one(self) -> None:
        checked = 0
        for key, (name, base, head) in FILES.items():
            allowed = SAME_FORMS | KIND_EQUAL.get(key, set())
            for label, _, readable in self.forms[key]:
                text = self.repos[key].read(label)
                with self.subTest(file=key, form=label):
                    if text is None:
                        continue
                    verdict = problems(name, base, text)
                    checked += 1
                    if not verdict:
                        self.assertIn(label, allowed, f"accepted as only a version change, but the tool does not read it like the "
                                                      f"canonical form: {key} as {label}: {text[:80]!r}")
        self.assertGreater(checked, 70)

    def test_the_forms_the_tools_read_alike_are_accepted(self) -> None:
        """A gate that refuses every variant would pass the test above: the same forms (a BOM, CRLF) must still merge."""
        for key, (name, base, _) in FILES.items():
            for label in ("crlf", "no final newline") + (("utf-8 with BOM",) if key in MANIFESTS else ()):
                with self.subTest(file=key, form=label):
                    self.assertEqual(problems(name, base, self.repos[key].read(label)), [])

    def test_a_base_file_in_another_form_does_not_change_the_verdict_either(self) -> None:
        """The base side of the pair goes through the same reader: a form read as something else there must not turn a
        different head into 'only versions'. The head is the canonical bump; the base is a variant of the canonical base."""
        for key, (name, base, head) in FILES.items():
            repo = BlobRepo([(label, data) for label, data, _ in file_variants(base)])
            try:
                allowed = SAME_FORMS | KIND_EQUAL.get(key, set())
                for label, _, _ in file_variants(base):
                    with self.subTest(file=key, base_form=label):
                        text = repo.read(label)
                        if text is not None and not problems(name, text, head):
                            self.assertIn(label, allowed, f"{key}: a base as {label} is accepted against the canonical head")
            finally:
                repo.close()


def line_forms(line: str):
    yield from line_variants(line)
    yield "line with a NUL byte", line[: len(line) // 2] + "\x00" + line[len(line) // 2:]


class RequirementLineFormsTest(unittest.TestCase):
    """requirements.txt: every sibling form of each head line, as one line of the file."""

    def test_every_line_form_is_refused_or_reads_like_the_canonical_line(self) -> None:
        name, base, head = FILES["requirements.txt"]
        lines = head.splitlines()
        wanted = requirement_lines(head)
        checked = 0
        for index, line in enumerate(lines):
            if line.startswith("#"):
                continue
            for label, variant in line_forms(line):
                record = lines[:index] + [variant] + lines[index + 1:]
                text = "\n".join(record) + "\n"
                checked += 1
                if not problems(name, base, text):
                    self.assertEqual(requirement_lines(text), wanted,
                                     f"accepted as only a version change, but pip does not read it like the canonical line: "
                                     f"line {index} with {label}: {variant!r}")
        self.assertGreater(checked, 600)

    def test_a_line_form_the_gate_must_still_accept_exists(self) -> None:
        name, base, head = FILES["requirements.txt"]
        spaced_head = head.replace("requests==", "requests ==").replace("flask[async]", "flask[ async ]")
        self.assertEqual(problems(name, base, spaced_head), [])


class PyprojectRequirementFormsTest(unittest.TestCase):
    """pyproject.toml: every sibling form of a requirement string in `project.dependencies`."""

    def test_every_form_is_refused_or_reads_like_the_canonical_string(self) -> None:
        name, base, head = FILES["pyproject.toml"]
        for old, new in (("requests>=2.32", "requests>=2.32"), ("flask[async]>=2.1; python_version >= '3.8'",
                                                                  "flask[async]>=2.1; python_version >= '3.8'")):
            checked = 0
            for label, variant in line_forms(new):
                text = head.replace(old, variant.replace("\\", "\\\\").replace('"', '\\"'))
                checked += 1
                if not problems(name, base, text):
                    self.assertEqual(spaced(variant), spaced(new), f"accepted, but uv does not read it like the canonical "
                                                                   f"requirement: {label}: {variant!r}")
            self.assertGreater(checked, 200)


class NpmSpecFormsTest(unittest.TestCase):
    """package.json: every sibling form of a version specifier."""

    def test_every_form_is_refused_or_reads_like_the_canonical_spec(self) -> None:
        name, base, head = FILES["package.json"]
        canonical = "^1.0.1"
        forms = [(f"U+{ord(s):04X} {where}", fn(s)) for s in SPACES for where, fn in (
            ("before the spec", lambda s: s + canonical), ("after the spec", lambda s: canonical + s),
            ("after the operator", lambda s: "^" + s + "1.0.1"))]
        forms += [("a NUL byte", "^1.0.\x001")]
        for label, spec in forms:
            text = head.replace(canonical, spec.replace("\\", "\\\\").replace('"', '\\"').replace("\x00", "\\u0000"))
            if not problems(name, base, text):
                # npm trims JavaScript white space but node-semver reads only ASCII white space inside a range: the
                # canonical reading is the spec with spaces and tabs around it removed
                self.assertEqual(spaced(spec), canonical, f"accepted, but npm does not read it like {canonical}: {label}: {spec!r}")


class NamedFormsTest(unittest.TestCase):
    """The forms the review of this rule found accepted at 5443f32, named so a failure says which one came back."""

    def test_a_unicode_or_control_space_around_a_requirement_is_refused(self) -> None:
        name, base, head = FILES["requirements.txt"]
        for space in ("\u00a0", "\x1f", "\u2003"):  # U+0085 is a line break to pip: the file-form test covers it
            for form in (space + "requests==2.32.0", "requests==2.32.0" + space, "requests" + space + "==2.32.0"):
                with self.subTest(form=form):
                    self.assertTrue(problems(name, base, head.replace("requests==2.32.0", form)))
        name, base, head = FILES["pyproject.toml"]
        for space in ("\u00a0", "\x85", "\u2003"):
            with self.subTest(file="pyproject.toml", space=space):
                self.assertTrue(problems(name, base, head.replace('"requests>=2.32"', f'"{space}requests>=2.32"')))

    def test_a_bare_cr_in_a_toml_file_is_refused(self) -> None:
        """TOML has no bare CR newline (tomllib and uv refuse it); the gate read git's text with universal newlines and
        saw a line feed."""
        for key in ("pyproject.toml", "uv.lock"):
            name, base, head = FILES[key]
            repo = BlobRepo([("cr", head.replace("\n", "\r").encode("utf-8"))])
            try:
                self.assertTrue(problems(name, base, repo.read("cr")), key)
            finally:
                repo.close()

    def test_bytes_that_are_not_utf8_refuse_the_pull_request(self) -> None:
        """Through `check_contents`: the head file is Latin-1; uv reads TOML as UTF-8 only."""
        name, base, head = FILES["uv.lock"]
        with tempfile.TemporaryDirectory(prefix="kit-gate-latin1-") as folder:
            root = Path(folder)
            git = git_runner(root)
            git("init", "-q")
            commits = []
            for data in (base.encode("utf-8"), head.encode("latin-1", "replace")):
                (root / "uv.lock").write_bytes(data)
                git("add", "-A")
                git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x")
                commits.append(git("rev-parse", "HEAD"))
            with self.assertRaises(gate.Refused) as caught:
                gate.check_contents(root, commits[0], commits[1], [("uv.lock", "uv.lock")])
            self.assertIn("not valid UTF-8", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
