"""Behaviour of the guard.py hook template, driven through its CLI like Claude Code does."""
from __future__ import annotations

# Hook template contract (moved from the CLAUDE.md rules table, 2026-12-20):
# | Hook template resolves the project root and config the same way in every mode, reports an invalid config (exit 2 for
# pre, post and stop; usage exits 1), blocks protected paths, blocks a pre or post event that names no file (another
# tool's format, e.g. Codex `apply_patch` or Grok `toolInput`, instead of letting it through), reports lint failures,
# never runs a shell, and, when `review_gate` is on, blocks Stop while HEAD has commits not on the base and no `<git
# common dir>/kit-reviews/<sha>.md`, and, when `prose_lint` is on, blocks Stop while the main agent's last reply
# (`last_assistant_message`, at least `min_words` of free prose after stripping code, tables, headings, quotes, inline
# code and list markers; leading labels stay) fails the prose lint (slop-guard on every reply, with only its lexical
# rules when the reply has Vietnamese and then also with all its rules on the paragraphs that read as English, alone;
# scan.py on a reply with Vietnamese, and on every reply's Vietnamese paragraphs alone), kills a lint tool and its
# children when the one `timeout_s` budget for all tools runs out (`scan.py` found only through `prose_lint.scan`, `uvx`
# slop-guard, which every reply needs), lets the second Stop pass, never lints subagent events, with `usage_log` on
# appends one compact JSON line per Skill or Agent call (`guard.py usage`: `ts`, `tool`, `name`, `session_id`,
# `agent_id` for a subagent) to `<git common dir>/kit-usage.jsonl` and serializes appends with an exclusive lock on a
# sibling `kit-usage.lock` (2 s bound) and writes each record as plain ASCII in one call, so parallel calls neither lose
# nor tear a line, and answers any failure (bad event, non-string `tool_name` or `cwd`, any invalid config, a failed
# write, a lock not taken) with exit 1 and one stderr line (never 2 in this mode: the log must not block), reads
# `guard.py usage-report [--since YYYY-MM-DD]` (UTF-8 with or without a BOM, blank lines skipped, split on `\n` only) as
# counts per tool and name, most used first, naming a malformed line (exit 1), and reports a missing scan path, uvx,
# tool crash, an unknown slop-guard rule name or missing field instead of passing | `tests/test_guard_hook.py` |

import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SETTINGS = Path(__file__).resolve().parents[1] / "plugins/kit/skills/guardrails-bootstrap/templates/settings.json"
# A session running these tests may have it set; the hook must not pick it up by accident.
os.environ.pop("CLAUDE_PROJECT_DIR", None)
GUARD = Path(__file__).resolve().parents[1] / "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from git_env import run_git, scrub_process_environment  # noqa: E402

scrub_process_environment()  # the hook and the script under test run git themselves


def load_guard():
    spec = importlib.util.spec_from_file_location("guard_under_test", GUARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_link(link: Path, target: Path) -> None:
    """A directory link: a junction on Windows (needs no privilege), a symlink elsewhere."""
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)
    else:
        link.symlink_to(target, target_is_directory=True)


class GuardHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        (self.project / ".claude").mkdir()
        lint_fail = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
        lint_ok = f'"{sys.executable}" -c "pass"'
        (self.project / ".claude/guardrails.json").write_text(json.dumps({
            "protected": ["data/raw/**", ".env"],
            "lint": {"*.bad": lint_fail, "*.py": lint_ok},
        }), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_hook(self, mode: str, file_path: str) -> subprocess.CompletedProcess:
        event = {"cwd": str(self.project), "tool_name": "Edit", "tool_input": {"file_path": str(self.project / file_path)}}
        return subprocess.run([sys.executable, str(GUARD), mode], input=json.dumps(event), capture_output=True, text=True)

    def test_pre_blocks_protected_path(self) -> None:
        result = self.run_hook("pre", "data/raw/file.csv")
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected", result.stderr)

    def test_pre_blocks_protected_basename(self) -> None:
        self.assertEqual(self.run_hook("pre", ".env").returncode, 2)

    def test_pre_allows_other_paths(self) -> None:
        self.assertEqual(self.run_hook("pre", "src/app.py").returncode, 0)

    def test_post_reports_lint_failure(self) -> None:
        result = self.run_hook("post", "src/x.bad")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Lint failed", result.stderr)

    def test_post_passes_clean_lint(self) -> None:
        self.assertEqual(self.run_hook("post", "src/x.py").returncode, 0)

    def test_file_name_cannot_inject_a_command(self) -> None:
        marker = self.project / "pwned.txt"
        (self.project / ".claude/guardrails.json").write_text(json.dumps({"lint": {"*.py": f'"{sys.executable}" -c "pass" {{file}}'}}), encoding="utf-8")
        self.run_hook("post", f"src/a.py & echo x > {marker.name} & .py")
        self.assertFalse(marker.exists())

    def test_missing_lint_tool_is_reported(self) -> None:
        (self.project / ".claude/guardrails.json").write_text(json.dumps({"lint": {"*.py": "no-such-linter-xyz {file}"}}), encoding="utf-8")
        result = self.run_hook("post", "src/a.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not found", result.stderr)

    def test_no_config_is_a_no_op(self) -> None:
        (self.project / ".claude/guardrails.json").unlink()
        self.assertEqual(self.run_hook("pre", "data/raw/file.csv").returncode, 0)


def git(cwd: Path, *args: str) -> str:
    return run_git(*args, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class ReviewGateTest(unittest.TestCase):
    """`guard.py stop` blocks ending a turn while the branch has commits with no review record."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "repo"
        self.project.mkdir()
        git(self.project, "init", "-q", "-b", "main")
        git(self.project, "config", "user.email", "t@example.com")
        git(self.project, "config", "user.name", "t")
        git(self.project, "config", "commit.gpgsign", "false")
        (self.project / ".claude").mkdir()
        self.write_config({"review_gate": {"base": "main"}})
        git(self.project, "add", ".claude/guardrails.json")
        self.commit("a.txt", "base")
        git(self.project, "checkout", "-q", "-b", "feature")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_config(self, config: dict) -> None:
        (self.project / ".claude/guardrails.json").write_text(json.dumps(config), encoding="utf-8")

    def commit(self, name: str, text: str) -> str:
        (self.project / name).write_text(text, encoding="utf-8")
        git(self.project, "add", name)
        git(self.project, "commit", "-q", "-m", text)
        return git(self.project, "rev-parse", "HEAD")

    def record(self, sha: str, cwd: Path | None = None) -> None:
        common = Path(git(cwd or self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        (common / "kit-reviews").mkdir(exist_ok=True)
        (common / "kit-reviews" / f"{sha}.md").write_text("reviewer: kit:adversarial-reviewer\nverdict: approve\n", encoding="utf-8")

    def stop(self, cwd: Path | None = None, active: bool = False) -> subprocess.CompletedProcess:
        event = {"cwd": str(cwd or self.project), "hook_event_name": "Stop", "stop_hook_active": active}
        return subprocess.run([sys.executable, str(GUARD), "stop"], input=json.dumps(event), capture_output=True, text=True)

    def test_blocks_unreviewed_commit(self) -> None:
        sha = self.commit("b.txt", "feature work")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(sha, result.stderr)
        self.assertIn("kit:adversarial-reviewer", result.stderr)

    def test_allows_reviewed_head(self) -> None:
        self.record(self.commit("b.txt", "feature work"))
        self.assertEqual(self.stop().returncode, 0)

    def test_new_commit_after_review_blocks_again(self) -> None:
        self.record(self.commit("b.txt", "feature work"))
        self.commit("c.txt", "more work")
        self.assertEqual(self.stop().returncode, 2)

    def test_empty_record_does_not_count(self) -> None:
        sha = self.commit("b.txt", "feature work")
        self.record(sha)
        common = Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        (common / "kit-reviews" / f"{sha}.md").write_text("", encoding="utf-8")
        self.assertEqual(self.stop().returncode, 2)

    def test_no_commits_ahead_of_base_is_a_no_op(self) -> None:
        self.assertEqual(self.stop().returncode, 0)

    def test_second_stop_in_a_row_is_let_through(self) -> None:
        self.commit("b.txt", "feature work")
        self.assertEqual(self.stop(active=True).returncode, 0)

    def test_without_review_gate_config_is_a_no_op(self) -> None:
        self.write_config({"protected": [".env"]})
        self.commit("b.txt", "feature work")
        self.assertEqual(self.stop().returncode, 0)

    def test_missing_base_ref_is_reported(self) -> None:
        self.write_config({"review_gate": {"base": "no-such-branch"}})
        self.commit("b.txt", "feature work")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no-such-branch", result.stderr)

    def test_empty_review_gate_defaults_to_main(self) -> None:
        self.write_config({"review_gate": {}})
        self.commit("b.txt", "feature work")
        self.assertEqual(self.stop().returncode, 2)

    def test_malformed_review_gate_is_reported_not_crashed(self) -> None:
        self.commit("b.txt", "feature work")
        for gate in (True, "main", ["main"], {"base": ""}, {"base": None}):
            with self.subTest(gate=gate):
                self.write_config({"review_gate": gate})
                result = self.stop()
                self.assertEqual(result.returncode, 2)
                self.assertIn("review_gate", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_invalid_config_json_is_reported_not_crashed(self) -> None:
        (self.project / ".claude/guardrails.json").write_text("{not json", encoding="utf-8")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("guardrails.json", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_non_utf8_record_counts_as_written(self) -> None:
        sha = self.commit("b.txt", "feature work")
        self.record(sha)
        common = Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        target = common / "kit-reviews" / f"{sha}.md"
        for data in ("révisé".encode("latin-1"), "reviewed".encode("utf-16")):
            with self.subTest(data=data):
                target.write_bytes(data)
                result = self.stop()
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_bom_or_nul_only_record_does_not_count(self) -> None:
        sha = self.commit("b.txt", "feature work")
        self.record(sha)
        common = Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        for data in (b"\xef\xbb\xbf", b"\x00\x00", b"\xff\xfe", b"\xff\xfe\n\x00"):
            with self.subTest(data=data):
                (common / "kit-reviews" / f"{sha}.md").write_bytes(data)
                self.assertEqual(self.stop().returncode, 2)

    def test_gate_holds_from_a_subdirectory(self) -> None:
        self.commit("b.txt", "feature work")
        sub = self.project / "src"
        sub.mkdir()
        self.assertEqual(self.stop(cwd=sub).returncode, 2)

    def test_outside_a_git_repo_is_a_no_op(self) -> None:
        plain = Path(self._tmp.name) / "plain"
        (plain / ".claude").mkdir(parents=True)
        (plain / ".claude/guardrails.json").write_text(json.dumps({"review_gate": {"base": "main"}}), encoding="utf-8")
        self.assertEqual(self.stop(cwd=plain).returncode, 0)

    def test_record_is_shared_with_worktrees(self) -> None:
        sha = self.commit("b.txt", "feature work")
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree), sha)
        self.assertEqual(self.stop(cwd=tree).returncode, 2)
        self.record(sha, cwd=tree)
        self.assertEqual(self.stop(cwd=self.project).returncode, 0)
        self.assertEqual(self.stop(cwd=tree).returncode, 0)


SCAN = Path(__file__).resolve().parents[1] / "plugins/kit/skills/viet-nhu-nguoi/scripts/scan.py"

VI_BAD = (
    "Bản cập nhật này không chỉ là một bản sửa lỗi mà còn là một bước tiến lớn. Hãy cùng khám phá những thay đổi "
    "mới để khám phá thêm nhiều điều thú vị. Đừng ngần ngại liên hệ nếu cần hỗ trợ. Tóm lại, đây là một bước tiến "
    "đáng kể cho toàn bộ hệ thống của chúng ta."
)
VI_GOOD = (
    "Tôi đã sửa lỗi đọc tệp cấu hình khi đường dẫn có dấu cách. Bộ kiểm tra chạy xong, bốn mươi hai bài thử đều qua. "
    "Tôi chưa thử trên macOS vì máy này chỉ có Windows. Lỗi nằm ở hàm tách đường dẫn, nó cắt chuỗi tại khoảng trắng "
    "đầu tiên. Giờ nó giữ nguyên cả chuỗi và có một bài thử riêng cho trường hợp đó."
)
EN_BAD = (
    "This release is a groundbreaking step for the project, and the team is proud of what it brings to all of the "
    "people who use it every day. We fixed the parser, we added the missing tests, and we checked the result on the "
    "real files that the users sent to us in the last month, so that it is safe to ship."
)
EN_GOOD = EN_BAD.replace("groundbreaking ", "")
# Ordinary replies: list markers count as tells for slop-guard but are layout, so they are stripped. Leading labels
# stay (finding A): slop-guard counts a plain "Next step:" line as an elaboration colon and four bold labels in a
# row as a listicle, while two bold labels in a list pass.
EN_NUMBERED = (
    "Here is what changed.\n\n"
    "1. The stop hook reads the event as UTF-8, so a Vietnamese reply reaches the linter intact.\n"
    "2. Two new tests cover the decode path and a linter that prints UTF-8 under cp1252.\n"
    "3. The check command passed with 212 tests and no failures.\n\n"
    "I did not touch the review gate, and I did not change the template timeout of 120 seconds."
)
EN_LABELLED = (
    "Done. I changed guard.py so the stop hook reads the event as UTF-8 and added two tests for it.\n\n"
    "Summary of the change:\n"
    "- guard.py reads the Stop event as UTF-8, so a Vietnamese reply reaches the linter intact.\n"
    "- **Tests:** two new ones cover the decode path and a linter that prints UTF-8 under cp1252.\n"
    "- **Check:** the command passed with 212 tests and no failures.\n\n"
    "The cold uvx download time is still unmeasured on this machine.\n"
    "Next, run it once with an empty cache and decide whether the default timeout of 90 seconds needs "
    "to change for slower networks."
)
FR = ("Nous avons corrigé le défaut dans la lecture du fichier de configuration quand le chemin contient une espace, "
      "puis nous avons relancé tous les tests sur la machine de développement et ils ont réussi sans aucune erreur "
      "ni avertissement, ce qui nous semble suffisant pour la livraison de la semaine prochaine.")
ZH = " ".join(["我们 修复 了 配置 文件 的 读取 错误 并且 重新 运行 了 所有 测试 结果 全部 通过"] * 4)

VI_QUOTING_ERROR = ("Test vẫn đỏ. Thông báo lỗi là: AssertionError: the value is not equal to the expected one, and it was raised "
                    "in test_guard_hook at line 412 by the check for exit code. Mình nghĩ nguyên nhân là hàm kill_tree chưa đợi "
                    "tiến trình con thoát hẳn trước khi xoá thư mục tạm, nên mình sẽ thêm một vòng chờ ngắn rồi chạy lại.")
# the Haiku reply from the 2026-12-15 review: its Vietnamese part scores 33 alone, the mixed text 27
EN_LONG_VI_PARA = (  # review of adc1aae: under 3% Vietnamese letters, so only the paragraph vote can find the Vietnamese
    "I changed the loader. It reads the config file once now and keeps the parsed result for the rest of the run, where "
    "the old code read it again for every block, which is why the large fixture took four seconds. The fixture now takes "
    "under two. The tests for the empty file and the broken header still pass.\n\n"
    "I left the review gate alone. The timeout stays at 90 seconds. One thing I could not check is the cold download of "
    "the linter, because it is already cached on this machine and I had no clean one to try.\n\n"
    "On the second machine the suite ran in 41 seconds, against 58 before the change. Two tests were skipped there "
    "because uv was missing, and I wrote down which ones in the log. Memory stayed flat during the run, around 120 MB, "
    "so the cache does not grow with the number of blocks. I also tried a file with a thousand empty blocks and it "
    "loaded in half a second.\n\n"
    "Your colleague asked for a short note in Vietnamese, so here it is:\n\n"
    "Câu hỏi hay! Điều thú vị nhất là: hệ thống không chỉ nhanh hơn mà còn ổn định hơn. Hãy cùng tìm hiểu. "
    "Nếu bạn muốn, mình có thể phân tích sâu hơn.")
VI_PLUS_ENGLISH_QUOTE = (
    "Đây là đoạn giới thiệu khoảng 90 chữ:\n\n"
    "Hãy cùng khám phá bản cập nhật mới nhất của ứng dụng ghi chú. Lần này, chúng tôi không chỉ là một bản sửa lỗi mà còn "
    "là một bước tiến quan trọng, mang đến giao diện gọn gàng hơn, tốc độ đồng bộ nhanh hơn và nhiều tính năng hỗ trợ làm "
    "việc nhóm. Tóm lại, bản cập nhật giúp bạn ghi chú nhanh hơn, quản lý công việc rõ ràng hơn. Nếu có bất kỳ thắc mắc "
    "nào, đừng ngần ngại liên hệ với chúng tôi.\n\n"
    "\"This is the best note app for the team and it is the one we use for all of our work.\"")

EN_SLOP_BULLETS = (
    "I changed the parser so it reads the config once and caches it for the session.\n\nHighlights:\n\n"
    "- Seamlessly leverage robust, cutting-edge caching.\n- Delve deeper: a game-changer, truly transformative.\n"
    "- Unlock powerful synergies across every layer.\n- Navigate complex landscapes, unparalleled clarity.\n"
    "- Foster vibrant, holistic collaboration moving forward.\n- Elevate quality: streamlined, comprehensive, pivotal.\n"
    "- Embark toward meticulous excellence.\n- Harness groundbreaking insights; empower teams.")
EN_SLOP_VI_NAMES = (
    "I fixed the import order in the loader and ran the suite again on the branch.\n\n"
    "Thanks to Nguyễn Văn Đức, Trần Thị Hương, Phạm Quốc Bảo, Lê Đình Khôi: truly a game-changer, a testament to robust "
    "teamwork, seamless and pivotal. Their tireless dedication was transformative for the project.")
VI_TELLS_LONG_QUOTE = (
    "Tóm lại, đây không chỉ là lỗi mà còn là bước tiến: \"the file is in the cache and the path to it is not the one that "
    "was set by the user at the start of the run, so it is read twice and the second read is the one that wins\". "
    "Đừng ngần ngại liên hệ nếu cần hỗ trợ thêm.")

EN_FENCE_MID_PARAGRAPH = 'We changed the parser so that it reads each line once and keeps the offsets it found, which makes the second pass cheaper on large files and removes a copy that the old code made for every block it saw in the input today.\n\nThe tests now cover the empty file, a file with only comments, and a file with a broken header line, and each of them checks the exact error message that the reader gives back to the caller when it stops early on bad input.\n\nWe also measured the run on the largest fixture we have and it went from four seconds to a little\n```\nx = 1\n```\nunder two, though most of that gain comes from the cache and not from the parser change itself, so we should keep both in place for now.\n\nTwo things are still open for the next round: the reader still loads the whole file into memory before it starts, and the error for a missing closing quote names the wrong line when the quote sits at the very end of the file being read.\n'
EN_SLOP_FEW_FUNCTION_WORDS = 'Great question! Absolutely crucial insight here.\n\nDelve deeper: robust, seamless, cutting-edge solutions. Leverage synergy. Unlock transformative potential. Navigate complex landscapes. Foster meaningful collaboration. Elevate every workflow. Harness pivotal momentum. Embrace innovation. Streamline processes. Empower teams. Game-changer, truly.\n\nBottom line: a testament to excellence. Hope this helps! Let me know if you need anything else!\n'

STUB_SG = '''import sys, time
args = sys.argv[1:]
open(sys.argv[0] + ".log", "a", encoding="utf-8").write(" ".join(args) + "\\n")
text = open(args[-1], encoding="utf-8").read()
if "HANG40" in text:
    time.sleep(40)
if "SLOW3" in text:
    time.sleep(3)
if "HANG" in text:
    time.sleep(8)
if "NOSCORE" in text:
    print("Traceback: unknown rule")
    sys.exit(1)
if "CRASH" in text:
    sys.exit(3)
if "groundbreaking" in text:
    print("x.md: 5/100 [saturated] (60 words)")
    print("Cut 'groundbreaking'")
    sys.exit(1)
sys.exit(0)
'''


class ProseLintTest(unittest.TestCase):
    """`guard.py stop` with `prose_lint` on lints the last message the main agent wrote."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "proj"
        (self.project / ".claude").mkdir(parents=True)
        self.write_config({"prose_lint": {"scan": str(SCAN)}})
        self.stubs = Path(self._tmp.name) / "stubs"
        self.stubs.mkdir()
        (self.stubs / "stub_sg.py").write_text(STUB_SG, encoding="utf-8")
        if os.name == "nt":
            (self.stubs / "uvx.bat").write_text(f'@"{sys.executable}" "%~dp0stub_sg.py" %*\r\n', encoding="utf-8")
        else:
            launcher = self.stubs / "uvx"
            launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.stubs}/stub_sg.py" "$@"\n', encoding="utf-8")
            launcher.chmod(0o755)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_config(self, config: dict) -> None:
        (self.project / ".claude/guardrails.json").write_text(json.dumps(config), encoding="utf-8")

    def path(self, stub: bool = True, uvx: bool = True) -> str:
        """PATH for the hook: the stub uvx first, or with every real uvx taken out."""
        keep = [p for p in os.environ.get("PATH", "").split(os.pathsep)
                if p and not (Path(p) / "uvx").exists() and not (Path(p) / "uvx.exe").exists()]
        return os.pathsep.join(([str(self.stubs)] if stub and uvx else []) + keep)

    def stop(self, message: object = "", *, active: bool = False, extra: dict | None = None, path: str | None = None,
             config_path: bool = True, raw: bytes | None = None) -> subprocess.CompletedProcess:
        event = {"cwd": str(self.project), "hook_event_name": "Stop", "stop_hook_active": active}
        if message is not None:
            event["last_assistant_message"] = message
        event.update(extra or {})
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        env["PATH"] = path if path is not None else self.path()
        data = raw if raw is not None else json.dumps(event, ensure_ascii=False).encode("utf-8")
        return subprocess.run([sys.executable, str(GUARD), "stop"], input=data, capture_output=True, env=env)

    @staticmethod
    def err(result: subprocess.CompletedProcess) -> str:
        return result.stderr.decode("utf-8", errors="replace")

    def test_prose_lint_off_is_a_no_op(self) -> None:
        self.write_config({"protected": [".env"]})
        result = self.stop(VI_BAD)
        self.assertEqual(result.returncode, 0, self.err(result))
        self.assertEqual(result.stderr, b"")

    def test_vietnamese_tells_block_with_hits(self) -> None:
        result = self.stop(VI_BAD)
        self.assertEqual(result.returncode, 2)
        err = self.err(result)
        self.assertIn("khám phá", err)
        self.assertIn("đừng ngần ngại", err)
        self.assertRegex(err, r"\d+/100")
        self.assertIn("kit:prose-lint", err)

    def test_clean_vietnamese_passes(self) -> None:
        result = self.stop(VI_GOOD)
        self.assertEqual(result.returncode, 0, self.err(result))
        self.assertEqual(result.stderr, b"")

    def test_english_tells_block(self) -> None:
        result = self.stop(EN_BAD)
        self.assertEqual(result.returncode, 2, self.err(result))
        self.assertIn("groundbreaking", self.err(result))
        log = (self.stubs / "stub_sg.py.log").read_text(encoding="utf-8")
        self.assertIn("--from slop-guard==0.5.0 sg -v -t 80 ", log)

    def test_english_clean_passes(self) -> None:
        result = self.stop(EN_GOOD)
        self.assertEqual(result.returncode, 0, self.err(result))

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_english_real_slop_guard(self) -> None:
        stuffed = ("This groundbreaking and robust solution is not just a fix, but a comprehensive, seamless, "
                   "game-changing leap forward that will empower every team to unlock their full potential and "
                   "navigate the ever-evolving landscape with confidence, and we are thrilled to delve into it.")
        result = self.stop(stuffed, path=os.environ.get("PATH", ""))
        self.assertEqual(result.returncode, 2, self.err(result))
        self.assertIn("groundbreaking", self.err(result).lower())

    def test_only_free_prose_is_linted(self) -> None:
        lines = VI_BAD.split(". ")
        wrappers = {
            "fence": lambda: "```\n" + "\n".join(lines) + "\n```",
            "table": lambda: "\n".join(f"| {line} | x |" for line in lines),
            "heading": lambda: "\n".join(f"## {line}" for line in lines),
            "quote": lambda: "\n".join(f"> {line}" for line in lines),
            "inline": lambda: "\n".join(f"`{line}`" for line in lines),
        }
        self.assertEqual(self.stop(VI_GOOD + "\n\n" + "\n".join(lines)).returncode, 2, "the bare tells must block")
        for name, wrap in wrappers.items():
            with self.subTest(name):
                result = self.stop(VI_GOOD + "\n\n" + wrap())
                self.assertEqual(result.returncode, 0, self.err(result))

    def test_short_message_is_skipped(self) -> None:
        short = "Hãy cùng khám phá bước tiến này, đừng ngần ngại."
        self.assertEqual(self.stop(short).returncode, 0)
        self.assertEqual(self.stop(short + " " + VI_BAD).returncode, 2)  # the same tells over the threshold
        self.write_config({"prose_lint": {"scan": str(SCAN), "min_words": 5}})
        self.assertEqual(self.stop(short).returncode, 2)

    def test_unsupported_language_is_skipped(self) -> None:
        for name, text in (("french", FR), ("chinese", ZH)):
            with self.subTest(name):
                result = self.stop(text)
                self.assertEqual(result.returncode, 0, self.err(result))

    def test_second_stop_is_let_through_when_prose_fails(self) -> None:
        self.assertEqual(self.stop(VI_BAD).returncode, 2)
        self.assertEqual(self.stop(VI_BAD, active=True).returncode, 0)

    def test_subagent_events_are_not_linted(self) -> None:
        self.assertEqual(self.stop(VI_BAD, extra={"hook_event_name": "SubagentStop"}).returncode, 0)
        self.assertEqual(self.stop(VI_BAD, extra={"agent_id": "a1b2"}).returncode, 0)

    def test_missing_message_field_is_reported(self) -> None:
        for message in (None, 7, ["x"]):
            with self.subTest(message=message):
                result = self.stop(message)
                self.assertEqual(result.returncode, 2)
                err = self.err(result)
                self.assertIn("last_assistant_message", err)
                self.assertIn("prose_lint", err)
        self.assertEqual(self.stop(None, active=True).returncode, 0)

    def test_missing_scan_is_reported_not_passed(self) -> None:
        cases = {"no scan key": {"prose_lint": {}},
                 "wrong absolute": {"prose_lint": {"scan": str(self.project / "nope" / "scan.py")}},
                 "wrong relative": {"prose_lint": {"scan": "nope/scan.py"}}}
        for name, config in cases.items():
            with self.subTest(name):
                self.write_config(config)
                result = self.stop(VI_GOOD)
                self.assertEqual(result.returncode, 2)
                err = self.err(result)
                self.assertIn("prose_lint.scan", err)
                self.assertIn("viet-nhu-nguoi", err)
                self.assertNotIn("Traceback", err)

    def test_relative_scan_resolves_from_the_project_root(self) -> None:
        shutil.copytree(SCAN.parent, self.project / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        self.write_config({"prose_lint": {"scan": "tools/scan.py"}})
        self.assertEqual(self.stop(VI_BAD).returncode, 2)
        self.assertEqual(self.stop(VI_GOOD).returncode, 0)

    def test_missing_uvx_is_reported_not_passed(self) -> None:
        result = self.stop(EN_GOOD, path=self.path(uvx=False))
        self.assertEqual(result.returncode, 2)
        self.assertIn("uv", self.err(result))
        self.assertIn("prose_lint", self.err(result))

    def test_tool_failure_is_reported(self) -> None:
        crash = self.stop(EN_GOOD + " CRASH")
        self.assertEqual(crash.returncode, 2)
        self.assertIn("exit 3", self.err(crash))
        self.write_config({"prose_lint": {"scan": str(SCAN), "timeout_s": 1}})
        hang = self.stop(EN_GOOD + " HANG")
        self.assertEqual(hang.returncode, 2)
        self.assertIn("timeout_s", self.err(hang))
        broken = self.project / "broken.py"
        broken.write_text("import sys; sys.exit(5)\n", encoding="utf-8")
        self.write_config({"prose_lint": {"scan": str(broken)}})
        self.assertEqual(self.stop(VI_GOOD).returncode, 2)

    def test_prose_lint_config_is_validated(self) -> None:
        bad = [True, "on", [], {"min_words": "40"}, {"min_words": True}, {"min_words": 0}, {"vi_max": 101},
               {"vi_max": -1}, {"en_min": 1.5}, {"timeout_s": 0}, {"timeout_s": 111}, {"scan": ""}, {"scan": 3},
               {"nope": 1}]
        for value in bad:
            with self.subTest(value=value):
                self.write_config({"prose_lint": value})
                result = self.stop(VI_GOOD)
                self.assertEqual(result.returncode, 2)
                self.assertIn("prose_lint", self.err(result))
                self.assertNotIn("Traceback", self.err(result))
        # a limit above the 120 s Stop hook timeout would let Claude Code kill the hook before the lint gives up
        self.write_config({"prose_lint": {"scan": str(SCAN), "timeout_s": 111}})
        over = self.stop(VI_GOOD)
        self.assertEqual(over.returncode, 2)
        self.assertIn("prose_lint.timeout_s", self.err(over))
        self.write_config({"prose_lint": {"min_words": 40, "vi_max": 0, "en_min": 100, "timeout_s": 110, "scan": "x"}})
        self.assertNotIn("prose_lint", self.err(self.stop(EN_GOOD)))

    def test_english_reply_with_vietnamese_names_is_still_linted_in_english(self) -> None:
        name = " Reviewed by Đỗ Đăng Long in thư-mục dữ-liệu/đầu-vào and kết-quả."
        quote = " The owner wrote: Bản cập nhật này đã sửa lỗi đăng nhập, đổi màu nút gửi, thêm ô tìm kiếm ở đầu trang."
        for name_, text in (("name and path", EN_BAD + name), ("vietnamese quote", EN_BAD + quote)):
            with self.subTest(name_):
                result = self.stop(text)
                self.assertEqual(result.returncode, 2, self.err(result))
                self.assertIn("groundbreaking", self.err(result))

    def test_mixed_reply_fails_when_either_language_fails(self) -> None:
        quote = " The owner wrote: Bản cập nhật này đã sửa lỗi đăng nhập, đổi màu nút gửi, thêm ô tìm kiếm ở đầu trang."
        clean = self.stop(EN_GOOD + quote)
        self.assertEqual(clean.returncode, 0, self.err(clean))
        vietnamese_bad = self.stop(EN_GOOD + " " + VI_BAD)
        self.assertEqual(vietnamese_bad.returncode, 2)
        self.assertIn("khám phá", self.err(vietnamese_bad))

    def test_mixed_reply_reports_a_missing_tool_for_a_language_that_is_present(self) -> None:
        text = EN_GOOD + "\n\n" + VI_GOOD
        self.write_config({"prose_lint": {}})
        no_scan = self.stop(text)
        self.assertEqual(no_scan.returncode, 2)
        self.assertIn("prose_lint.scan", self.err(no_scan))
        self.write_config({"prose_lint": {"scan": str(SCAN)}})
        no_uvx = self.stop(text, path=self.path(uvx=False))
        self.assertEqual(no_uvx.returncode, 2)
        self.assertIn("uv", self.err(no_uvx))

    def test_comparison_signs_are_not_html_tags(self) -> None:
        guard = load_guard()
        prose = guard.free_prose("If a < b then keep this sentence and c > d too. <p>drop</p> <br/> <a href=\"x\">link</a>")
        self.assertIn("keep this sentence", prose)
        for gone in ("<p>", "<br/>", "href"):
            self.assertNotIn(gone, prose)
        result = self.stop("If a < b then " + EN_BAD + " and c > d.")
        self.assertEqual(result.returncode, 2, self.err(result))

    def test_indented_prose_under_a_list_item_is_linted(self) -> None:
        text = "1. Kết quả\n\n" + "\n".join("    " + line for line in VI_BAD.split(". "))
        result = self.stop(text)
        self.assertEqual(result.returncode, 2, self.err(result))
        self.assertIn("khám phá", self.err(result))

    def test_timeout_stops_a_launcher_whose_child_keeps_running(self) -> None:
        self.write_config({"prose_lint": {"scan": str(SCAN), "timeout_s": 2}})
        started = time.monotonic()
        result = self.stop(EN_GOOD + " HANG40")
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 2, self.err(result))
        self.assertIn("timeout_s", self.err(result))
        self.assertLess(elapsed, 15, f"the hook waited {elapsed:.0f} s for a child it should have killed")

    def test_list_markers_are_stripped_and_labels_are_kept(self) -> None:
        guard = load_guard()
        prose = guard.free_prose("- First item here.\n* Second item.\n1. Third item.\n2) Fourth item.\n"
                                 "**Door:** the sentence stays.\nNote: this stays too.\nThis one has a colon: it stays as is.")
        self.assertEqual([line for line in prose.split("\n") if line],
                         ["First item here.", "Second item.", "Third item.", "Fourth item.",
                          "**Door:** the sentence stays.", "Note: this stays too.", "This one has a colon: it stays as is."])

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_plain_english_replies_with_bullets_and_labels_pass_real_slop_guard(self) -> None:
        for name, text in (("numbered list", EN_NUMBERED), ("bullets and labels", EN_LABELLED)):
            with self.subTest(name):
                result = self.stop(text, path=os.environ.get("PATH", ""))
                self.assertEqual(result.returncode, 0, self.err(result))

    def test_underscore_keys_in_prose_lint_are_ignored(self) -> None:
        self.write_config({"prose_lint": {"_comment": "why", "scan": str(SCAN)}})
        result = self.stop(VI_GOOD)
        self.assertEqual(result.returncode, 0, self.err(result))
        self.assertEqual(self.stop(VI_BAD).returncode, 2)

    # Reviewer findings on 66978f0 (2026-12-15): A label stripping, B quote, C dilution, D per-tool timeout.

    def test_a_vietnamese_opener_labels_are_not_stripped(self) -> None:
        raw = ("Tóm lại: bản cập nhật này đã sửa lỗi đăng nhập, đổi màu nút gửi và thêm ô tìm kiếm ở đầu trang chủ.\n"
               "Không chỉ là: một bản sửa lỗi nhỏ mà còn là một bước ngoặt cho cả đội phát triển sản phẩm.\n"
               "Hãy cùng khám phá: những thay đổi nổi bật trong phiên bản mới mà đội ngũ đã dày công chuẩn bị cho bạn.")
        result = self.stop(raw)
        self.assertEqual(result.returncode, 2, "the labels are the tells; stripping them passed the reply")
        self.assertIn("tóm lại", self.err(result).lower())

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_a_english_opener_labels_are_not_stripped(self) -> None:
        raw = ("Here's the kicker: the cache was never cleared between runs, so every second test read stale data.\n"
               "Let's dive in: I cleared it in the fixture teardown and reran the suite twice with the same seed.\n"
               "Make no mistake: the flaky failures came from that cache and nothing else in the hook code.\n"
               "The best part: the suite now takes 40 seconds instead of 70 on this machine.")
        result = self.stop(raw, path=os.environ.get("PATH", ""))
        self.assertEqual(result.returncode, 2, "real slop-guard scores this raw text 3/100")

    def test_b_known_false_block_vietnamese_quoting_english_still_reaches_slop_guard(self) -> None:
        # Accepted by the owner (2026-12-15): real slop-guard scores this 15/100 from one colon, a false block the agent
        # answers by naming the kept hit. Keeping it out of slop-guard needs a language guess that let slop through.
        result = self.stop(VI_QUOTING_ERROR)
        self.assertEqual(result.returncode, 0, self.err(result))
        self.assertTrue((self.stubs / "stub_sg.py.log").exists(), "the English in a Vietnamese reply must reach slop-guard")

    # Review of f72c25f: routing each paragraph to one tool passed these; 66978f0 and raw tools block them.

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_english_bullets_without_function_words_are_linted(self) -> None:
        result = self.stop(EN_SLOP_BULLETS, path=os.environ.get("PATH", ""))
        self.assertEqual(result.returncode, 2, "raw slop-guard scores these bullets 0/100")

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_english_slop_naming_vietnamese_people_reaches_slop_guard(self) -> None:
        result = self.stop(EN_SLOP_VI_NAMES, path=os.environ.get("PATH", ""))
        self.assertEqual(result.returncode, 2, "raw slop-guard scores this 0/100 and scan.py passes it")

    # Review of a927056: a dropped fence split a paragraph (old gate and raw slop-guard block this reply, 27/100).
    def test_fence_inside_a_paragraph_does_not_split_it(self) -> None:
        guard = load_guard()
        self.assertEqual(guard.free_paragraphs("one two\n```\nx = 1\n```\nthree four\n| a | b |\nfive"),
                         ["one two\nthree four\nfive"])

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_fence_inside_a_paragraph_keeps_the_slop_guard_score(self) -> None:
        result = self.stop(EN_FENCE_MID_PARAGRAPH, path=os.environ.get("PATH", ""))
        self.assertEqual(result.returncode, 2, "raw slop-guard scores this 27/100 (paragraph balance)")

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_english_slop_with_few_function_words_is_linted(self) -> None:
        result = self.stop(EN_SLOP_FEW_FUNCTION_WORDS, path=os.environ.get("PATH", ""))
        self.assertEqual(result.returncode, 2, "raw slop-guard scores this 0/100; no tool ran before")

    def test_vietnamese_tells_around_a_long_english_quote_reach_scan(self) -> None:
        result = self.stop(VI_TELLS_LONG_QUOTE)
        self.assertEqual(result.returncode, 2, "raw scan.py scores this 44/100")
        self.assertIn("đừng ngần ngại", self.err(result).lower())

    def test_c_vietnamese_part_is_scored_alone(self) -> None:
        result = self.stop(VI_PLUS_ENGLISH_QUOTE)
        self.assertEqual(result.returncode, 2, "the Vietnamese part alone scores 33; the English quote diluted it to 27")
        self.assertIn("đừng ngần ngại", self.err(result))

    def test_c_vietnamese_paragraph_in_an_english_reply_is_scored_alone(self) -> None:
        guard = load_guard()
        self.assertFalse(guard.has_vietnamese(guard.free_prose(EN_LONG_VI_PARA)), "the premise: under 3% Vietnamese letters")
        result = self.stop(EN_LONG_VI_PARA)
        self.assertEqual(result.returncode, 2, "the Vietnamese paragraph alone scores 60; the reply as a whole 14")
        self.assertIn("Điểm", self.err(result))

    def test_block_message_labels_each_run(self) -> None:
        err = self.err(self.stop(EN_LONG_VI_PARA)).replace("\r\n", "\n")
        self.assertIn("[scan.py on the Vietnamese paragraphs alone]\n", err)

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_block_message_labels_slop_guard_hits(self) -> None:
        err = self.err(self.stop(EN_SLOP_FEW_FUNCTION_WORDS, path=os.environ.get("PATH", ""))).replace("\r\n", "\n")
        self.assertIn("[slop-guard on the whole reply]\n", err)

    def test_d_timeout_is_one_budget_for_all_tools(self) -> None:
        slow = self.project / "slow_scan.py"
        slow.write_text("import time\ntime.sleep(3)\n", encoding="utf-8")
        self.write_config({"prose_lint": {"scan": str(slow), "timeout_s": 4}})
        started = time.monotonic()
        result = self.stop(VI_GOOD + "\n\n" + EN_GOOD + " SLOW3")
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 2, "each run alone fits in 4 s, together they take more: the budget is for all of them")
        self.assertIn("timeout_s", self.err(result))
        self.assertLess(elapsed, 5.9, f"the hook ran {elapsed:.1f} s on a 4 s budget")

    def test_paragraphs_keep_a_list_item_with_its_indented_continuation(self) -> None:
        guard = load_guard()
        paragraphs = guard.free_paragraphs("1. First item\n\n    continued here.\n2. Second item.\n\nPlain one.\nsame paragraph.\n\n\nLast.")
        self.assertEqual(paragraphs, ["First item\n\n    continued here.".replace("\n\n", "\n"), "Second item.",
                                      "Plain one.\nsame paragraph.", "Last."])

    def test_english_paragraph_with_vietnamese_names_stays_english(self) -> None:
        guard = load_guard()
        for text in (EN_BAD + " Reviewed by Đỗ Đăng Long in thư-mục dữ-liệu/đầu-vào and kết-quả.",
                     EN_BAD + " The owner wrote: Bản cập nhật này đã sửa lỗi đăng nhập, đổi màu nút gửi, thêm ô tìm kiếm ở đầu trang."):
            self.assertEqual(guard.language_of(text), "en")
        self.assertEqual(guard.language_of(VI_GOOD), "vi")
        self.assertEqual(guard.language_of(FR), "en", "any non-Vietnamese Latin text reads as English: French is linted by slop-guard too")
        self.assertEqual(guard.language_of(ZH), "other")

    def test_syllable_check_tells_vietnamese_from_foreign_words(self) -> None:
        guard = load_guard()
        vietnamese = "trong anh cho an toan an toàn giữa tôi nguyễn đường nghiêng quyết thương không yêu khuya"
        self.assertEqual(guard.foreign_words(vietnamese), [])
        english = "seamless robust and with we for is this commit test leverage"
        self.assertEqual(guard.foreign_words(english), english.split(" "))
        self.assertEqual(guard.foreign_words("v2 utf8 foo_bar 42 Привет"), [], "mixed alnum, digits and other scripts do not count")
        self.assertEqual(guard.foreign_words("Toàn ZEBRA"), ["zebra"])
        self.assertEqual(guard.foreign_words("the"), [], "toneless 'the' is also the Vietnamese syllable thé/thế: it cannot decide a reply")

    def test_has_vietnamese_counts_vietnamese_only_letters(self) -> None:
        guard = load_guard()
        self.assertTrue(guard.has_vietnamese("Chạy lint trên macos và windows cho cả hook này."))
        self.assertFalse(guard.has_vietnamese("seamless robust holistic leverage synergy"))
        self.assertFalse(guard.has_vietnamese("1234 ... ---"))
        self.assertFalse(guard.has_vietnamese(FR[:40]), "an accented French letter is not Vietnamese-only")

    def slop_guard_log(self) -> str:
        log = self.stubs / "stub_sg.py.log"
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def test_slop_guard_runs_on_every_reply_lexical_only_when_it_has_vietnamese(self) -> None:
        vietnamese = self.stop(VI_GOOD)
        self.assertEqual(vietnamese.returncode, 0, self.err(vietnamese))
        self.assertRegex(self.slop_guard_log(), r"sg -v -t 80 -c \S+rules\.jsonl \S+reply\.txt")
        (self.stubs / "stub_sg.py.log").unlink()
        english = self.stop(EN_GOOD)
        self.assertEqual(english.returncode, 0, self.err(english))
        self.assertNotIn(" -c ", self.slop_guard_log(), "an English reply gets slop-guard's full default rules")
        (self.stubs / "stub_sg.py.log").unlink()
        seamless = self.stop("seamless " * 50)
        self.assertEqual(seamless.returncode, 0, self.err(seamless))
        self.assertIn("sg -v -t 80 ", self.slop_guard_log(), "no foreign-word count decides whether slop-guard runs")

    def test_vietnamese_reply_needs_uvx_for_the_lexical_run(self) -> None:
        result = self.stop(VI_GOOD, path=self.path(uvx=False))
        self.assertEqual(result.returncode, 2)
        self.assertIn("uvx", self.err(result))

    def test_a_slop_guard_exit_1_without_a_score_is_a_failure_not_a_hit(self) -> None:
        result = self.stop(VI_GOOD + " NOSCORE")
        self.assertEqual(result.returncode, 2)
        self.assertIn("without a score", self.err(result))
        self.assertNotIn("failed on your last reply", self.err(result))

    @unittest.skipUnless(shutil.which("uvx"), "uvx is not installed")
    def test_real_slop_guard_accepts_the_lexical_rules_and_scores_them(self) -> None:
        vi_slop = ("Mình đã sửa lỗi đọc tệp cấu hình trong hook và chạy lại bộ kiểm thử trên nhánh này, kết quả đều xanh. "
                   "Cách làm này seamless, robust và groundbreaking, một giải pháp holistic giúp team leverage tối đa "
                   "synergy giữa các module, rất transformative cho cả quy trình phát triển của đội.")
        blocked = self.stop(vi_slop, path=os.environ.get("PATH", ""))
        self.assertEqual(blocked.returncode, 2, self.err(blocked))
        self.assertRegex(self.err(blocked), r"\d+/100 \[")
        structural = ("Mình đã sửa lỗi commit: hook đọc sai tệp. Kết quả: test xanh. Nguyên nhân: merge cũ. "
                      "Cách sửa: push lại nhánh. Việc còn lại: review. Lý do: **an toàn** và **gọn**. "
                      "Ghi chú: chạy lại lint. Kiểm tra: **hook** và **test** đã chạy trên cả hai hệ điều hành.")
        passed = self.stop(structural, path=os.environ.get("PATH", ""))
        self.assertNotRegex(self.err(passed), r"\d+/100 \[", "colons and bold are structural, not lexical")

    def test_non_ascii_event_round_trips_utf8(self) -> None:
        folder = self.project.parent / "dự-án"
        folder.mkdir()
        (folder / ".claude").mkdir()
        (folder / ".claude/guardrails.json").write_text(json.dumps({"prose_lint": {"scan": str(SCAN)}}), encoding="utf-8")
        event = {"cwd": str(folder), "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": VI_BAD}
        result = self.stop(raw=json.dumps(event, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("đừng ngần ngại", result.stderr.decode("utf-8"))

    def test_review_gate_message_comes_first(self) -> None:
        git(self.project, "init", "-q", "-b", "main")
        git(self.project, "config", "user.email", "t@example.com")
        git(self.project, "config", "user.name", "t")
        git(self.project, "config", "commit.gpgsign", "false")
        self.write_config({"review_gate": {"base": "main"}, "prose_lint": {"scan": str(SCAN)}})
        git(self.project, "add", ".")
        git(self.project, "commit", "-q", "-m", "base")
        git(self.project, "checkout", "-q", "-b", "feature")
        (self.project / "b.txt").write_text("x", encoding="utf-8")
        git(self.project, "add", "b.txt")
        git(self.project, "commit", "-q", "-m", "work")
        self.assertIn("Review gate", self.err(self.stop(VI_BAD)))

    def test_template_settings_wire_stop_only(self) -> None:
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(sorted(hooks), ["PostToolUse", "PreToolUse", "Stop"])
        stop = hooks["Stop"][0]["hooks"][0]
        self.assertTrue(stop["command"].endswith('guard.py" stop; exit $LASTEXITCODE'))
        self.assertEqual(stop["timeout"], 120)


class TemplateCommandTest(unittest.TestCase):
    """The command strings of the settings template, run by each shell a tool may run hooks with: exit 2 must arrive as 2.

    Until 0.9.3 the quotes ended before the path did and nothing passed the exit code on: PowerShell 5.1 then exits 1 without
    starting the script, so Grok Build 2.0.25 on Windows edited protected files (recorded 2026-12-23). KIT_HOOK_SETTINGS=<file>
    runs another settings file: the one of 0.9.3 fails the PowerShell half.
    """

    def test_exit_code_survives_every_shell(self) -> None:
        settings = Path(os.environ.get("KIT_HOOK_SETTINGS") or SETTINGS)
        hooks = json.loads(settings.read_text(encoding="utf-8"))["hooks"]
        commands = {entry["hooks"][0]["command"] for entries in hooks.values() for entry in entries}
        self.assertEqual(len(commands), 4)
        shells = [[shell, "-c"] for shell in ("sh", "bash", "dash") if shutil.which(shell)]
        self.assertTrue(shells)
        if os.name == "nt":
            shells.append(["powershell", "-NoProfile", "-NonInteractive", "-Command"])
        with tempfile.TemporaryDirectory(prefix="hook project ") as tmp:  # a space in the path
            project = Path(tmp)
            (project / ".claude/hooks").mkdir(parents=True)
            shutil.copy(GUARD, project / ".claude/hooks/guard.py")
            (project / ".claude/guardrails.json").write_text('{"protected": ["data/**"]}', encoding="utf-8")
            (project / "bin").mkdir()
            env = {**os.environ, "CLAUDE_PROJECT_DIR": project.as_posix(),
                   "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])}
            env.pop("LASTEXITCODE", None)
            if not shutil.which("python", path=env["PATH"]):  # a machine with only python3
                (project / "bin/python").symlink_to(sys.executable)
                env["PATH"] = os.pathsep.join([str(project / "bin"), env["PATH"]])
            for shell in shells:
                for command in sorted(commands):
                    line = command
                    if shell[0] == "powershell":  # Grok fills the variable in itself; PowerShell has none of that name
                        line = "$CLAUDE_PROJECT_DIR = $env:CLAUDE_PROJECT_DIR; " + command
                    for target, code in (("data/x.csv", 2), ("free.txt", 0)):
                        event = json.dumps({"cwd": str(project), "tool_name": "Write",
                                            "tool_input": {"file_path": str(project / target)}})
                        want = code if " pre" in command else 0
                        with self.subTest(shell=shell[0], command=command, target=target):
                            ran = subprocess.run([*shell, line], input=event, capture_output=True, text=True, encoding="utf-8",
                                                 errors="replace", cwd=project, env=env)
                            self.assertEqual(ran.returncode, want, ran.stderr)
                            if want == 2:
                                self.assertIn("Blocked: 'data/x.csv'", ran.stderr)


class ProjectContextTest(unittest.TestCase):
    """Every mode resolves the project root and config the same way, and reports a broken config."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "repo"
        self.project.mkdir()
        git(self.project, "init", "-q", "-b", "main")
        git(self.project, "config", "user.email", "t@example.com")
        git(self.project, "config", "user.name", "t")
        git(self.project, "config", "commit.gpgsign", "false")
        (self.project / ".claude").mkdir()
        (self.project / "src").mkdir()
        (self.project / "README").write_text("x", encoding="utf-8")
        git(self.project, "add", "README")
        git(self.project, "commit", "-q", "-m", "base")
        self.lint_fail = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
        self.write_config({"protected": ["data/raw/**"], "lint": {"*.bad": self.lint_fail}})

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_config(self, config, root: Path | None = None) -> None:
        target = (root or self.project) / ".claude/guardrails.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(config if isinstance(config, str) else json.dumps(config), encoding="utf-8")

    def run_hook(self, mode: str, file_path: str, cwd: Path | None = None, root: Path | None = None,
                 env: dict | None = None) -> subprocess.CompletedProcess:
        base = root or self.project
        event = {"cwd": str(cwd or base), "tool_name": "Edit", "tool_input": {"file_path": str(base / file_path)}}
        return subprocess.run([sys.executable, str(GUARD), mode], input=json.dumps(event), capture_output=True,
                              text=True, env=env)

    def test_pre_blocks_from_a_subfolder(self) -> None:
        result = self.run_hook("pre", "data/raw/f.csv", cwd=self.project / "src")
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected", result.stderr)

    def test_post_lints_from_a_subfolder(self) -> None:
        result = self.run_hook("post", "src/x.bad", cwd=self.project / "src")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Lint failed", result.stderr)

    def test_post_lint_runs_in_the_project_root_with_a_relative_file(self) -> None:
        probe = f'"{sys.executable}" -c "import os, sys; sys.exit(0 if os.path.exists(sys.argv[1]) else 1)" {{file}}'
        self.write_config({"lint": {"*.txt": probe}})
        (self.project / "src/a.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_hook("post", "src/a.txt", cwd=self.project / "src").returncode, 0)

    def test_broken_config_is_reported_in_every_mode(self) -> None:
        cases = {
            "invalid json": "{not json",
            "top level list": "[]",
            "protected as string": {"protected": "data/raw/**"},
            "protected with non-string": {"protected": ["a", 1]},
            "lint as list": {"lint": ["ruff"]},
            "lint with non-string value": {"lint": {"*.py": 1}},
            "unknown key": {"protectd": ["x"]},
        }
        for name, config in cases.items():
            self.write_config(config)
            for mode in ("pre", "post", "stop"):
                with self.subTest(case=name, mode=mode):
                    if mode == "stop":
                        event = {"cwd": str(self.project), "stop_hook_active": False}
                        result = subprocess.run([sys.executable, str(GUARD), "stop"], input=json.dumps(event),
                                                capture_output=True, text=True)
                    else:
                        result = self.run_hook(mode, "src/a.py")
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("guardrails.json", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)

    def test_protected_string_is_not_iterated_per_character(self) -> None:
        self.write_config({"protected": "data/raw/**"})
        result = self.run_hook("pre", "src/a.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected", result.stderr)
        self.assertIn("list", result.stderr)

    def test_underscore_keys_are_ignored(self) -> None:
        self.write_config({"_comment": "notes", "protected": ["data/raw/**"]})
        self.assertEqual(self.run_hook("pre", "src/a.py").returncode, 0)
        self.assertEqual(self.run_hook("pre", "data/raw/f.csv").returncode, 2)

    def test_pre_allows_editing_the_broken_config_itself(self) -> None:
        self.write_config("{not json")
        self.assertEqual(self.run_hook("pre", ".claude/guardrails.json", cwd=self.project / "src").returncode, 0)
        self.assertEqual(self.run_hook("pre", "src/a.py").returncode, 2)

    def test_invalid_event_json_is_reported_not_crashed(self) -> None:
        result = subprocess.run([sys.executable, str(GUARD), "pre"], input="{nope", capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_worktree_without_config_uses_the_main_checkouts(self) -> None:
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        self.assertFalse((tree / ".claude/guardrails.json").exists())
        result = self.run_hook("pre", "data/raw/f.csv", cwd=tree, root=tree)
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected", result.stderr)

    def test_worktree_with_its_own_config_wins(self) -> None:
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        self.write_config({"protected": ["other/**"]}, root=tree)
        self.assertEqual(self.run_hook("pre", "data/raw/f.csv", cwd=tree, root=tree).returncode, 0)
        self.assertEqual(self.run_hook("pre", "other/f.csv", cwd=tree, root=tree).returncode, 2)

    def test_outside_git_falls_back_to_claude_project_dir(self) -> None:
        plain = Path(self._tmp.name) / "plain"
        (plain / "sub").mkdir(parents=True)
        self.write_config({"protected": ["data/raw/**"]}, root=plain)
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(plain)}
        result = self.run_hook("pre", "data/raw/f.csv", cwd=plain / "sub", root=plain, env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected", result.stderr)

    def test_settings_commands_work_from_a_subfolder(self) -> None:
        """Run the template's own hook commands through bash, as Claude Code does, from a subfolder."""
        if shutil.which("bash") is None:
            self.skipTest("bash is not on PATH")
        hooks = self.project / ".claude/hooks"
        hooks.mkdir()
        shutil.copy(GUARD, hooks / "guard.py")
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        # The template says `python`; CI images may only have `python3`, so run the same command with this interpreter.
        command = re.sub(r"^python ", f'"{Path(sys.executable).as_posix()}" ', command)
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)}
        for file_path, expected in (("data/raw/f.csv", 2), ("src/a.py", 0)):
            with self.subTest(file=file_path):
                event = {"cwd": str(self.project / "src"), "tool_input": {"file_path": str(self.project / file_path)}}
                result = subprocess.run(["bash", "-c", command], cwd=self.project / "src", env=env,
                                        input=json.dumps(event), capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)

    def run_event(self, mode: str, event: dict) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(GUARD), mode], input=json.dumps(event), capture_output=True, text=True)

    def test_post_keeps_a_linters_non_ascii_message_whatever_the_locale(self) -> None:
        # The linter's UTF-8 output was decoded with the locale: a traceback and "None" instead of the message.
        probe = (f'"{sys.executable}" -c "import sys; sys.stdout.buffer.write(\'lỗi: Á sai\'.encode()); '
                 'sys.exit(1)" {file}')
        self.write_config({"lint": {"*.txt": probe}})
        event = {"cwd": str(self.project), "tool_name": "Write", "tool_input": {"file_path": str(self.project / "a.txt")}}
        env = {**os.environ, "PYTHONIOENCODING": "cp1252:replace", "PYTHONUTF8": "0"}
        result = subprocess.run([sys.executable, str(GUARD), "post"], env=env, capture_output=True,
                                input=json.dumps(event).encode("utf-8"))
        stderr = result.stderr.decode("utf-8")
        self.assertEqual(result.returncode, 2, stderr)
        self.assertIn("lỗi: Á sai", stderr)
        self.assertNotIn("Traceback", stderr)

    def test_post_passes_the_root_relative_file_to_the_linter(self) -> None:
        probe = f'"{sys.executable}" -c "import sys; print(sys.argv[1]); sys.exit(1)" {{file}}'
        self.write_config({"lint": {"*.txt": probe}})
        result = self.run_hook("post", "src/a.txt", cwd=self.project / "src")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip().splitlines()[-1], "src/a.txt")

    def test_stop_hook_active_wins_over_a_broken_config(self) -> None:
        self.write_config("{not json")
        result = self.run_event("stop", {"cwd": str(self.project), "stop_hook_active": True})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pre_allows_editing_the_worktrees_config_while_the_main_one_is_broken(self) -> None:
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        self.write_config("{not json")
        self.assertEqual(self.run_hook("pre", ".claude/guardrails.json", cwd=tree, root=tree).returncode, 0)
        self.assertEqual(self.run_hook("pre", "src/a.py", cwd=tree, root=tree).returncode, 2)

    def test_config_with_a_bom_is_accepted(self) -> None:
        (self.project / ".claude/guardrails.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"protected": ["data/raw/**"]}).encode())
        result = self.run_hook("pre", "data/raw/f.csv")
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected pattern", result.stderr)

    def test_block_message_names_the_config_actually_used(self) -> None:
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        result = self.run_hook("pre", "data/raw/f.csv", cwd=tree, root=tree)
        self.assertEqual(result.returncode, 2)
        self.assertIn((self.project / ".claude/guardrails.json").as_posix(), result.stderr)
        own = self.run_hook("pre", "data/raw/f.csv")
        self.assertIn("in .claude/guardrails.json", own.stderr)

    def test_malformed_event_fields_are_reported_not_crashed(self) -> None:
        cwd = str(self.project)
        events = {
            "tool_input list": ("pre", {"cwd": cwd, "tool_input": ["x"]}),
            "tool_input string": ("post", {"cwd": cwd, "tool_input": "x"}),
            "file_path int": ("pre", {"cwd": cwd, "tool_input": {"file_path": 5}}),
            "file_path list": ("post", {"cwd": cwd, "tool_input": {"file_path": ["a"]}}),
            "notebook_path int": ("pre", {"cwd": cwd, "tool_input": {"notebook_path": 5}}),
            "cwd int": ("pre", {"cwd": 5, "tool_input": {}}),
            "cwd int in stop": ("stop", {"cwd": 5}),
            "file_path with NUL": ("pre", {"cwd": cwd, "tool_input": {"file_path": cwd + "/a\x00.txt"}}),
            "notebook_path with NUL": ("pre", {"cwd": cwd, "tool_input": {"notebook_path": cwd + "/a\x00.ipynb"}}),
            "file_path with NUL in post": ("post", {"cwd": cwd, "tool_input": {"file_path": cwd + "/a\x00.py"}}),
            "cwd with NUL": ("stop", {"cwd": cwd + "\x00"}),
        }
        for name, (mode, event) in events.items():
            with self.subTest(case=name):
                result = self.run_event(mode, event)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("event", result.stderr)

    def test_an_event_that_names_no_file_is_blocked_not_let_through(self) -> None:
        # Other tools may run this hook with their own format; a protected file must not slip through.
        self.write_config({"protected": ["data/**"]})
        cwd = str(self.project)
        target = str(self.project / "data" / "x.txt")
        patch = "*** Begin Patch\n*** Add File: data/x.txt\n+hi\n*** End Patch"
        events = {
            "no tool_input": ("pre", {"cwd": cwd, "tool_name": "Write"}),
            "empty tool_input": ("pre", {"cwd": cwd, "tool_name": "Write", "tool_input": {}}),
            "empty file_path": ("pre", {"cwd": cwd, "tool_name": "Write", "tool_input": {"file_path": ""}}),
            "camelCase toolInput (Grok Build)": ("pre", {"cwd": cwd, "toolName": "Write",
                                                         "toolInput": {"file_path": target}}),
            "apply_patch command (Codex)": ("pre", {"cwd": cwd, "tool_name": "apply_patch",
                                                    "tool_input": {"command": patch}}),
            "toolCall args (Antigravity)": ("pre", {"cwd": cwd, "toolCall": {"args": {"Path": target}}}),
            "no file in post": ("post", {"cwd": cwd, "tool_name": "Edit", "tool_input": {}}),
        }
        for name, (mode, event) in events.items():
            with self.subTest(case=name):
                result = self.run_event(mode, event)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("names no file", result.stderr)

    def test_a_non_ascii_protected_path_is_blocked_whatever_the_locale(self) -> None:
        # Claude Code sends raw UTF-8. Under a Windows locale (cp1252) sys.stdin garbled it and the edit passed.
        self.write_config({"protected": ["dữ-liệu/**"]})
        event = {"cwd": str(self.project), "tool_name": "Write",
                 "tool_input": {"file_path": str(self.project / "dữ-liệu" / "x.txt")}}
        env = {**os.environ, "PYTHONIOENCODING": "cp1252:replace", "PYTHONUTF8": "0"}
        result = subprocess.run([sys.executable, str(GUARD), "pre"], env=env, capture_output=True,
                                input=json.dumps(event, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("matches protected pattern 'dữ-liệu/**'", result.stderr.decode("utf-8"))

    def test_an_event_that_is_not_utf8_is_reported(self) -> None:
        result = subprocess.run([sys.executable, str(GUARD), "pre"], capture_output=True,
                                input=b'{"cwd": "\xff", "tool_input": {"file_path": "a"}}')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(b"cannot read the hook event", result.stderr)

    def test_an_event_that_names_no_file_is_blocked_without_any_config(self) -> None:
        result = self.run_event("pre", {"cwd": str(self.project), "toolInput": {"file_path": "a.txt"}})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("names no file", result.stderr)

    def test_pre_checks_the_edited_files_own_repo_from_a_worktree(self) -> None:
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        result = self.run_hook("pre", "data/raw/x.csv", cwd=tree, root=self.project)
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected pattern", result.stderr)

    def make_other_repo(self, config: object | None) -> Path:
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        if config is not None:
            self.write_config(config, root=other)
        return other

    def test_pre_checks_the_edited_files_repo_when_the_session_is_in_another(self) -> None:
        other = self.make_other_repo({"protected": ["unrelated/**"]})
        result = self.run_hook("pre", "data/raw/x.csv", cwd=other, root=self.project)
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected pattern", result.stderr)

    def test_pre_allows_a_file_whose_repo_and_session_protect_nothing_matching(self) -> None:
        other = self.make_other_repo(None)
        result = self.run_hook("pre", "data/raw/x.csv", cwd=self.project, root=other)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pre_reports_a_broken_config_in_the_files_repo(self) -> None:
        other = self.make_other_repo("{not json")
        result = self.run_hook("pre", "src/a.py", cwd=self.project, root=other)
        self.assertEqual(result.returncode, 2)
        self.assertIn((other / ".claude/guardrails.json").as_posix(), result.stderr)
        exempt = self.run_hook("pre", ".claude/guardrails.json", cwd=self.project, root=other)
        self.assertEqual(exempt.returncode, 0, exempt.stderr)

    def test_extended_length_prefix_cannot_bypass_protection(self) -> None:
        """`//?/` and `\\?\\` name the same file as the plain path on Windows; both must be judged alike."""
        if os.name != "nt":
            self.skipTest("extended-length prefixes only exist on Windows")
        prefixes = ["//?/", "\\\\?\\"]
        other = self.make_other_repo({"protected": ["data/raw/**"]})
        for prefix in prefixes:
            native = str(self.project / "data/raw/x.csv")
            with self.subTest(prefix=prefix, case="session config"):
                event = {"cwd": str(self.project), "tool_input": {"file_path": prefix + native}}
                self.assertEqual(self.run_event("pre", event).returncode, 2)
            with self.subTest(prefix=prefix, case="file repo config"):
                event = {"cwd": str(self.project), "tool_input": {"file_path": prefix + str(other / "data/raw/x.csv")}}
                self.assertEqual(self.run_event("pre", event).returncode, 2)
            with self.subTest(prefix=prefix, case="allowed path"):
                event = {"cwd": str(self.project), "tool_input": {"file_path": prefix + str(self.project / "src/a.py")}}
                self.assertEqual(self.run_event("pre", event).returncode, 0)
            with self.subTest(prefix=prefix, case="config self-exemption"):
                self.write_config("{not json")
                event = {"cwd": str(self.project), "tool_input": {"file_path": prefix + str(self.project / ".claude/guardrails.json")}}
                self.assertEqual(self.run_event("pre", event).returncode, 0)
                self.write_config({"protected": ["data/raw/**"]})

    def test_unresolvable_target_path_is_a_malformed_event(self) -> None:
        long_path = str(self.project / "src") + "/" + "a" * 40000
        for mode in ("pre", "post"):
            with self.subTest(mode=mode):
                result = self.run_event(mode, {"cwd": str(self.project), "tool_input": {"file_path": long_path}})
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotEqual(result.returncode, 1)
                if os.name == "nt":  # Windows raises "path too long": the hook must fail closed
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("malformed hook event", result.stderr)


    def windows_forms(self) -> dict[str, str]:
        """Every spelling of the project directory that Windows accepts, keyed by a name; skips what the host lacks."""
        import ctypes
        base = str(self.project.resolve())
        drive, rest = base[:2], base[2:]
        forms = {
            "plain": base,
            "extended": "\\\\?\\" + base,
            "extended, forward slashes": "//?/" + base.replace("\\", "/"),
            "extended UNC admin share": "\\\\?\\UNC\\localhost\\" + drive[0] + "$" + rest,
            "extended unc lowercase": "\\\\?\\unc\\localhost\\" + drive[0] + "$" + rest,
            "device": "\\\\.\\" + base,
            "nt namespace": "\\??\\" + base,
        }
        self.unreachable: dict[str, str] = {}
        for name, host in (("loopback [::1] share", "[::1]"), ("loopback ::1 share", "::1")):
            share = "\\\\" + host + "\\" + drive[0] + "$" + rest
            if os.path.isdir(share):
                forms[name] = share
            else:
                self.unreachable[name] = f"{share} is not reachable on this machine"
        letter = next((c for c in "ZYXWVUTSRQPONM" if not os.path.exists(c + ":\\")), None)
        if letter and subprocess.run(["subst", letter + ":", base], capture_output=True).returncode == 0:
            self.addCleanup(subprocess.run, ["subst", letter + ":", "/d"], capture_output=True)
            forms["subst drive"] = letter + ":"
        else:
            self.unreachable["subst drive"] = "subst is not available"
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.QueryDosDeviceW(drive, buf, 1024):
            forms["GLOBALROOT"] = "\\\\?\\GLOBALROOT" + buf.value + rest
        mount = subprocess.run(["mountvol", drive, "/L"], capture_output=True, text=True).stdout.strip()
        if mount.startswith("\\\\?\\Volume{"):
            forms["Volume GUID"] = mount.rstrip("\\") + rest
        return forms

    def test_every_windows_spelling_of_a_path_is_judged_alike(self) -> None:
        if os.name != "nt":
            self.skipTest("these path spellings only exist on Windows")
        forms = self.windows_forms()
        self.assertIn("GLOBALROOT", forms, "QueryDosDeviceW gave no device for the drive")
        self.assertIn("Volume GUID", forms, "mountvol gave no volume GUID for the drive")
        for name, directory in forms.items():
            for target, expected in (("data\\raw\\f.csv", 2), ("src\\a.py", 0)):
                with self.subTest(form=name, target=target):
                    event = {"cwd": str(self.project), "tool_input": {"file_path": directory + "\\" + target}}
                    result = self.run_event("pre", event)
                    self.assertEqual(result.returncode, expected, result.stderr)
        for name, reason in self.unreachable.items():
            with self.subTest(form=name):
                self.skipTest(reason)
        self.write_config("{not json")
        for name in ("plain", "extended", "extended, forward slashes"):
            with self.subTest(form=name, case="config self-exemption"):
                event = {"cwd": str(self.project), "tool_input": {"file_path": forms[name] + "\\.claude\\guardrails.json"}}
                self.assertEqual(self.run_event("pre", event).returncode, 0)

    def test_file_repo_is_found_through_a_spelling_git_cannot_use(self) -> None:
        if os.name != "nt":
            self.skipTest("UNC loopback shares only exist on Windows")
        base = str(self.project.resolve())
        share = "\\\\[::1]\\" + base[0] + "$" + base[2:]
        if not os.path.isdir(share):
            self.skipTest(f"{share} is not reachable on this machine")
        other = self.make_other_repo({"protected": ["unrelated/**"]})
        event = {"cwd": str(other), "tool_input": {"file_path": share + "\\data\\raw\\x.csv"}}
        result = self.run_event("pre", event)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)

    def test_pre_with_a_missing_session_root_is_not_a_crash(self) -> None:
        gone = self.project / "gone"
        for target, expected in (("data/raw/f.csv", 2), ("src/a.py", 0)):
            with self.subTest(target=target):
                result = self.run_hook("pre", target, cwd=gone)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_a_stray_empty_git_dir_does_not_hide_the_files_repo(self) -> None:
        other = self.make_other_repo({"protected": ["data/*.csv"]})
        (other / "data/.git").mkdir(parents=True)
        result = self.run_hook("pre", "data/x.csv", cwd=self.project, root=other)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)

    def test_a_stray_git_dir_with_head_does_not_hide_the_files_repo(self) -> None:
        other = self.make_other_repo({"protected": ["data/*.csv"]})
        (other / "data/.git").mkdir(parents=True)
        (other / "data/.git/HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
        result = self.run_hook("pre", "data/x.csv", cwd=self.project, root=other)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)

    def test_repo_walk_accepts_only_real_git_entries(self) -> None:
        guard = load_guard()
        cases = {}
        for name in ("dir_with_head", "file_gitdir", "empty_dir", "file_junk"):
            (self.project / name / "sub").mkdir(parents=True)
        (self.project / "dir_with_head/.git").mkdir()
        (self.project / "dir_with_head/.git/HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
        (self.project / "file_gitdir/.git").write_text("gitdir: ../elsewhere", encoding="utf-8")
        (self.project / "empty_dir/.git").mkdir()
        (self.project / "file_junk/.git").write_text("hello", encoding="utf-8")
        for name, found in (("dir_with_head", True), ("file_gitdir", True), ("empty_dir", False), ("file_junk", False)):
            with self.subTest(case=name):
                top = guard.repos_above(self.project / name / "sub")[0]
                if found:
                    self.assertEqual(top, self.project / name)
                else:  # skipped, so the walk reaches the real repo above
                    self.assertEqual(top, self.project)

    def test_a_link_out_of_the_repo_does_not_hide_a_protected_path(self) -> None:
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        make_link(self.project / "data", outside)
        result = self.run_hook("pre", "data/raw/f.csv")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)
        self.assertEqual(self.run_hook("pre", "src/a.py").returncode, 0)

    def test_a_link_into_an_outside_protected_path_still_matches_by_its_full_path(self) -> None:
        outside = Path(self._tmp.name) / "home" / "secrets"
        outside.mkdir(parents=True)
        (self.project / "src").mkdir(exist_ok=True)
        make_link(self.project / "src" / "s", outside)
        self.write_config({"protected": ["**/secrets/**"]})
        result = self.run_hook("pre", "src/s/key.txt")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)
        self.assertEqual(self.run_hook("pre", "src/a.py").returncode, 0)

    def test_a_link_out_of_the_files_repo_does_not_hide_a_protected_path(self) -> None:
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        make_link(self.project / "data", outside)
        other = self.make_other_repo({"protected": ["unrelated/**"]})
        result = self.run_hook("pre", "data/raw/f.csv", cwd=other, root=self.project)
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_pre_allows_editing_the_main_checkouts_broken_config_from_a_worktree(self) -> None:
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        self.write_config("{not json")
        result = self.run_hook("pre", ".claude/guardrails.json", cwd=tree, root=self.project)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_basename_pattern_still_matches_a_file_outside_the_project(self) -> None:
        self.write_config({"protected": [".env"]})
        outside = Path(self._tmp.name) / "plain"
        outside.mkdir()
        event = {"cwd": str(self.project), "tool_input": {"file_path": str(outside / ".env")}}
        self.assertEqual(self.run_event("pre", event).returncode, 2)

    def test_same_file_does_not_trust_zero_inodes(self) -> None:
        guard = load_guard()

        def fake(ino: int, dev: int) -> os.stat_result:
            return os.stat_result((0o040000, ino, dev, 1, 0, 0, 0, 0, 0, 0))

        here, there = self.project, self.project / "src"
        self.assertTrue(guard.same_file(fake(5, 1), fake(5, 1), here, there))
        self.assertFalse(guard.same_file(fake(5, 1), fake(6, 1), here, here))
        self.assertFalse(guard.same_file(fake(0, 0), fake(0, 0), here, there))
        self.assertTrue(guard.same_file(fake(0, 0), fake(0, 0), here, here))
        self.assertFalse(guard.same_file(fake(0, 0), fake(0, 0)))

    def test_malformed_review_gate_is_reported_in_every_mode(self) -> None:
        self.write_config({"review_gate": {"base": ""}})
        for mode in ("pre", "post", "stop"):
            with self.subTest(mode=mode):
                result = self.run_hook(mode, "src/a.py")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("review_gate", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_unparseable_or_empty_lint_command_is_reported(self) -> None:
        for command in ('ruff "unclosed', "", "   "):
            self.write_config({"lint": {"*.py": command}})
            with self.subTest(command=command):
                result = self.run_hook("post", "src/a.py")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("Lint command", result.stderr)

    def test_deeply_nested_event_json_is_reported(self) -> None:
        for mode in ("pre", "post", "stop"):
            with self.subTest(mode=mode):
                result = subprocess.run([sys.executable, str(GUARD), mode], input="[" * 200000, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("cannot read the hook event", result.stderr)
        self.write_config("[" * 200000)
        result = self.run_hook("pre", "src/a.py")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_unresolved_volume_path_fails_closed(self) -> None:
        if os.name != "nt":
            self.skipTest("Volume GUID paths only exist on Windows")
        path = "\\\\?\\Volume{00000000-0000-0000-0000-000000000000}\\data\\raw\\f.csv"
        result = self.run_event("pre", {"cwd": str(self.project), "tool_input": {"file_path": path}})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_double_slash_question_mark_is_a_real_folder_on_posix(self) -> None:
        if os.name == "nt":
            self.skipTest("on Windows //?/ is the extended-length prefix")
        path = "//?" + str(self.project / "data/raw/f.csv")  # /?/<project>/..., not the protected file
        result = self.run_event("pre", {"cwd": str(self.project), "tool_input": {"file_path": path}})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_symlink_loop_is_a_malformed_event(self) -> None:
        loop = self.project / "loop"
        loop.mkdir()
        if os.name == "nt":
            first = self.project / "first"
            subprocess.run(["cmd", "/c", "mklink", "/J", str(first), str(loop)], capture_output=True, check=True)
            loop.rmdir()
            subprocess.run(["cmd", "/c", "mklink", "/J", str(loop), str(first)], capture_output=True, check=True)
        else:
            loop.rmdir()
            (self.project / "other").symlink_to(loop)
            loop.symlink_to(self.project / "other")
        for mode in ("pre", "post"):
            with self.subTest(mode=mode):
                result = self.run_event(mode, {"cwd": str(self.project), "tool_input": {"file_path": str(loop / "f.txt")}})
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)


class EnclosingReposTest(unittest.TestCase):
    """`pre` checks the config of every repo that encloses the edited file, so a nested `.git` only adds rules."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.session = self.make_repo(self.base / "session", {"protected": ["unrelated/**"]})
        self.other = self.make_repo(self.base / "other", {"protected": ["data/*.csv"]})
        (self.other / "data").mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def make_repo(self, path: Path, config: object | None) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        git(path, "init", "-q", "-b", "main")
        if config is not None:
            self.write_config(path, config)
        return path

    def write_config(self, root: Path, config: object) -> None:
        target = root / ".claude/guardrails.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(config if isinstance(config, str) else json.dumps(config), encoding="utf-8")

    def pre(self, cwd: Path, target: Path) -> subprocess.CompletedProcess:
        event = {"cwd": str(cwd), "tool_name": "Edit", "tool_input": {"file_path": str(target)}}
        return subprocess.run([sys.executable, str(GUARD), "pre"], input=json.dumps(event), capture_output=True, text=True)

    def test_a_crafted_git_file_pointing_nowhere_does_not_hide_the_repo(self) -> None:
        (self.other / "data/.git").write_text("gitdir: nowhere", encoding="utf-8")
        result = self.pre(self.session, self.other / "data/x.csv")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)

    def test_a_crafted_git_file_pointing_at_the_sessions_repo_does_not_hide_the_repo(self) -> None:
        (self.other / "data/.git").write_text(f"gitdir: {self.session / '.git'}", encoding="utf-8")
        result = self.pre(self.session, self.other / "data/x.csv")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)

    def test_a_stray_git_dir_with_head_does_not_hide_the_repo(self) -> None:
        (self.other / "data/.git").mkdir()
        (self.other / "data/.git/HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
        result = self.pre(self.session, self.other / "data/x.csv")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_the_superprojects_rules_apply_inside_a_nested_repo(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
        mod = self.make_repo(sup / "mod", None)
        blocked = self.pre(mod, mod / "x.py")
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertIn("protected pattern", blocked.stderr)

    def test_the_superprojects_rules_apply_inside_a_submodule_with_a_git_file(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
        mod = sup / "mod"
        mod.mkdir()
        git(mod, "init", "-q", "-b", "main", "--separate-git-dir", str(self.base / "mod-gitdir"))
        self.assertTrue((mod / ".git").is_file())
        self.assertEqual(self.pre(mod, mod / "x.py").returncode, 2)

    def test_an_allowed_file_in_a_nested_repo_stays_allowed(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/secret/**"]})
        mod = self.make_repo(sup / "mod", None)
        result = self.pre(mod, mod / "x.py")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_nested_repos_own_rules_and_the_superprojects_both_apply(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
        mod = self.make_repo(sup / "mod", {"protected": ["y/**"]})
        (mod / "y").mkdir()
        self.write_config(sup, {"protected": ["mod/keep/**"]})
        self.assertEqual(self.pre(mod, mod / "y/a.txt").returncode, 2)
        self.assertEqual(self.pre(mod, mod / "keep/a.txt").returncode, 2)
        self.assertEqual(self.pre(mod, mod / "free/a.txt").returncode, 0)

    def test_a_broken_config_in_an_enclosing_repo_is_reported(self) -> None:
        sup = self.make_repo(self.base / "sup", "{not json")
        mod = self.make_repo(sup / "mod", None)
        result = self.pre(mod, mod / "x.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn((sup / ".claude/guardrails.json").as_posix(), result.stderr)
        exempt = self.pre(mod, sup / ".claude/guardrails.json")
        self.assertEqual(exempt.returncode, 0, exempt.stderr)

    def test_a_repo_under_a_folder_that_is_not_a_repo_is_not_over_blocked(self) -> None:
        plain = self.base / "plain-data"
        plain.mkdir()
        inner = self.make_repo(plain / "inner", {"protected": ["secret/**"]})
        self.assertEqual(self.pre(inner, inner / "src/a.py").returncode, 0)
        self.assertEqual(self.pre(self.session, inner / "src/a.py").returncode, 0)
        self.assertEqual(self.pre(self.session, inner / "secret/a.py").returncode, 2)


    def commit_all(self, repo: Path) -> None:
        (repo / "README").write_text("x", encoding="utf-8")
        git(repo, "add", "README")
        git(repo, "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "base")

    def make_claude_worktree(self, main_config: object, worktree_config: object | None) -> Path:
        """Claude Code's layout: a linked worktree under <main>/.claude/worktrees/<name>."""
        main = self.make_repo(self.base / "main", main_config)
        self.commit_all(main)
        tree = main / ".claude/worktrees/agent-1"
        git(main, "worktree", "add", "-q", "--detach", str(tree))
        if worktree_config is not None:
            self.write_config(tree, worktree_config)
        return tree

    def test_a_claude_code_worktree_is_not_judged_by_the_main_checkouts_path_of_it(self) -> None:
        tree = self.make_claude_worktree({"protected": [".claude/*"]}, {"protected": ["data/**"]})
        result = self.pre(tree, tree / "src/a.py")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_broken_main_config_does_not_block_a_worktree_with_its_own_valid_one(self) -> None:
        tree = self.make_claude_worktree("{not json", {"protected": ["data/**"]})
        result = self.pre(tree, tree / "src/a.py")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_protected_file_in_a_claude_code_worktree_is_still_blocked_by_its_own_config(self) -> None:
        tree = self.make_claude_worktree({"protected": [".claude/*"]}, {"protected": ["data/**"]})
        self.assertEqual(self.pre(tree, tree / "data/x.csv").returncode, 2)

    def test_a_protected_file_in_a_claude_code_worktree_is_still_blocked_by_the_fallback_config(self) -> None:
        tree = self.make_claude_worktree({"protected": [".claude/*", "data/**"]}, None)
        self.assertEqual(self.pre(tree, tree / "data/x.csv").returncode, 2)
        self.assertEqual(self.pre(tree, tree / "src/a.py").returncode, 0)

    def test_a_crafted_git_file_pointing_at_the_repos_own_git_dir_does_not_drop_the_repo(self) -> None:
        (self.other / "data/.git").write_text(f"gitdir: {self.other / '.git'}", encoding="utf-8")
        self.assertEqual(self.pre(self.session, self.other / "data/x.csv").returncode, 2)

    def test_a_crafted_worktree_admin_dir_without_a_back_link_does_not_drop_the_repo(self) -> None:
        admin = self.other / ".git/worktrees/x"
        admin.mkdir(parents=True)
        (admin / "commondir").write_text("../..", encoding="utf-8")
        (admin / "gitdir").write_text(str(self.base / "somewhere/.git"), encoding="utf-8")
        (self.other / "data/.git").write_text(f"gitdir: {admin}", encoding="utf-8")
        self.assertEqual(self.pre(self.session, self.other / "data/x.csv").returncode, 2)

    def fake_worktree(self, folder: Path, common: Path) -> None:
        """Files written outside any .git dir that look like a linked worktree of the repo whose git dir is `common`."""
        admin = folder / "admin"
        admin.mkdir(parents=True)
        (folder / ".git").write_text(f"gitdir: {admin}", encoding="utf-8")
        (admin / "commondir").write_text(str(common), encoding="utf-8")
        (admin / "gitdir").write_text(str(folder / ".git"), encoding="utf-8")

    def test_a_fake_worktree_in_an_unprotected_folder_does_not_drop_the_repo(self) -> None:
        self.write_config(self.other, {"protected": ["free/sub/**"]})
        (self.other / "free/sub").mkdir(parents=True)
        self.fake_worktree(self.other / "free", self.other / ".git")
        self.assertEqual(self.pre(self.session, self.other / "free/sub/x").returncode, 2)

    def test_a_fake_worktree_in_a_nested_repo_does_not_drop_the_superproject(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
        mod = self.make_repo(sup / "mod", None)
        (mod / "x").mkdir()
        (mod / "y").mkdir()
        self.fake_worktree(mod / "x", sup / ".git")
        self.assertEqual(self.pre(mod, mod / "x/a.py").returncode, 2)
        self.assertEqual(self.pre(mod, mod / "y/a.py").returncode, 2)

    def test_only_a_real_linked_worktree_counts_as_one(self) -> None:
        guard = load_guard()
        main = self.make_repo(self.base / "main", None)
        self.commit_all(main)
        common = main / ".git"

        def real() -> Path:
            tree = main / ".claude/worktrees/real"
            git(main, "worktree", "add", "-q", "--detach", str(tree))
            return tree

        def fake_outside() -> Path:
            self.fake_worktree(self.base / "f1", common)
            return self.base / "f1"

        def folder_named_worktrees_elsewhere() -> Path:
            folder = self.base / "f2"
            admin = self.base / "worktrees" / "x"
            admin.mkdir(parents=True)
            folder.mkdir()
            (folder / ".git").write_text(f"gitdir: {admin}", encoding="utf-8")
            (admin / "commondir").write_text(str(common), encoding="utf-8")
            (admin / "gitdir").write_text(str(folder / ".git"), encoding="utf-8")
            return folder

        def common_without_head() -> Path:
            folder, headless = self.base / "f3", self.base / "headless"
            (headless / "worktrees/x").mkdir(parents=True)
            folder.mkdir()
            (folder / ".git").write_text(f"gitdir: {headless / 'worktrees/x'}", encoding="utf-8")
            (headless / "worktrees/x/commondir").write_text("../..", encoding="utf-8")
            (headless / "worktrees/x/gitdir").write_text(str(folder / ".git"), encoding="utf-8")
            return folder

        def back_link_mismatch() -> Path:
            folder, admin = self.base / "f4", common / "worktrees/y"
            admin.mkdir(parents=True)
            folder.mkdir()
            (folder / ".git").write_text(f"gitdir: {admin}", encoding="utf-8")
            (admin / "commondir").write_text("../..", encoding="utf-8")
            (admin / "gitdir").write_text(str(self.base / "elsewhere/.git"), encoding="utf-8")
            return folder

        def admin_under_another_name() -> Path:
            folder, admin = self.base / "f5", common / "modules/x"
            admin.mkdir(parents=True)
            folder.mkdir()
            (folder / ".git").write_text(f"gitdir: {admin}", encoding="utf-8")
            (admin / "commondir").write_text("../..", encoding="utf-8")
            (admin / "gitdir").write_text(str(folder / ".git"), encoding="utf-8")
            return folder

        def absorbed_submodule() -> Path:
            sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
            (sup / ".git/modules/mod").mkdir(parents=True)
            (sup / ".git/modules/mod/HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
            (sup / "mod").mkdir()
            (sup / "mod/.git").write_text("gitdir: ../.git/modules/mod", encoding="utf-8")
            return sup / "mod"

        for name, build, counts in (("real worktree", real, True), ("fake outside .git", fake_outside, False),
                                    ("worktrees folder not in the common dir", folder_named_worktrees_elsewhere, False),
                                    ("common dir without HEAD", common_without_head, False),
                                    ("back-link mismatch", back_link_mismatch, False),
                                    ("admin dir not under worktrees", admin_under_another_name, False),
                                    ("absorbed submodule", absorbed_submodule, False)):
            with self.subTest(case=name):
                found = guard.linked_common_dir(build())
                if counts:
                    self.assertIsNotNone(found)
                    self.assertTrue(guard.same_dir(found, common))
                else:
                    self.assertIsNone(found)

    def test_a_submodule_with_an_absorbed_git_dir_keeps_the_superprojects_rules(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
        (sup / ".git/modules/mod").mkdir(parents=True)
        (sup / ".git/modules/mod/HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
        (sup / "mod").mkdir()
        (sup / "mod/.git").write_text("gitdir: ../.git/modules/mod", encoding="utf-8")
        self.assertEqual(self.pre(sup / "mod", sup / "mod/x.py").returncode, 2)

    def test_a_link_into_a_nested_repo_is_judged_by_the_superproject_too(self) -> None:
        sup = self.make_repo(self.base / "sup", {"protected": ["mod/**"]})
        mod = self.make_repo(sup / "mod", None)
        (mod / "sub").mkdir()
        make_link(self.session / "link", mod / "sub")
        result = self.pre(self.session, self.session / "link/x")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("protected pattern", result.stderr)

    def test_the_git_toplevel_of_a_repo_with_core_worktree_is_checked(self) -> None:
        tree = self.base / "elsewhere"
        tree.mkdir()
        self.write_config(tree, {"protected": ["*.py"]})
        repo = self.make_repo(self.base / "gitonly", None)
        git(repo, "config", "core.worktree", str(tree))
        result = self.pre(self.session, repo / "x.py")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_a_huge_git_file_is_not_read_whole(self) -> None:
        guard = load_guard()
        crafted = self.base / "crafted"
        crafted.mkdir()
        (crafted / ".git").write_bytes(b"gitdir: x\n" + b"0" * 5_000_000)
        original = Path.read_bytes
        Path.read_bytes = lambda self: (_ for _ in ()).throw(AssertionError("read the whole .git file"))
        try:
            self.assertTrue(guard.is_repo(crafted))
        finally:
            Path.read_bytes = original


class NeverCrashesTest(unittest.TestCase):
    """Random hostile input drives every mode in-process: the exit code is 0 or 2, never an exception.

    Seed with GUARD_FUZZ_SEED, length with GUARD_FUZZ_ITERATIONS (a failure prints the seed and the case)."""

    def test_random_events_never_crash(self) -> None:
        seed = int(os.environ.get("GUARD_FUZZ_SEED", "20261215"))
        iterations = int(os.environ.get("GUARD_FUZZ_ITERATIONS", "300"))
        rng = random.Random(seed)
        guard = load_guard()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "repo"
            (project / ".claude").mkdir(parents=True)
            (project / "src").mkdir()
            git(project, "init", "-q", "-b", "main")
            git(project, "config", "user.email", "t@example.com")
            git(project, "config", "user.name", "t")
            (project / "f.txt").write_text("x", encoding="utf-8")
            git(project, "add", "f.txt")
            git(project, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "base")
            plain = Path(tmp) / "plain"
            plain.mkdir()
            (project / "nested/deep").mkdir(parents=True)  # a nested repo: a crafted .git file, and a stray .git dir
            (project / "nested/.git").write_text("gitdir: nowhere", encoding="utf-8")
            (project / "nested/deep/.git").mkdir()
            configs = [
                json.dumps({"protected": ["data/**", ".env"], "lint": {"*.py": "ruff {file}"}}).encode(),
                b"\xef\xbb\xbf" + json.dumps({"protected": ["data/**"]}).encode(),
                b"{not json", b"[]", b'{"protected": "data"}', b'{"lint": {"*.py": "a \\"b"}}',
                json.dumps({"review_gate": {"base": "main"}}).encode(), json.dumps({"review_gate": 3}).encode(),
                b"", b"\xff\xfe", json.dumps({"_note": 1, "extra": 2}).encode(),
            ]
            cwds = [str(project), str(project / "src"), str(project / "nested"), str(project / "gone"), str(project / "f.txt"),
                    "::|?*", "", 5, None, str(plain), "\\\\?\\" + str(project),
                    "CON", "\\\\.\\PhysicalDrive0", "\\\\.\\pipe\\x"]
            targets = [
                "src/a.py", "data/x.csv", str(project / "data/x.csv"), str(project / "nested/deep/x.py"), str(project / "nested/y.py"), str(project / ".claude/guardrails.json"),
                "//?/" + str(project), "\\\\?\\" + str(project / "src/a.py"), "x" * 5000, "dữ liệu/ñ.py",
                "Q:\\nope\\a.py", "CON", "NUL", "src/aux.txt", "\\\\.\\PhysicalDrive0", "\\\\.\\pipe\\x", "/nope/\u2603.py", "..", ".", "a/../../b", str(plain / ".env"), 7, ["a"], None, "",
            ]
            for number in range(iterations):
                mode = rng.choice(["pre", "post", "stop"])
                event: dict = {"hook_event_name": "x"}
                cwd = rng.choice(cwds)
                if cwd is not None:
                    event["cwd"] = cwd
                key = rng.choice(["file_path", "notebook_path"])
                tool_input = rng.choice([{key: rng.choice(targets)}, {}, [], "s", None])
                if tool_input is not None:
                    event["tool_input"] = tool_input
                if rng.random() < 0.2:
                    event["stop_hook_active"] = rng.choice([True, False, "yes"])
                (project / ".claude/guardrails.json").write_bytes(rng.choice(configs))
                if rng.random() < 0.5:
                    os.environ["CLAUDE_PROJECT_DIR"] = rng.choice([str(project), str(plain), str(project / "gone"), ""])
                else:
                    os.environ.pop("CLAUDE_PROJECT_DIR", None)
                stdin, stderr = sys.stdin, sys.stderr
                sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event, ensure_ascii=False).encode("utf-8")))
                sys.stderr = io.StringIO()
                try:
                    code = guard.main(["guard.py", mode])
                    message = sys.stderr.getvalue()
                except BaseException as error:  # noqa: BLE001 - the point is to catch everything
                    code, message = f"raised {error!r}", ""
                finally:
                    sys.stdin, sys.stderr = stdin, stderr
                    os.environ.pop("CLAUDE_PROJECT_DIR", None)
                self.assertIn(code, (0, 2), f"seed={seed} iteration={number} mode={mode} event={event!r} -> {code}\n{message}")


class UsageLogTest(unittest.TestCase):
    """`guard.py usage` appends one JSON line per Skill or Agent call to <git common dir>/kit-usage.jsonl when
    guardrails.json has "usage_log": true; `usage-report` counts them."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "repo"
        self.project.mkdir()
        git(self.project, "init", "-q", "-b", "main")
        (self.project / ".claude").mkdir()
        self.write_config({"usage_log": True})

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_config(self, config: dict) -> None:
        (self.project / ".claude/guardrails.json").write_text(json.dumps(config), encoding="utf-8")

    @property
    def log(self) -> Path:
        return Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "kit-usage.jsonl"

    def call(self, tool: str, name: str | None, **extra: str) -> subprocess.CompletedProcess:
        """The payloads observed with Claude Code 2.1.353: Skill has tool_input.skill, Agent has tool_input.subagent_type."""
        tool_input = {"skill": name} if tool == "Skill" else {"description": "d", "prompt": "p", "subagent_type": name}
        event = {"cwd": str(self.project), "session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": tool,
                 "tool_input": tool_input, "tool_use_id": "toolu_1", **extra}
        return subprocess.run([sys.executable, str(GUARD), "usage"], input=json.dumps(event), capture_output=True, text=True)

    def report(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(GUARD), "usage-report", *args], cwd=self.project, capture_output=True,
                              text=True, encoding="utf-8")

    def lines(self) -> list[dict]:
        text = self.log.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        return [json.loads(line) for line in text.splitlines()]

    def test_template_wires_usage_for_skill_and_agent(self) -> None:
        entries = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        found = [e for e in entries if e["matcher"] == "Skill|Agent"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["hooks"], [{"type": "command", "command": 'python "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py" usage; exit $LASTEXITCODE'}])

    def test_off_by_default_writes_nothing(self) -> None:
        for config in ({}, {"usage_log": False}):
            self.write_config(config)
            result = self.call("Skill", "kit:tdd")
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
            self.assertFalse(self.log.exists())

    def test_invalid_type_is_exit_1_and_never_blocks(self) -> None:
        for bad in ("yes", 1, {}, None):
            self.write_config({"usage_log": bad})
            result = self.call("Skill", "kit:tdd")
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("usage_log", result.stderr)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1)
            self.assertFalse(self.log.exists())

    def test_any_invalid_config_is_exit_1_in_usage_but_2_elsewhere(self) -> None:
        self.write_config({"lint": ["ruff"]})
        self.assertEqual(self.call("Skill", "kit:tdd").returncode, 1)
        event = {"cwd": str(self.project), "tool_name": "Edit", "tool_input": {"file_path": str(self.project / "a.py")}}
        result = subprocess.run([sys.executable, str(GUARD), "pre"], input=json.dumps(event), capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)

    def test_non_string_tool_name_or_cwd_writes_nothing_exit_1(self) -> None:
        for event in ({"tool_name": 5, "tool_input": {}}, {"tool_name": None}, {"tool_name": ["Skill"]},
                      {"tool_name": "Skill", "cwd": 7}, {"tool_name": "Skill", "cwd": ["x"]}):
            event = {"cwd": str(self.project), **event}
            result = subprocess.run([sys.executable, str(GUARD), "usage"], input=json.dumps(event), capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, event)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1)
            self.assertFalse(self.log.exists())

    def test_hostile_names_round_trip_and_report_exits_0(self) -> None:
        names = ["a\u2028b", "a\u0085b", "a\x00b", "\ud800", "x\ud83dy", "a\r\nb", "\u00e9\u1ec7", "z" * 100000, "", "a\x0bb\x0cc\x1c"]
        for number, name in enumerate(names):
            self.write_config({"usage_log": True})
            event = {"cwd": str(self.project), "session_id": "s\u2028", "tool_name": "Agent", "agent_id": "q\u0085",
                     "tool_input": {"subagent_type": name}}
            result = subprocess.run([sys.executable, str(GUARD), "usage"], input=json.dumps(event).encode("utf-8", "surrogatepass"),
                                    capture_output=True)
            self.assertEqual(result.returncode, 0, (name[:20], result.stderr))
        data = self.log.read_bytes()
        data.decode("ascii")  # plain ASCII: no separator any reader could split on
        self.assertEqual(len(data.split(b"\n")), len(names) + 1)
        self.assertEqual([json.loads(line)["name"] for line in data.decode("ascii").split("\n")[:-1]], names)
        self.assertEqual(self.report().returncode, 0)

    def test_parallel_calls_lose_and_tear_nothing(self) -> None:
        total, width = 60, 6
        event = lambda i: json.dumps({"cwd": str(self.project), "session_id": f"s{i}", "tool_name": "Agent",
                                      "tool_input": {"subagent_type": "kit:" + "x" * (i % 7) * 40 + str(i)},
                                      "agent_id": "a" * (i % 5 * 30)}).encode()
        def one(i: int) -> int:
            return subprocess.run([sys.executable, str(GUARD), "usage"], input=event(i), capture_output=True).returncode
        with ThreadPoolExecutor(width) as pool:
            codes = list(pool.map(one, range(total)))
        self.assertEqual(set(codes), {0})
        lines = self.log.read_text(encoding="utf-8").split("\n")
        self.assertEqual(lines.pop(), "")
        self.assertEqual(sorted(json.loads(line)["session_id"] for line in lines), sorted(f"s{i}" for i in range(total)))
        self.assertEqual(self.report().returncode, 0)

    def test_a_lock_held_too_long_is_exit_1_and_nothing_torn(self) -> None:
        guard = load_guard()
        lock = self.log.with_suffix(".lock")
        lock.parent.mkdir(exist_ok=True)
        with lock.open("a+b") as held:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            started = time.monotonic()
            result = self.call("Skill", "kit:tdd")
            waited = time.monotonic() - started
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)
        self.assertIn("lock", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertGreaterEqual(guard.LOCK_WAIT_S, 1)
        self.assertGreaterEqual(waited, 1.5)

    def test_skill_call_is_one_json_line(self) -> None:
        result = self.call("Skill", "kit:tdd")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        (entry,) = self.lines()
        self.assertEqual({k: entry[k] for k in ("tool", "name", "session_id")}, {"tool": "Skill", "name": "kit:tdd", "session_id": "s1"})
        self.assertNotIn("agent_id", entry)
        self.assertRegex(entry["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|\+00:00)$")

    def test_agent_call_logs_subagent_type(self) -> None:
        self.call("Agent", "Explore")
        (entry,) = self.lines()
        self.assertEqual((entry["tool"], entry["name"]), ("Agent", "Explore"))

    def test_subagent_call_carries_agent_id(self) -> None:
        self.call("Skill", "kit:tdd", agent_id="a7354ec2df058da5f", agent_type="general-purpose")
        (entry,) = self.lines()
        self.assertEqual(entry["agent_id"], "a7354ec2df058da5f")

    def test_two_calls_two_lines(self) -> None:
        self.call("Skill", "kit:tdd")
        self.call("Agent", "kit:builder")
        self.assertEqual([(e["tool"], e["name"]) for e in self.lines()], [("Skill", "kit:tdd"), ("Agent", "kit:builder")])

    def test_works_from_a_subfolder_and_a_worktree_shares_the_log(self) -> None:
        git(self.project, "config", "user.email", "t@example.com")
        git(self.project, "config", "user.name", "t")
        git(self.project, "add", ".claude/guardrails.json")
        git(self.project, "commit", "-q", "-m", "x")
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree))
        event = {"cwd": str(tree), "session_id": "s2", "tool_name": "Skill", "tool_input": {"skill": "a"}}
        subprocess.run([sys.executable, str(GUARD), "usage"], input=json.dumps(event), capture_output=True, text=True)
        self.assertEqual([e["session_id"] for e in self.lines()], ["s2"])

    def test_write_failure_is_exit_1_with_one_line(self) -> None:
        self.log.mkdir()  # a directory where the file should be
        result = self.call("Skill", "kit:tdd")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)
        self.assertIn("kit-usage.jsonl", result.stderr)

    def test_no_git_dir_is_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as bare:
            (Path(bare) / ".claude").mkdir()
            (Path(bare) / ".claude/guardrails.json").write_text('{"usage_log": true}', encoding="utf-8")
            event = {"cwd": bare, "session_id": "s", "tool_name": "Skill", "tool_input": {"skill": "a"}}
            env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(Path(bare).parent)}
            result = subprocess.run([sys.executable, str(GUARD), "usage"], input=json.dumps(event), capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)

    def test_unreadable_event_is_exit_1_not_2(self) -> None:
        result = subprocess.run([sys.executable, str(GUARD), "usage"], input="not json", capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)

    def test_report_counts_descending(self) -> None:
        for name in ("a", "b", "b", "c", "c", "c"):
            self.call("Skill", name)
        self.call("Agent", "b")
        result = self.report()
        self.assertEqual(result.returncode, 0)
        self.assertEqual([line.split("\t") for line in result.stdout.splitlines()],
                         [["3", "Skill", "c"], ["2", "Skill", "b"], ["1", "Agent", "b"], ["1", "Skill", "a"]])

    def test_report_since_filters_by_date(self) -> None:
        self.log.write_text(
            '{"ts":"2026-01-01T00:00:00+00:00","tool":"Skill","name":"old","session_id":"s"}\n'
            '{"ts":"2026-06-01T00:00:00+00:00","tool":"Skill","name":"new","session_id":"s"}\n', encoding="utf-8")
        result = self.report("--since", "2026-03-01")
        self.assertEqual(result.stdout.splitlines(), ["1\tSkill\tnew"])
        self.assertEqual(self.report("--since", "March").returncode, 1)

    def test_report_without_a_log_is_a_note(self) -> None:
        result = self.report()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1)
        self.assertIn("kit-usage.jsonl", result.stdout)

    def test_report_reads_a_bom_and_skips_blank_lines(self) -> None:
        record = '{"ts":"2026-06-01T00:00:00+00:00","tool":"Skill","name":"a","session_id":"s"}\n'
        self.log.write_bytes(b"\xef\xbb\xbf" + record.encode() + b"\n  \n" + record.encode() + b"\r\n\n")
        result = self.report()
        self.assertEqual((result.returncode, result.stdout.splitlines()), (0, ["2\tSkill\ta"]))

    def test_report_does_not_split_on_unicode_line_separators(self) -> None:
        self.log.write_text('{"ts":"2026-06-01T00:00:00+00:00","tool":"Skill","name":"a\u2028b","session_id":"s"}\n', encoding="utf-8")
        result = self.report()
        self.assertEqual((result.returncode, result.stdout.split("\n")), (0, ["1\tSkill\ta\u2028b", ""]))

    def test_report_names_the_malformed_line(self) -> None:
        self.call("Skill", "a")
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write("{broken\n")
        self.call("Skill", "b")
        result = self.report()
        self.assertEqual(result.returncode, 1)
        self.assertIn("line 2", result.stderr)


class EntryPointTest(unittest.TestCase):
    """An exception nobody foresaw still blocks: exit 1 would let the tool call through."""

    def test_unforeseen_exception_fails_closed(self) -> None:
        guard = load_guard()

        def boom(argv: list[str]) -> int:
            raise KeyError("unforeseen")

        original, guard.main = guard.main, boom
        stderr, sys.stderr = sys.stderr, io.StringIO()
        try:
            code = guard.run(["guard.py", "pre"])
            message = sys.stderr.getvalue()
        finally:
            guard.main, sys.stderr = original, stderr
        self.assertEqual(code, 2)
        self.assertIn("internal error", message)
        self.assertIn("unforeseen", message)

    def test_usage_error_keeps_its_exit_code(self) -> None:
        guard = load_guard()
        stderr, sys.stderr = sys.stderr, io.StringIO()
        try:
            code = guard.run(["guard.py", "nope"])
        finally:
            sys.stderr = stderr
        self.assertEqual(code, 1)


class ClosedStreamTest(unittest.TestCase):
    """A closed stdin, stdout or stderr (Python then has sys.stdin/stdout/stderr = None) must not turn a block into
    exit 1 (fail-open) or make `usage` exit 2. The child sets the stream to None the way Python does for a closed
    fd, then runs guard.py as __main__, so it behaves the same on Windows and POSIX (a real `>&-` was checked by hand)."""

    LAUNCHER = ("import runpy, sys\n"
                "guard, mode, closed = sys.argv[1:4]\n"
                "for name in closed.split(','):\n"
                "    setattr(sys, name, None)\n"
                "sys.argv = ['guard.py', mode]\n"
                "runpy.run_path(guard, run_name='__main__')\n")

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        git(self.project, "init", "-q")
        (self.project / ".claude").mkdir()
        (self.project / ".claude/guardrails.json").write_text(
            json.dumps({"protected": ["data/**"], "usage_log": True}), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_guard(self, mode: str, closed: str, event: dict | None) -> subprocess.CompletedProcess:
        stdin = None if "stdin" in closed else json.dumps(event)
        return subprocess.run([sys.executable, "-c", self.LAUNCHER, str(GUARD), mode, closed], input=stdin,
                              capture_output=True, text=True, cwd=self.project)

    def event(self, mode: str) -> dict:
        if mode == "usage":
            return {"cwd": str(self.project), "tool_name": "Skill", "tool_input": {"skill": "kit:tdd"}}
        return {"cwd": str(self.project), "tool_input": {"file_path": str(self.project / "data/x.csv")}}

    def test_protected_path_still_blocks_with_stdout_or_stderr_closed(self) -> None:
        for closed in ("stdout", "stderr", "stdout,stderr"):
            with self.subTest(closed=closed):
                result = self.run_guard("pre", closed, self.event("pre"))
                self.assertEqual(result.returncode, 2, result.stderr)

    def test_post_and_stop_never_exit_1_with_stdout_or_stderr_closed(self) -> None:
        for mode in ("post", "stop"):
            for closed in ("stdout", "stderr"):
                with self.subTest(mode=mode, closed=closed):
                    result = self.run_guard(mode, closed, self.event(mode))
                    self.assertIn(result.returncode, (0, 2), result.stderr)

    def test_closed_stdin_is_an_unreadable_event(self) -> None:
        for mode in ("pre", "post", "stop"):
            with self.subTest(mode=mode):
                self.assertEqual(self.run_guard(mode, "stdin", None).returncode, 2)
        result = self.run_guard("usage", "stdin", None)
        self.assertEqual(result.returncode, 1, result.stderr)

    def test_usage_never_exits_2_with_any_stream_closed(self) -> None:
        for closed in ("stdin", "stdout", "stderr", "stdin,stdout,stderr"):
            with self.subTest(closed=closed):
                result = self.run_guard("usage", closed, self.event("usage"))
                self.assertIn(result.returncode, (0, 1), result.stderr)


class WorktreeLayoutTest(unittest.TestCase):
    """The main checkout is found from git's own worktree list, never guessed from the git dir's location."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def configure(self, repo: Path) -> None:
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "commit.gpgsign", "false")

    def stray_config(self, directory: Path) -> None:
        (directory / ".claude").mkdir(parents=True)
        (directory / ".claude/guardrails.json").write_text(json.dumps({"protected": ["data/**"]}), encoding="utf-8")

    def pre(self, cwd: Path) -> subprocess.CompletedProcess:
        event = {"cwd": str(cwd), "tool_input": {"file_path": str(cwd / "data/x.csv")}}
        return subprocess.run([sys.executable, str(GUARD), "pre"], input=json.dumps(event), capture_output=True, text=True)

    def test_separate_git_dir_never_reads_a_config_beside_the_git_dir(self) -> None:
        work, gitdir = self.base / "work", self.base / "store" / "gd"
        gitdir.parent.mkdir()
        git(self.base, "init", "-q", "--separate-git-dir", str(gitdir), str(work))
        self.configure(work)
        git(work, "commit", "-q", "--allow-empty", "-m", "x")
        tree = self.base / "tree"
        git(work, "worktree", "add", "-q", "--detach", str(tree))
        self.stray_config(gitdir.parent)
        self.stray_config(gitdir)
        self.assertEqual(self.pre(tree).returncode, 0)

    def test_bare_repo_worktree_has_no_fallback(self) -> None:
        source = self.base / "source"
        source.mkdir()
        git(source, "init", "-q", "-b", "main")
        self.configure(source)
        git(source, "commit", "-q", "--allow-empty", "-m", "x")
        bare = self.base / "store" / "bare.git"
        bare.parent.mkdir()
        git(self.base, "clone", "-q", "--bare", str(source), str(bare))
        tree = self.base / "tree"
        git(bare, "worktree", "add", "-q", "--detach", str(tree))
        self.stray_config(bare.parent)
        self.stray_config(bare)
        self.assertEqual(self.pre(tree).returncode, 0)

    def test_normal_worktree_uses_the_main_checkouts_config(self) -> None:
        main = self.base / "main"
        main.mkdir()
        git(main, "init", "-q", "-b", "main")
        self.configure(main)
        git(main, "commit", "-q", "--allow-empty", "-m", "x")
        self.stray_config(main)
        tree = self.base / "tree"
        git(main, "worktree", "add", "-q", "--detach", str(tree))
        self.assertEqual(self.pre(tree).returncode, 2)


if __name__ == "__main__":
    unittest.main()
