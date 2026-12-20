"""kit:vuln-scan's daily limit, replay, lock, one-time notices, force and all-packages modes, through the script's CLI."""
from __future__ import annotations

# Contract (docs/specs/vuln-response.md, "Daily limit and replay"; ticket 04): without --force the script replays the
# stored result (stdout, stderr, exit code) while the fingerprint (HEAD, hash of every file the scanner listed as a
# source, hash of the root osv-scanner.toml, UTC date) is unchanged and under 24 hours old; otherwise it scans and
# stores. --force and --all-packages always scan, take no lock and never read or write the stored result. A scan and the
# stored state sit under an exclusive lock with a bounded wait; a session that cannot take it reports "scan already
# running" (exit 2). A not-scanned reason prints once per fingerprint; --renotify prints it again.
# State lives in the git common directory: vuln-scan.json (result), vuln-scan.lock, vuln-scan-notified.json.

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
import git_env  # noqa: E402
from test_vuln_scan import SCRIPT, STUB, group, package, result  # noqa: E402

FINDING = {"results": [result("requirements.txt", [package(
    "urllib3", "1.23.0", [group(["GHSA-aaaa-aaaa-aaaa"], ["CVE-2020-0001", "GHSA-aaaa-aaaa-aaaa"])])])]}
CLEAN = {"results": []}
ALL_PACKAGES = {"results": [result("requirements.txt", [
    package("certifi", "2020.1.1", []),
    package("urllib3", "1.23.0", [group(["GHSA-aaaa-aaaa-aaaa"], ["GHSA-aaaa-aaaa-aaaa"])]),
]), result("sub/requirements.txt", [package("certifi", "2020.1.1", [])])]}

HOLDER = '''\
import os, sys, time
lock = open(sys.argv[1], "a+b")
if os.name == "nt":
    import msvcrt
    lock.seek(0)
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
else:
    import fcntl
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
print("held", flush=True)
sys.stdin.readline()
'''


class ReplayTest(unittest.TestCase):
    def setUp(self) -> None:
        self.holders: list[subprocess.Popen] = []
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        self.stubs = base / "stubs"
        self.stubs.mkdir()
        (self.stubs / "stub_osv.py").write_text(STUB, encoding="utf-8")
        if os.name == "nt":
            (self.stubs / "osv-scanner.bat").write_text(f'@"{sys.executable}" "%~dp0stub_osv.py" %*\r\n', encoding="utf-8")
        else:
            launcher = self.stubs / "osv-scanner"
            launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/stub_osv.py" "$@"\n', encoding="utf-8")
            launcher.chmod(0o755)
        self.argv_file = base / "argv.json"
        (self.repo / "requirements.txt").write_text("urllib3==1.23\n", encoding="utf-8")
        self.git("init", "-q")
        self.commit("first")
        self.state_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())

    def tearDown(self) -> None:
        for proc in self.holders:  # a held lock file cannot be deleted on Windows
            if not proc.stdin.closed:
                proc.stdin.close()
            proc.wait(timeout=10)
        self._tmp.cleanup()

    def git(self, *args: str) -> subprocess.CompletedProcess:
        done = git_env.run_git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                               *args, cwd=self.repo, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def scan(self, payload: dict | str, exit_code: int, *args: str, **env: str) -> subprocess.CompletedProcess:
        stdout_file = self.stubs / "stdout.txt"
        stdout_file.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        self.argv_file.unlink(missing_ok=True)
        keep = [p for p in os.environ.get("PATH", "").split(os.pathsep)
                if p and not any((Path(p) / n).exists() for n in ("osv-scanner", "osv-scanner.exe", "osv-scanner.bat"))]
        full = dict(os.environ, PATH=os.pathsep.join([str(self.stubs), *keep]), STUB_STDOUT=str(stdout_file),
                    STUB_EXIT=str(exit_code), STUB_ARGV=str(self.argv_file), STUB_CONFIG=str(self.stubs / "config.toml"), PYTHONUTF8="1", **env)
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env=git_env.scrubbed_env(full),
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def scanner_ran(self) -> bool:
        return self.argv_file.exists()

    def stored(self) -> dict:
        return json.loads((self.state_dir / "vuln-scan.json").read_text(encoding="utf-8"))

    # --- replay -------------------------------------------------------------------------------------------------

    def test_second_run_replays_findings_with_the_same_output_and_exit_code(self) -> None:
        first = self.scan(FINDING, 1)
        self.assertEqual(first.returncode, 1, first.stderr)
        second = self.scan(CLEAN, 0)  # the world changed; a replay must not notice
        self.assertFalse(self.scanner_ran())
        self.assertEqual((second.returncode, second.stdout), (1, first.stdout))

    def test_a_clean_result_is_replayed_too(self) -> None:
        self.scan(CLEAN, 0)
        second = self.scan(FINDING, 1)
        self.assertFalse(self.scanner_ran())
        self.assertEqual(second.returncode, 0)
        self.assertIn("clean", second.stdout)

    def test_a_broken_accepted_finding_is_replayed_with_exit_3(self) -> None:
        (self.repo / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "CVE-2020-0001"\n', encoding="utf-8")
        first = self.scan(CLEAN, 0)
        self.assertEqual(first.returncode, 3, first.stderr)
        self.assertIn("broken", first.stdout)
        second = self.scan(FINDING, 1)  # the world changed; a replay must not notice
        self.assertFalse(self.scanner_ran())
        self.assertEqual((second.returncode, second.stdout), (3, first.stdout))

    def test_all_packages_gets_a_config_without_ignores(self) -> None:
        (self.repo / "osv-scanner.toml").write_text(
            '[[IgnoredVulns]]\nid = "CVE-2020-0001"\n\n[[PackageOverrides]]\nname = "certifi"\nignore = true\n',
            encoding="utf-8")
        self.scan(ALL_PACKAGES, 1, "--all-packages", "--json")
        argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
        self.assertIn("--config", argv)
        received = (self.stubs / "config.toml").read_text(encoding="utf-8")
        self.assertNotIn("IgnoredVulns", received)
        self.assertNotIn("ignore", received)

    def test_json_and_text_results_are_stored_separately(self) -> None:
        text = self.scan(FINDING, 1)
        as_json = self.scan(FINDING, 1, "--json")
        self.assertTrue(self.scanner_ran(), "a --json run must not replay the text result")
        self.assertEqual(json.loads(as_json.stdout)["status"], "findings")
        self.assertEqual(self.scan(CLEAN, 0).stdout, text.stdout)
        self.assertEqual(json.loads(self.scan(CLEAN, 0, "--json").stdout)["status"], "findings")

    def test_a_new_commit_triggers_a_scan(self) -> None:
        self.scan(FINDING, 1)
        self.commit("second")
        r = self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())
        self.assertEqual(r.returncode, 0)

    def test_a_changed_source_file_triggers_a_scan(self) -> None:
        self.scan(FINDING, 1)
        (self.repo / "requirements.txt").write_text("urllib3==2.0.0\n", encoding="utf-8")
        r = self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())
        self.assertEqual(r.returncode, 0)

    def test_a_changed_root_osv_scanner_toml_triggers_a_scan(self) -> None:
        (self.repo / "osv-scanner.toml").write_text("# a\n", encoding="utf-8")
        self.scan(FINDING, 1)
        (self.repo / "osv-scanner.toml").write_text("# b\n", encoding="utf-8")
        self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())

    def test_a_new_utc_day_triggers_a_scan(self) -> None:
        self.scan(FINDING, 1)
        state = self.stored()
        state["fingerprint"]["date"] = "2000-01-01"
        (self.state_dir / "vuln-scan.json").write_text(json.dumps(state), encoding="utf-8")
        self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())

    def test_a_result_older_than_24_hours_triggers_a_scan(self) -> None:
        self.scan(FINDING, 1)
        state = self.stored()
        for entry in state["modes"].values():
            entry["at"] = time.time() - 25 * 3600
        (self.state_dir / "vuln-scan.json").write_text(json.dumps(state), encoding="utf-8")
        self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())

    def test_a_corrupt_stored_result_is_ignored(self) -> None:
        self.scan(FINDING, 1)
        (self.state_dir / "vuln-scan.json").write_text("{not json", encoding="utf-8")
        r = self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())
        self.assertEqual(r.returncode, 0)

    def test_outside_a_git_repository_every_run_scans_and_nothing_is_stored(self) -> None:
        plain = Path(self._tmp.name) / "plain"
        plain.mkdir()
        self.repo, kept = plain, self.repo
        try:
            self.scan(CLEAN, 0)
            self.scan(CLEAN, 0)
            self.assertTrue(self.scanner_ran())
        finally:
            self.repo = kept

    # --- force and all-packages ---------------------------------------------------------------------------------

    def test_force_always_scans_and_never_writes_the_stored_result(self) -> None:
        forced = self.scan(FINDING, 1, "--force")
        self.assertEqual(forced.returncode, 1, forced.stderr)
        self.assertFalse((self.state_dir / "vuln-scan.json").exists())
        self.scan(CLEAN, 0)  # stores clean
        forced = self.scan(FINDING, 1, "--force")
        self.assertTrue(self.scanner_ran())
        self.assertEqual(forced.returncode, 1)
        replay = self.scan(FINDING, 1)
        self.assertFalse(self.scanner_ran())
        self.assertEqual(replay.returncode, 0, "the forced scan overwrote the stored result")

    def test_all_packages_lists_every_resolved_package_and_implies_force(self) -> None:
        self.scan(CLEAN, 0)
        before = (self.state_dir / "vuln-scan.json").read_text(encoding="utf-8")
        r = self.scan(ALL_PACKAGES, 1, "--all-packages", "--json")
        self.assertTrue(self.scanner_ran(), "a stored result must not be replayed in all-packages mode")
        self.assertIn("--all-packages", json.loads(self.argv_file.read_text(encoding="utf-8")))
        self.assertEqual(r.returncode, 1, r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual([(p["path"], p["package"], p["version"]) for p in report["packages"]], [
            ("requirements.txt", "certifi", "2020.1.1"), ("requirements.txt", "urllib3", "1.23.0"),
            ("sub/requirements.txt", "certifi", "2020.1.1")])
        self.assertEqual(len(report["advisories"]), 1)
        self.assertEqual((self.state_dir / "vuln-scan.json").read_text(encoding="utf-8"), before)

    def test_all_packages_text_output_lists_packages(self) -> None:
        r = self.scan(ALL_PACKAGES, 1, "--all-packages")
        self.assertIn("certifi 2020.1.1  sub/requirements.txt", r.stdout)

    def test_the_plain_scan_does_not_ask_for_all_packages(self) -> None:
        self.scan(CLEAN, 0)
        self.assertNotIn("--all-packages", json.loads(self.argv_file.read_text(encoding="utf-8")))

    # --- lock ---------------------------------------------------------------------------------------------------

    def hold_lock(self) -> subprocess.Popen:
        holder = self.stubs / "holder.py"
        holder.write_text(HOLDER, encoding="utf-8")
        proc = subprocess.Popen([sys.executable, str(holder), str(self.state_dir / "vuln-scan.lock")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.holders.append(proc)
        self.assertEqual(proc.stdout.readline().strip(), "held")
        return proc

    def test_a_lock_held_by_another_process_reports_scan_already_running(self) -> None:
        self.hold_lock()
        started = time.monotonic()
        r = self.scan(FINDING, 1, VULN_SCAN_LOCK_WAIT_S="0.3")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("scan already running", r.stdout + r.stderr)
        self.assertFalse(self.scanner_ran())
        self.assertLess(time.monotonic() - started, 20)

    def test_force_and_all_packages_ignore_the_lock(self) -> None:
        self.hold_lock()
        self.assertEqual(self.scan(FINDING, 1, "--force", VULN_SCAN_LOCK_WAIT_S="0.3").returncode, 1)
        self.assertEqual(self.scan(ALL_PACKAGES, 1, "--all-packages", VULN_SCAN_LOCK_WAIT_S="0.3").returncode, 1)

    def test_a_released_lock_lets_the_next_run_through(self) -> None:
        holder = self.hold_lock()
        holder.stdin.write("\n")
        holder.stdin.flush()
        holder.wait(timeout=10)
        holder.stdin.close()
        self.assertEqual(self.scan(CLEAN, 0, VULN_SCAN_LOCK_WAIT_S="0.3").returncode, 0)

    # --- one-time notices ---------------------------------------------------------------------------------------

    def test_a_not_scanned_reason_prints_once_per_fingerprint(self) -> None:
        first = self.scan("", 128)
        self.assertEqual(first.returncode, 2)
        self.assertIn("no lockfile", first.stdout + first.stderr)
        second = self.scan("", 128)
        self.assertEqual(second.returncode, 2, "the exit code stays 2 when the notice is not repeated")
        self.assertNotIn("no lockfile", second.stdout + second.stderr)
        self.assertIn("not scanned", second.stdout + second.stderr)

    def test_the_renotify_flag_prints_the_reason_again(self) -> None:
        self.scan("", 128)
        again = self.scan("", 128, "--renotify")
        self.assertIn("no lockfile", again.stdout + again.stderr)

    def test_a_new_fingerprint_prints_the_reason_again(self) -> None:
        self.scan("", 128)
        self.commit("second")
        again = self.scan("", 128)
        self.assertIn("no lockfile", again.stdout + again.stderr)

    def test_a_not_scanned_result_is_never_replayed(self) -> None:
        self.scan("", 128)
        r = self.scan(CLEAN, 0)
        self.assertTrue(self.scanner_ran())
        self.assertEqual(r.returncode, 0)

    def test_json_mode_always_carries_the_reason(self) -> None:
        self.scan("", 128, "--json")
        again = json.loads(self.scan("", 128, "--json").stdout)
        self.assertIn("no lockfile", again["reason"])


if __name__ == "__main__":
    unittest.main()
