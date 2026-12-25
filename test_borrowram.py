import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import borrowram as b


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.origin, self.work, self.base = base / "origin.git", base / "work", base
        sh(base, "git", "init", "-q", "--bare", str(self.origin))
        sh(base, "git", "init", "-q", "-b", "main", str(self.work))
        for k, v in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            sh(self.work, "git", "config", k, v)
        sh(self.work, "git", "remote", "add", "origin", str(self.origin))
        self.write("a.txt", "one\n")
        self.write(".gitignore", "build/\n")
        self.write(".github/workflows/ci.yml", "on: push\n")
        sh(self.work, "git", "add", "-A")
        sh(self.work, "git", "commit", "-qm", "first")
        sh(self.work, "git", "push", "-q", "-u", "origin", "main")
        self.private = True
        self.during = lambda: None

    def write(self, name, text):
        p = self.work / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def fake_machine(self, slug, branch, minutes, resend):
        resend()
        there = self.base / "machine"
        sh(self.base, "git", "clone", "-q", "-b", branch, str(self.origin), str(there))
        self.files_there = sh(there, "git", "ls-files").splitlines()
        subprocess.run(["python3", ".borrowram/runner.py"], cwd=there, stdout=subprocess.DEVNULL, check=True)
        self.during()
        return {"conclusion": "success", "html_url": "x"}

    def go(self, command, **kw):
        out, err = io.TextIOWrapper(io.BytesIO()), io.StringIO()
        with mock.patch.object(b, "repo_info", lambda root: {"slug": "o/r", "private": self.private}), \
             mock.patch.object(b, "wait_for_run", self.fake_machine), mock.patch.object(b, "cancel", lambda *a: None), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                self.code = b.run(command, kw.pop("cwd", self.work), **kw)
            finally:
                out.flush()
                self.out, self.err = out.buffer.getvalue().decode(), err.getvalue()
                self.branches = sh(self.origin, "git", "branch", "--format=%(refname:short)").split()
        return self.code

    def test_unsaved_work_goes_and_changes_come_back(self):
        self.write("a.txt", "edited\n")
        self.write("new file.txt", "new\n")
        before = sh(self.work, "git", "status", "--porcelain")
        self.assertEqual(self.go("cat a.txt 'new file.txt'; echo made > 'kết quả.txt'"), 0)
        self.assertEqual(self.out, "edited\nnew\n")
        self.assertEqual((self.work / "kết quả.txt").read_text(), "made\n")
        self.assertEqual(before.splitlines()[0], sh(self.work, "git", "status", "--porcelain").splitlines()[0])
        self.assertEqual(self.branches, ["main"])
        self.assertEqual(sh(self.work, "git", "for-each-ref", "refs/borrowram"), "")

    def test_exit_code_and_subfolder(self):
        self.write("sub/x.txt", "x\n")
        self.assertEqual(self.go("cat x.txt; exit 7", cwd=self.work / "sub"), 7)
        self.assertEqual(self.out, "x\n")

    def test_other_workflows_do_not_start(self):
        self.go("true")
        self.assertNotIn(".github/workflows/ci.yml", self.files_there)
        self.assertIn(b.WORKFLOW, self.files_there)
        self.assertTrue((self.work / ".github/workflows/ci.yml").exists())

    def test_local_edit_is_never_overwritten(self):
        self.during = lambda: self.write("a.txt", "mine\n")
        self.go("echo theirs > a.txt")
        self.assertEqual((self.work / "a.txt").read_text(), "mine\n")
        self.assertEqual((self.work / "a.txt.borrowram").read_text(), "theirs\n")

    def test_delete_comes_back(self):
        self.go("rm a.txt")
        self.assertFalse((self.work / "a.txt").exists())

    def test_ignored_output_only_with_get(self):
        self.go("mkdir -p build && echo pdf > build/p.pdf")
        self.assertFalse((self.work / "build").exists())
        subprocess.run(["rm", "-r", str(self.base / "machine")], check=True)
        self.go("mkdir -p build && echo pdf > build/p.pdf", get=["build/*.pdf"])
        self.assertEqual((self.work / "build/p.pdf").read_text(), "pdf\n")

    def test_link_outside_repo_is_not_followed(self):
        outside = self.base / "outside"
        outside.mkdir()
        self.during = lambda: os.symlink(outside, self.work / "d")
        self.go("mkdir d && echo x > d/f")
        self.assertEqual(list(outside.iterdir()), [])

    def test_secrets_stop_before_push(self):
        for name, text in ((".env", "A=1\n"), ("notes.txt", "ghp_" + "a" * 36 + "\n")):
            self.write(name, text)
            with self.assertRaises(b.Stop):
                self.go("true")
            self.assertEqual(self.branches, ["main"])
            (self.work / name).unlink()

    def test_public_repo_needs_consent(self):
        self.private = False
        with self.assertRaises(b.Stop):
            self.go("true")
        self.assertEqual(self.go("true", allow_public=True), 0)

    def test_setup_failure_is_named(self):
        self.write(b.CONFIG, json.dumps({"setup": "exit 3"}))
        self.assertEqual(self.go("echo never"), 3)
        self.assertNotIn("never", self.out)
        self.assertIn("setup step failed", self.err)

    def test_branch_removed_when_waiting_fails(self):
        def fail(*a):
            raise b.Stop("no")
        self.fake_machine = fail
        with self.assertRaises(b.Stop):
            self.go("true")
        self.assertEqual(self.branches, ["main"])

    def test_job_is_sent_again_once(self):
        clock, sent = [0], []
        done = {"workflow_runs": [{"html_url": "x", "status": "completed", "conclusion": "success"}]}
        with mock.patch.object(b.time, "time", lambda: clock[0]), mock.patch.object(b.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)), \
             mock.patch.object(b, "gh", lambda *a: (done if sent and clock[0] > 60 else {}, "")), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(b.wait_for_run("o/r", "x", 1, lambda: sent.append(1))["conclusion"], "success")
        self.assertEqual(sent, [1])

    def ask_hook(self, command, free, opted=True):
        if opted:
            self.write(b.CONFIG, "{}")
        err = io.StringIO()
        with mock.patch.object(b, "available_mb", lambda: free), contextlib.redirect_stderr(err):
            code = b.hook(io.StringIO(json.dumps({"cwd": str(self.work), "tool_input": {"command": command}})))
        self.err = err.getvalue()
        return code

    def test_hook(self):
        self.assertEqual(self.ask_hook("pytest -q", 500, opted=False), 0)
        self.assertEqual(self.ask_hook("pytest -q", 500), 2)
        self.assertIn("borrowram run -- 'pytest -q'", self.err)
        self.assertEqual(self.ask_hook("pytest -q", 9000), 0)
        for heavy in ("cd x && python -m pytest", "lake env lean A.lean", "lean A.lean", "A=1 npm run build", "make", "uv run pytest tests"):
            self.assertEqual(self.ask_hook(heavy, 500), 2, heavy)
        for light in ("ls", "grep pytest a.txt", "cat Makefile", "echo make", "borrowram run -- make", "BORROWRAM_LOCAL=1 make", "git log --grep lean"):
            self.assertEqual(self.ask_hook(light, 500), 0, light)

    def test_hook_never_blocks_on_error(self):
        self.assertEqual(b.hook(io.StringIO("not json")), 0)

    def test_install_keeps_settings(self):
        s = self.base / "settings.json"
        s.write_text(json.dumps({"model": "x", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"command": "other"}]}]}}))
        with contextlib.redirect_stderr(io.StringIO()):
            b.install(s, Path("/x/borrowram.py"))
            b.install(s, Path("/x/borrowram.py"))
        data = json.loads(s.read_text())
        self.assertEqual(data["model"], "x")
        self.assertEqual(len(data["hooks"]["PreToolUse"]), 2)


if __name__ == "__main__":
    unittest.main()
