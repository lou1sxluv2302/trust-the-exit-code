"""Replays how the base of tests/test_prose_gate_tool_inputs.py is chosen and how INTENDED entries are judged, on
throwaway git repos with a stand-in guard file (`guard.txt`: `text=..`, `args=..`; the field that differs is the "field"
of a difference). The real `compare` (the whole verdict flow of the real test: `choose_base`, `split_intended`, the records'
diff, `judge`) runs; only the record of the gate is replaced by the file's lines.

Why: review round 2 found two ways a declared gate change went red or an old entry came back to life, and neither
shows on the branch. Each way of getting a change onto main is replayed here, and for each the verdict is taken on the
branch (base: merge-base with main, and `KIT_GUARD_BASE` as a pull request sets it) and on main after the merge (base:
`KIT_GUARD_BASE` = the pre-push main, which is what a push event's `before` gives; unset with origin/main still at the
pre-push main, a local run before the push; unset after the push, nothing to compare).

Declared changes are green everywhere, an undeclared one is red, an entry for an earlier base never comes back.
Two more are replayed: HEAD behind the base compares nothing, and a diverged base is judged from the fork point.
One limit is replayed and expected red: a branch merged after main moved on, with the entry still written against the
old fork point (the entry is inert on main, so the change shows as undeclared until it is rewritten)."""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_prose_gate_tool_inputs as inputs  # noqa: E402

KEY = "r"


class Repo:
    def __init__(self, folder: Path) -> None:
        self.path = folder
        self.git = inputs.git_runner(folder)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.counter = 0
        self.values = {"text": "0", "args": "0"}

    def commit(self, message: str, **changes: str) -> str:
        """A commit on the checked-out branch; `changes` set guard fields, none changes an unrelated file only."""
        self.values.update(changes)
        (self.path / "guard.txt").write_text("".join(f"{k}={v}\n" for k, v in sorted(self.values.items())), encoding="utf-8")
        self.counter += 1
        (self.path / "other.txt").write_text(f"{self.counter}\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def checkout(self, ref: str, *, detach: bool = False) -> None:
        self.git("checkout", "-q", *(["--detach"] if detach else []), ref)
        self.values = self.guard_at("HEAD")

    def guard_at(self, ref: str) -> dict[str, str]:
        text = self.git("show", f"{ref}:guard.txt")
        return dict(line.split("=", 1) for line in text.splitlines())

    def verdict(self, head: str, main: str, origin: str, env: str | None, entries) -> tuple[bool, str]:
        """(green, how): what the test would say with HEAD at `head`, local main at `main`, origin/main at `origin`."""
        self.git("checkout", "-q", "--detach", head)
        self.git("update-ref", "refs/heads/main", main)
        self.git("update-ref", "refs/remotes/origin/main", origin)

        def record_at(base: str | None) -> dict:
            """The stand-in record of the gate: one run whose fields are the lines of guard.txt at `base` (None: HEAD)."""
            values = self.guard_at(head if base is None else base)
            return {(KEY, "lf"): {"code": 0, "runs": [dict(sorted(values.items()))]}}

        v = inputs.compare(self.git, head, env, entries, record_at)
        return (not v.unexpected and not v.unused), f"{v.how}; unexpected {v.unexpected}, unused {[u[:2] for u in v.unused]}"


def entry(base: str, field: str = "text"):
    return (KEY, field, "the change means it", base)


class Replay(unittest.TestCase):
    matrix: list[str] = []

    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="gate-replay-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.repo = Repo(self.folder)
        self.repo.commit("guard v0")
        self.p = self.repo.commit("unrelated")  # main, pushed: the fork point and the pre-push main
        self.repo.git("checkout", "-q", "-b", "feature")

    def check(self, name: str, head: str, main: str, origin: str, env: str | None, entries, green: bool, where: str) -> None:
        got, how = self.repo.verdict(head, main, origin, env, entries)
        line = f"{name:34} {where:34} {'green' if got else 'red':5} (expected {'green' if green else 'red'})  {how}"
        Replay.matrix.append(line)
        print(line, file=sys.stderr)
        self.assertEqual(green, got, line)

    def everywhere(self, name: str, branch_tip: str, merged: str, entries, *, green=True, fork=None, event_before=None) -> None:
        """The branch with the merge-base and with a pull request's base sha; main after the merge with the pre-push main
        as `before`, unset before the push, and unset after the push."""
        fork = fork or self.p
        before = event_before or fork
        self.check(name, branch_tip, before, before, None, entries, green, "branch, merge-base")
        self.check(name, branch_tip, before, before, before, entries, green, "branch, KIT_GUARD_BASE=base.sha")
        self.check(name, merged, merged, before, before, entries, green, "main, KIT_GUARD_BASE=event.before")
        self.check(name, merged, merged, before, None, entries, green, "main, unset, before the push")
        self.check(name, merged, merged, merged, None, entries, True, "main, unset, after the push")
        self.check(name, merged, merged, before, inputs.ZEROS, entries, green, "main, zeros (new branch)")

    def test_a_single_commit_fast_forward(self) -> None:
        b = self.repo.commit("gate change", text="1")
        self.everywhere("a single commit ff", b, b, [entry(self.p)])

    def test_b_two_commits_fast_forward(self) -> None:
        self.repo.commit("gate change 1", text="1")
        b = self.repo.commit("gate change 2", text="2")
        self.everywhere("b two commits ff", b, b, [entry(self.p)])

    def test_c_rebase_merge_after_main_moved_and_the_entry_rewritten(self) -> None:
        self.repo.checkout("main")
        p2 = self.repo.commit("main moved on")
        self.repo.checkout("feature")
        self.repo.git("reset", "-q", "--hard", p2)
        self.repo.values = self.repo.guard_at("HEAD")
        self.repo.commit("gate change 1", text="1")
        b = self.repo.commit("gate change 2", text="2")
        self.repo.checkout("main")  # the rebase merge: the same changes again, new commits on main
        self.repo.commit("gate change 1 (rebased)", text="1")
        m = self.repo.commit("gate change 2 (rebased)", text="2")
        self.assertNotEqual(b, m)
        self.everywhere("c rebase-merge", b, m, [entry(p2)], fork=p2)

    def test_c2_rebase_merge_after_main_moved_the_entry_not_rewritten_is_the_limit(self) -> None:
        b = self.repo.commit("gate change", text="1")
        self.repo.checkout("main")
        p2 = self.repo.commit("main moved on")
        m = self.repo.commit("gate change (rebased)", text="1")
        entries = [entry(self.p)]
        self.check("c2 stale entry (the limit)", b, self.p, self.p, None, entries, True, "branch, merge-base")
        self.check("c2 stale entry (the limit)", m, m, p2, p2, entries, False, "main, KIT_GUARD_BASE=event.before")
        self.check("c2 stale entry (the limit)", m, m, p2, None, entries, False, "main, unset, before the push")

    def test_d_squash_merge(self) -> None:
        self.repo.commit("gate change 1", text="1")
        b = self.repo.commit("gate change 2", text="2")
        self.repo.checkout("main")
        m = self.repo.commit("squashed", text="2")
        self.everywhere("d squash", b, m, [entry(self.p)])

    def test_e_merge_commit(self) -> None:
        self.repo.commit("gate change 1", text="1")
        b = self.repo.commit("gate change 2", text="2")
        self.repo.checkout("main")
        self.repo.git("merge", "-q", "--no-ff", "-m", "merge", "feature")
        m = self.repo.git("rev-parse", "HEAD")
        self.assertEqual(self.p, self.repo.git("rev-parse", "HEAD^1"))
        self.everywhere("e no-ff merge commit", b, m, [entry(self.p)])

    def test_f_a_revert_never_revives_an_old_entry(self) -> None:
        a = self.repo.commit("gate change", text="1")
        self.repo.checkout("main")
        self.repo.git("merge", "-q", "--ff-only", "feature")
        self.repo.commit("revert the gate change", text="0")
        r = self.repo.git("rev-parse", "HEAD")
        entries = [entry(self.p)]  # still there: the guard at r is byte-for-byte the guard at self.p
        self.assertEqual(self.repo.git("rev-parse", f"{r}:guard.txt"), self.repo.git("rev-parse", f"{self.p}:guard.txt"))
        # the revert itself is a gate change that nobody declared; the next, unrelated commit must not be affected by the old entry
        self.repo.checkout("feature")
        self.repo.git("reset", "-q", "--hard", r)
        self.repo.values = self.repo.guard_at("HEAD")
        u = self.repo.commit("unrelated")
        self.repo.checkout("main")
        mu = self.repo.commit("unrelated on main")
        self.everywhere("f revert then unrelated", u, mu, entries, fork=r, event_before=r)
        # and the old entry cannot hide a new undeclared change made against the same blob
        self.repo.checkout("feature")
        w = self.repo.commit("undeclared gate change", text="9")
        self.check("f old entry hides nothing", w, r, r, None, entries, False, "branch, merge-base")

    def test_g_an_undeclared_second_change_is_red(self) -> None:
        self.repo.commit("declared", text="1")
        b = self.repo.commit("undeclared", args="1")
        self.everywhere("g undeclared second change", b, b, [entry(self.p)], green=False)

    def test_h_a_declared_entry_nothing_uses_fails(self) -> None:
        b = self.repo.commit("unrelated")
        self.check("h unused entry", b, self.p, self.p, None, [entry(self.p)], False, "branch, merge-base")
        self.check("h entry for another base", b, self.p, self.p, None, [entry("a" * 40)], True, "branch, merge-base")

    def test_i_the_env_base_wins_over_the_merge_base(self) -> None:
        """KIT_GUARD_BASE is a different commit from the merge-base: the entry written against it applies, the one
        against the merge-base is inert. A flow that ignored the env would judge against the merge-base and go red."""
        c1 = self.repo.commit("gate change 1", text="1")
        c2 = self.repo.commit("gate change 2", args="2")
        self.check("i env wins", c2, self.p, self.p, c1, [entry(c1, "args")], True, "KIT_GUARD_BASE=first commit")
        self.check("i env wins", c2, self.p, self.p, c1, [entry(self.p, "args")], False, "entry for the merge-base is inert")
        self.check("i env ignored when unset", c2, self.p, self.p, None, [entry(c1, "args")], False, "merge-base, entry for c1 inert")

    def test_j_head_behind_the_base_compares_nothing(self) -> None:
        """KIT_GUARD_BASE is a commit HEAD is an ancestor of (a push that moved main backwards): the gate differs, but
        there is nothing to compare, so it is green even with an entry that nothing uses."""
        self.repo.git("checkout", "-q", "-b", "ahead")
        x = self.repo.commit("gate change on the base", text="1")
        self.check("j head behind the base", self.p, self.p, self.p, x, [], True, "KIT_GUARD_BASE ahead of HEAD")
        self.check("j head behind the base", self.p, self.p, self.p, x, [entry(x)], True, "entry for the base, inert")
        self.assertIn("behind", self.repo.verdict(self.p, self.p, self.p, x, [])[1])

    def test_k_a_diverged_base_is_judged_from_the_fork_point(self) -> None:
        """KIT_GUARD_BASE is a commit that is not an ancestor of HEAD: the gate is compared with the fork point, and the
        entry is keyed by the fork point. An entry keyed by the base is inert, so the change reads as undeclared."""
        self.repo.git("checkout", "-q", "-b", "other")
        x = self.repo.commit("gate change on the other side", text="1")
        self.repo.checkout("feature")
        y = self.repo.commit("our gate change", args="5")
        self.check("k diverged base", y, y, x, x, [entry(self.p, "args")], True, "entry keyed by the fork point")
        self.check("k diverged base", y, y, x, x, [entry(x, "args")], False, "entry keyed by the base")
        self.assertIn(f"fork point {self.p[:7]}", self.repo.verdict(y, y, x, x, [entry(self.p, "args")])[1])


if __name__ == "__main__":
    unittest.main()
