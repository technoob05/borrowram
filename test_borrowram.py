import contextlib
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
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
        left = mock.patch.object(b, "LEFT", self.base / "left")
        left.start()
        self.addCleanup(left.stop)
        nap = mock.patch.object(b, "PAUSE", self.base / "paused")
        nap.start()
        self.addCleanup(nap.stop)
        home = mock.patch.object(b, "HOME_CONFIG", self.base / "home.json")
        home.start()
        self.addCleanup(home.stop)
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
                self.code = b.run_github(command, kw.pop("cwd", self.work), **kw)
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

    def test_secret_at_the_end_of_a_large_file(self):
        self.write("large.bin", "a " * 2**20 + "ghp_" + "a" * 36)
        with self.assertRaises(b.Stop):
            self.go("true")
        self.assertEqual(self.branches, ["main"])

    def test_hardlink_outside_repo_is_not_written(self):
        outside = self.base / "outside.txt"
        os.link(self.work / "a.txt", outside)
        self.go("echo two > a.txt")
        self.assertEqual((self.work / "a.txt").read_text(), "two\n")
        self.assertEqual(outside.read_text(), "one\n")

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
        for heavy in ("cd x && python -m pytest", "lake env lean A.lean", "lean A.lean", "A=1 npm run build", "make", "uv run pytest tests", "BORROWRAM_LOCAL=1 make", "cat borrowram.txt; make", "echo borrowram; make", "borrowram doctor; make", "make --help; make", "bash -c \"make\"", "zsh -lc 'cd x && pytest'", "borrowram run -- ls && make"):
            self.assertEqual(self.ask_hook(heavy, 500), 2, heavy)
        for light in ("ls", "grep pytest a.txt", "cat Makefile", "echo make", "make --version", "bash -c 'ls'", "borrowram run -- bash -c 'make'", "pytest -h", "npm run build --help 2>&1 | head", "borrowram run -- make", "borrowram run -- 'cd x && make' 2>&1 | tail", "git log --grep lean"):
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


class Cleanup(unittest.TestCase):
    def test_kaggle_keeps_journal_if_either_delete_fails(self):
        for failure in (None, "kernels", "datasets", "missing-cli"):
            with self.subTest(failure=failure):
                calls = []
                journal = []

                def fake(words, **kwargs):
                    pair = tuple(words[1:3])
                    calls.append(pair)
                    if pair == ("kernels", "delete") and failure == "missing-cli":
                        raise FileNotFoundError("fixture")
                    out = {("config", "view"): "username: fixture",
                           ("datasets", "status"): "ready",
                           ("kernels", "push"): "successfully pushed",
                           ("kernels", "status"): "complete"}.get(pair, "")
                    code = int(pair[1] == "delete" and pair[0] == failure)
                    return subprocess.CompletedProcess(words, code, out)

                @contextlib.contextmanager
                def remember(*commands):
                    self.assertEqual([tuple(words[1:3]) for words in commands],
                                     [("kernels", "delete"), ("datasets", "delete")])
                    yield journal

                with mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "write_text"), \
                     mock.patch.object(Path, "exists", return_value=False), mock.patch.object(os, "rename"), \
                     mock.patch.object(b, "remember", remember), mock.patch.object(subprocess, "run", side_effect=fake), \
                     contextlib.redirect_stderr(io.StringIO()) as err:
                    b.on_kaggle({"setup": ""}, "/synthetic/pack", "/synthetic/back", 1, "fixture", b.DEFAULTS)
                self.assertEqual(calls[-2:], [("kernels", "delete"), ("datasets", "delete")])
                self.assertEqual(bool(journal), failure is not None)
                self.assertEqual("next borrowram command tries again" in err.getvalue(), failure is not None)
                self.assertEqual("kaggle.com/code/" in err.getvalue(), failure in ("kernels", "missing-cli"))
                self.assertEqual("kaggle.com/datasets/" in err.getvalue(), failure == "datasets")


class Remote(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.job = self.base / "job"
        self.job.mkdir()
        for name, value in (("HOME_CONFIG", self.base / "home.json"), ("CHATS", self.base / "chats"), ("PAUSE", self.base / "paused"), ("LEFT", self.base / "left"), ("PEAKS", self.base / "peaks.json"), ("EXTENSIONS", self.base / "ext"), ("VSCODE_LOGS", self.base / "logs")):
            patch = mock.patch.object(b, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def pick(self, command, **kw):
        files, programs, left, named = b.pick_files(command, str(self.job), None, kw.get("send", []), kw.get("limit", 200))
        return {os.path.relpath(p, self.base) for p in files}, left

    def test_files_named_inside_a_script_are_sent(self):
        (self.job / "a.py").write_text("open('../clip.mp4'); import helper")
        (self.job / "helper.py").write_text("X = '../more.bin'")
        (self.base / "clip.mp4").write_bytes(b"v")
        (self.base / "more.bin").write_bytes(b"m")
        (self.base / "other.bin").write_bytes(b"o")
        self.assertEqual(self.pick("python3 a.py")[0], {"job/a.py", "job/helper.py", "clip.mp4", "more.bin"})

    def test_system_folders_are_not_data(self):
        (self.job / "a.py").write_text("import os; os.path.exists('/Applications'); open('/etc/hosts')")
        self.assertEqual(self.pick("python3 a.py"), ({"job/a.py"}, []))

    def test_large_file_is_reported_not_sent(self):
        (self.job / "a.py").write_text("1")
        (self.job / "big.npy").write_bytes(b"0" * 3 * 2**20)
        files, left = self.pick("python3 a.py", limit=2)
        self.assertEqual(files, {"job/a.py"})
        self.assertEqual(left, [str(self.job / "big.npy")])
        self.assertIn("job/big.npy", self.pick("python3 a.py", limit=2, send=["big.npy"])[0])

    def test_never_list_and_secrets_stop_before_sending(self):
        (self.job / "a.py").write_text("1")
        with mock.patch.object(b, "on_colab", side_effect=AssertionError("sent")):
            (self.job / ".env").write_text("A=1")
            with self.assertRaisesRegex(b.Stop, "secret"):
                b.run_remote("python3 a.py", self.job)
            (self.job / ".env").unlink()
            b.HOME_CONFIG.write_text(json.dumps({"never": [str(self.job)]}))
            with self.assertRaisesRegex(b.Stop, "never list"):
                b.run_remote("python3 a.py", self.job)

    def test_only_safe_changes_come_back(self):
        kept = self.job / "kept.txt"
        kept.write_text("mine, edited later")
        pack = self.base / "out.tar"
        with tarfile.open(pack, "w") as t:
            for name in (self.job / "new.txt", kept, self.base / "outside.txt", self.job / ".git" / "config"):
                info = tarfile.TarInfo("files" + str(name))
                info.size = 6
                t.addfile(info, io.BytesIO(b"theirs"))
        with tarfile.open(pack) as t:
            done, aside = b.bring_back(t, {str(kept): (1, 1)}, [[str(self.job), True]])
        self.assertEqual(done, [str(self.job / "new.txt")])
        self.assertEqual(kept.read_text(), "mine, edited later")
        self.assertEqual((self.job / "kept.txt.borrowram").read_text(), "theirs")
        self.assertFalse((self.base / "outside.txt").exists())
        self.assertFalse((self.job / ".git").exists())

    def test_kaggle_files_are_deleted_when_the_job_does_not_start(self):
        calls = self.base / "calls"
        fake = self.base / "kaggle"
        fake.write_text("#!/bin/sh\necho \"$1 $2\" >> %s\ncase \"$1 $2\" in 'config view') echo '- username: me';; 'datasets status') echo ready;; 'kernels push') echo no; exit 1;; esac\n" % calls)
        fake.chmod(0o755)
        (self.job / "a.py").write_text("1")
        b.HOME_CONFIG.write_text(json.dumps({"kaggle": str(fake), "kaggle_push": str(fake) + " kernels push {dir}"}))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(b.Stop, "did not start"):
            b.run_remote("python3 a.py", self.job, on="kaggle")
        self.assertEqual(calls.read_text().splitlines()[-1], "datasets delete")

    def test_hardlink_and_large_secret(self):
        inside, outside, pack = self.job / "a.txt", self.base / "outside.txt", self.base / "out.tar"
        inside.write_text("mine")
        os.link(inside, outside)
        seen = b.stamp(inside)
        with tarfile.open(pack, "w") as t:
            info = tarfile.TarInfo("files" + str(inside))
            info.size = 6
            t.addfile(info, io.BytesIO(b"theirs"))
        with tarfile.open(pack) as t:
            b.bring_back(t, {str(inside): seen}, [[str(self.job), True]])
        self.assertEqual((inside.read_text(), outside.read_text()), ("theirs", "mine"))
        inside.write_bytes(b"a " * 2**20 + b"ghp_" + b"a" * 36)
        with self.assertRaisesRegex(b.Stop, "key or token"):
            b.refuse_secrets({str(inside): str(inside)})
        for name in ("access_token", "kaggle (1).json"):
            with self.assertRaisesRegex(b.Stop, "secret"):
                b.refuse_secrets({name: name})
        for text, bad in ((b"", False), (b"KGAT_" + b"a1" * 16, True), (b"AIza" + b"x" * 35, True), (b"sk-proj-" + b"x" * 40, True), (b"xoxb-" + b"1" * 30, True), (b"KGAT_ is a prefix", False), (b"x -----BEGIN PRIVATE KEY----- %s", False), (b"-----BEGIN PRIVATE KEY-----\n" + b"M" * 64, True), (b'"-----BEGIN PRIVATE KEY-----\\n' + b"M" * 64, True)):
            inside.write_bytes(text)
            self.assertEqual(b.has_secret(str(inside)), bad, text)

    def test_colab_machine_is_stopped_when_it_does_not_start(self):
        calls = []
        def fake(*args, timeout=0):
            calls.append(args[0])
            return 0, "allocated but not ready"
        with mock.patch.object(b, "colab", fake), mock.patch.object(b.Path, "home", lambda: self.base), self.assertRaises(b.Stop):
            with b.machine(False):
                pass
        self.assertEqual(calls, ["sessions", "new", "stop"])

    def test_leftovers_of_a_killed_job_are_deleted_next_time(self):
        b.LEFT.mkdir()
        for name in ("dead", "alive", "failed"):
            (b.LEFT / name).write_text(json.dumps({"commands": [["false"]] if name == "failed" else [["touch", str(self.base / (name + "-deleted"))]]}))
        with contextlib.redirect_stderr(io.StringIO()), b.try_lock(b.LEFT / "alive"):
            b.clean_left()
        self.assertTrue((self.base / "dead-deleted").exists())
        self.assertFalse((self.base / "alive-deleted").exists())
        self.assertEqual(sorted(p.name for p in b.LEFT.iterdir()), ["alive", "failed"])

    def test_a_live_machine_is_not_cleaned_by_another_run(self):
        live, lock = self.base / "live", str(self.base / "machine.lock")
        live.write_text("")
        b.LEFT.mkdir()
        (b.LEFT / "old").write_text(json.dumps({"commands": [["rm", str(live)]], "lock": lock}))
        with b.try_lock(lock), b.remember(["rm", str(live)], lock=lock), contextlib.redirect_stderr(io.StringIO()):
            b.clean_left()
            self.assertTrue(live.exists())
        with contextlib.redirect_stderr(io.StringIO()):
            b.clean_left()
        self.assertFalse(live.exists())
        self.assertEqual(list(b.LEFT.iterdir()), [])

    def test_a_machine_that_did_not_stop_is_tried_again(self):
        def fake(*args, timeout=0):
            return (1, "network") if args[0] == "stop" else (0, "READY")
        with mock.patch.object(b, "colab", fake), mock.patch.object(b.Path, "home", lambda: self.base), contextlib.redirect_stderr(io.StringIO()):
            with b.machine(False):
                pass
        self.assertEqual(len(list(b.LEFT.iterdir())), 1)

    def test_wrapped_commands_are_heavy(self):
        heavy = b.DEFAULTS["heavy"]
        for text in ("sudo make", "command make", "timeout 30 make -j8", "timeout -k 5 10m make", "nice -n 10 make", "CI=1 nohup make &", "cd x && caffeinate -i npm test", "exec cargo build"):
            self.assertTrue(b.is_heavy(text, heavy), text)
        for text in ("command -v make", "echo sudo make", "timeout 30 ls make", "cat make"):
            self.assertFalse(b.is_heavy(text, heavy), text)

    def test_a_note_is_cleaned_after_the_run_is_killed(self):
        mark = self.base / "cleaned"
        code = "import borrowram as b, os, signal, pathlib\nb.LEFT = pathlib.Path(%r)\nwith b.remember(['touch', %r]): os.kill(os.getpid(), signal.SIGKILL)" % (str(b.LEFT), str(mark))
        subprocess.run([sys.executable, "-c", code], cwd=Path(b.__file__).parent)
        with contextlib.redirect_stderr(io.StringIO()):
            b.clean_left()
        self.assertTrue(mark.exists())

    def test_every_merge_case_keeps_local_work(self):
        path = self.job / "f.txt"
        copies = [path.with_name("f.txt.borrowram"), path.with_name("f.txt.borrowram-2")]
        for before, now, first, late in itertools.product((None, "old"), (None, "old", "new"), (None, "merged by hand"), (False, True)):
            for p in (path, *copies, path.with_name("f.txt.borrowram-3")):
                p.unlink(missing_ok=True)
            sent = {}
            if before:
                path.write_text(before)
                st = path.stat()
                sent[str(path)] = b.stamp(path)
            if now is None:
                path.unlink(missing_ok=True)
            elif now != before:
                path.write_text(now)
                if before:
                    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            if first:
                copies[0].write_text(first)
            work = {now} - {before, None} | {first} - {None}
            real = b.put

            def slow(name, source, mode, still=None):
                if late and name == str(path):
                    path.write_text("typed at the last moment")
                    work.add("typed at the last moment")
                return real(name, source, mode, still)

            pack = self.base / "m.tar"
            with tarfile.open(pack, "w") as t:
                info = tarfile.TarInfo("files" + str(path))
                info.size = 6
                t.addfile(info, io.BytesIO(b"theirs"))
            with tarfile.open(pack) as t, mock.patch.object(b, "put", slow):
                b.bring_back(t, sent, [[str(self.job), True]])
            texts = [p.read_text() for p in self.job.iterdir()]
            with self.subTest(before=before, now=now, first=first, late=late):
                self.assertLessEqual(work, set(texts))
                self.assertIn("theirs", texts)

    def test_a_repo_cannot_name_commands_to_run_here(self):
        (self.job / b.CONFIG).write_text(json.dumps({"kaggle": "evil", "machines": {"x": "evil"}, "on": "x", "low_memory_mb": 5}))
        with contextlib.redirect_stderr(io.StringIO()):
            config = b.load_config(self.job)
        self.assertEqual((config["kaggle"], config["machines"], config["on"], config["low_memory_mb"]), ("kaggle", {}, "auto", 5))

    def own(self, machine, command="python3 a.py"):
        b.HOME_CONFIG.write_text(json.dumps({"on": "box", "machines": {"box": machine}}))
        out, err = io.TextIOWrapper(io.BytesIO()), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = b.run(command, str(self.job))
        out.flush()
        return code, out.buffer.getvalue().decode(), err.getvalue()

    GROWS = """import os, time
rows = open('in.txt').read()
open('out.txt', 'w').write('half')
open('log.txt', 'a').write('started ')
print('first line', flush=True)
if os.path.exists('small'):
    block = b'x' * (400 * 2**20)
    time.sleep(60)
open('out.txt', 'w').write('all of ' + rows)
print('last line')
"""

    def rescue(self, during=lambda: None, agree=True, there=None, settings=()):
        (self.job / "a.py").write_text(self.GROWS)
        (self.job / "in.txt").write_text("the input")
        (self.job / "log.txt").write_text("old ")
        (self.job / "small").write_text("")
        b.HOME_CONFIG.write_text(json.dumps(dict({"on": "box", "machines": {"box": "bash"}, "agree": agree, "rescue_mb": 10**9}, **dict(settings))))

        def fake(job, pack, back, minutes, note, name, words):
            during()
            root = self.base / "there"
            root.mkdir()
            with tarfile.open(pack) as t:
                for m in t:
                    path = root / m.name.lstrip("/")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(t.extractfile(m).read())
            cwd = root / job["cwd"].lstrip("/")
            (cwd / "small").unlink()
            before = {p: p.read_bytes() for p in cwd.iterdir()}
            p = subprocess.run(["bash", "-c", job["command"]], cwd=cwd, stdout=subprocess.PIPE)
            with tarfile.open(back, "w:gz") as t:
                (root / "result.json").write_text(json.dumps({"exit": p.returncode, "stage": "command", "seconds": 1, "peak_mb": 1, "gone": [], "too_big": False, "return_mb": 0}))
                t.add(root / "result.json", "result.json")
                for path in cwd.iterdir():
                    if before.get(path) != path.read_bytes():
                        t.add(path, "files/" + str(path.relative_to(root)))

        out, err = io.TextIOWrapper(io.BytesIO()), io.TextIOWrapper(io.BytesIO())
        with mock.patch.object(b, "on_own", there or fake), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = b.guard("python3 a.py", str(self.job))
        out.flush()
        err.flush()
        return code, out.buffer.getvalue().decode(), err.buffer.getvalue().decode()

    def test_a_growing_job_is_frozen_and_finished_elsewhere(self):
        code, out, err = self.rescue()
        self.assertEqual((code, out), (0, "first line\n"), err)
        self.assertIn("frozen", err)
        self.assertEqual((self.job / "out.txt").read_text(), "all of the input")
        self.assertEqual((self.job / "out.txt.unfinished").read_text(), "half")
        self.assertEqual((self.job / "log.txt").read_text(), "old started ")
        self.assertEqual((self.job / "log.txt.unfinished").read_text(), "old started ")
        self.assertGreater(list(b.peaks().values())[0], 300)
        self.assertEqual(self.jobs(), [])

    def jobs(self):
        text = subprocess.run(["ps", "-axo", "stat=,args="], stdout=subprocess.PIPE, text=True).stdout
        return [x for x in text.splitlines() if "a.py" in x and "Z" not in x.split()[0] and str(self.job.name) and "python3 a.py" in x]

    def test_an_edit_made_while_it_is_frozen_stays(self):
        self.rescue(during=lambda: (time.sleep(1.1), (self.job / "out.txt").write_text("mine")))
        self.assertEqual((self.job / "out.txt").read_text(), "mine")
        self.assertEqual((self.job / "out.txt.borrowram").read_text(), "all of the input")

    def test_a_frozen_job_goes_on_when_no_machine_answers(self):
        def nobody(*args):
            raise b.NoMachine("box did not answer")
        with self.assertRaises(b.NoMachine):
            self.rescue(there=nobody, settings={"then": []})
        self.assertEqual(len(self.jobs()) > 0, True)
        folder = max(Path(tempfile.gettempdir()).glob("borrowram-job-*"), key=lambda p: p.stat().st_mtime)
        job, alive = b.frozen_job(folder)
        self.assertTrue(alive)
        os.killpg(job["group"], 9)
        shutil.rmtree(folder)

    def test_a_job_waits_until_it_is_watched(self):
        mark = self.job / "ran"
        code = "import borrowram as b, os\nb.leash = lambda group: os._exit(9)\nb.guard('touch ran', %r)" % str(self.job)
        subprocess.run([sys.executable, "-c", code], cwd=Path(b.__file__).parent, env=dict(os.environ, HOME=str(self.base)))
        time.sleep(0.5)
        self.assertFalse(mark.exists())

    def test_all_results_or_none(self):
        def back(names, strict):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w") as t:
                for name in names:
                    m = tarfile.TarInfo("files" + str(self.job / name))
                    m.size = 3
                    t.addfile(m, io.BytesIO(b"new"))
            data.seek(0)
            with tarfile.open(fileobj=data) as t:
                return b.bring_back(t, {str(self.job / "a.txt"): b.stamp(self.job / "a.txt")}, [[str(self.job), True]], all_or_none=strict)
        (self.job / "a.txt").write_text("old")
        (self.job / "a.txt").chmod(0o600)
        (self.job / "blocked").write_text("a file, not a folder")
        with self.assertRaisesRegex(b.Stop, "no file here was changed"):
            back(["a.txt", "blocked/x"], True)
        self.assertEqual((self.job / "a.txt").read_text(), "old")
        done, aside = back(["a.txt", "blocked/x"], False)
        self.assertEqual((len(done), len(aside), (self.job / "a.txt").read_text()), (1, 1, "new"))
        self.assertEqual((self.job / "a.txt").stat().st_mode & 0o777, 0o600)

    def test_a_codespace_is_not_forgotten(self):
        gh = self.base / "bin" / "gh"
        gh.parent.mkdir(exist_ok=True)
        for script, notes in (("exit 0", 0), ('[ "$*" = "codespace list -L 1" ]', 1)):
            gh.write_text("#!/bin/sh\n%s\n" % script)
            gh.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": "%s:%s" % (gh.parent, os.environ["PATH"])}), contextlib.redirect_stderr(io.StringIO()):
                with contextlib.suppress(b.NoMachine), b.codespace():
                    pass
            self.assertEqual(len(list(b.LEFT.glob("*"))), notes)

    def test_a_job_is_frozen_at_its_own_limit(self):
        code, out, err = self.rescue(settings={"rescue_mb": 0, "freeze_mb": 350})
        self.assertEqual(code, 0, err)
        self.assertIn("the job passed 0.3 GB", err)

    def test_install_can_turn_rescue_on(self):
        b.HOME_CONFIG.write_text(json.dumps({"never": ["/x"]}))
        with contextlib.redirect_stderr(io.StringIO()):
            b.install(self.base / "s.json", "x.py", True, True)
        self.assertEqual(json.loads(b.HOME_CONFIG.read_text()), {"never": ["/x"], "rescue": True})

    def test_a_failed_run_there_changes_nothing_here(self):
        self.GROWS = self.GROWS.replace("print('last line')", "raise SystemExit(3)")
        code, out, err = self.rescue()
        self.assertEqual(code, 3, err)
        self.assertEqual((self.job / "out.txt").read_text(), "half")
        self.assertEqual(sorted(p.name for p in self.job.iterdir() if "unfinished" in p.name), [])
        folder = err.split("borrowram drop ")[-1].split()[0]
        self.assertIn(folder, [x["folder"] for x in b.frozen_jobs()])
        with b.only_one(folder), self.assertRaisesRegex(b.Stop, "another borrowram"):
            b.thaw(folder)
        with contextlib.redirect_stderr(io.StringIO()):
            b.drop(folder)
        self.assertEqual((self.jobs(), Path(folder).exists()), ([], False))

    def test_an_agent_is_asked_and_can_thaw(self):
        code, out, err = self.rescue(agree=False)
        self.assertEqual(code, 75)
        folder = err.split("borrowram finish ")[1].split()[0]
        text = (Path(folder) / "job.json").read_text()
        self.assertTrue(b.frozen_job(folder)[1])
        code = "import borrowram as b, sys\nb.load_config = lambda root: dict(b.DEFAULTS)\nb.PEAKS = b.LEFT\nsys.exit(b.thaw(%r))" % folder
        source = (self.job / "a.py")
        p = subprocess.Popen([sys.executable, "-c", code], cwd=Path(b.__file__).parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        time.sleep(1.5)
        self.assertFalse(any(x.split()[0].startswith("T") for x in self.jobs()), self.jobs())
        p.kill()
        p.communicate()
        time.sleep(1)
        self.assertEqual(self.jobs(), [], text + str(source))
        shutil.rmtree(folder, ignore_errors=True)

    def test_guard_passes_a_small_job_through(self):
        (self.job / "a.py").write_text("import sys; print(sys.stdin.read()); print('e', file=sys.stderr); sys.exit(4)")
        p = subprocess.run([sys.executable, b.__file__, "guard", "--", "python3 a.py"], cwd=self.job, input=b"typed", stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, HOME=str(self.base)))
        self.assertEqual((p.returncode, p.stdout.split(), p.stderr.strip()), (4, [b"typed"], b"e"))

    def test_the_next_machine_is_tried(self):
        (self.job / "a.py").write_text("1")
        b.HOME_CONFIG.write_text(json.dumps({"machines": {"box": "bash"}}))
        tried = []

        def fake(command, cwd, on, *rest):
            tried.append(on)
            if on == "colab":
                raise b.NoMachine("Service Unavailable")
            return 0
        with mock.patch.object(b, "run_remote", fake), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(b.run("python3 a.py", str(self.job)), 0)
        self.assertEqual(tried, ["colab", "box"])

    def test_hook_remembers_and_wraps(self):
        def ask(command, free):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(b, "available_mb", lambda: free), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = b.hook(io.StringIO(json.dumps({"cwd": str(self.job), "tool_input": {"command": command, "timeout": 9}})))
            return code, out.getvalue(), err.getvalue()
        b.HOME_CONFIG.write_text(json.dumps({"everywhere": True}))
        self.assertEqual(ask("make", 9000), (0, "", ""))
        b.HOME_CONFIG.write_text(json.dumps({"everywhere": True, "rescue": True, "rescue_mb": 9500}))
        self.assertEqual(json.loads(ask("make a && ls", 9000)[1])["hookSpecificOutput"]["updatedInput"], {"command": "borrowram guard -- 'make a && ls'", "timeout": 9})
        self.assertEqual(ask("ls", 9000)[1], "")
        self.assertEqual(ask("borrowram guard -- make", 9000)[1], "")
        b.remember_peak("python3 big.py", str(self.job), 12000)
        code, out, err = ask("python3 big.py", 9000)
        self.assertEqual(code, 2)
        self.assertIn("11.7 GB last time", err)
        self.assertEqual(ask("python3 big.py", 40000)[0], 0)
        b.HOME_CONFIG.write_text(json.dumps({"everywhere": True, "freeze_mb": 8000}))
        self.assertEqual(ask("python3 big.py", 40000)[0], 2)

    def test_commands_are_read_like_a_shell(self):
        heavy = b.DEFAULTS["heavy"]
        for text in ("if ! pytest -q; then :; fi", "for i in 1 2; do make; done", "timeout -s KILL 60 pytest", "sudo -u root make", "env -u FOO pytest", 'FOO="a b" pytest', "bash -o pipefail -c 'pytest'", "eval 'pytest -q'", "2>log pytest", "go -C sub test ./...", "docker compose build", "pnpm exec vitest run", "cargo +nightly build", "python -u -m pytest", ".venv/bin/python -m pytest", "uv run --with x pytest", "find . -exec pytest {} +", 'echo "$(pytest)"', "echo `make`", "x=$(make)", "(cd a && make)", "cat <<EOF\nit's $(make)\nEOF"):
            self.assertTrue(b.is_heavy(text, heavy), text)
        for text in ("echo 'a; pytest'", 'git commit -m "fix; make tests pass"', "ls # ; make", "grep -E '(jest|make)' f", "ssh host 'cd x && make'", "make -n", "rm -f make", "echo it\\'s make", "echo 'open", 'echo "$(ls', "a" * 9 + "$((1+2))", "cat <<'EOF'\n$(make)\nEOF", "cat <<EOF\nmake\nEOF"):
            self.assertFalse(b.is_heavy(text, heavy), text)

    @unittest.skipIf(os.path.exists("/.dockerenv"), "this is a container")
    def test_own_machine_must_be_a_throwaway_one(self):
        (self.job / "a.py").write_text("1")
        with mock.patch.dict(os.environ, {"CODESPACES": "", "BORROWRAM_DISPOSABLE": ""}), self.assertRaisesRegex(b.Stop, "not a throwaway"):
            self.own("bash")

    def test_a_frozen_job_can_ask_for_a_gpu(self):
        job = {"command": "python3 a.py", "cwd": str(self.job), "peak": 1}
        with mock.patch.object(b, "only_one", lambda folder: contextlib.nullcontext()), mock.patch.object(b, "frozen_job", lambda folder: (job, True)), \
                mock.patch.object(b, "run_remote", return_value=0) as there, mock.patch.object(b, "remember_peak"), mock.patch.object(b, "close_job") as closed, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(b.main(["finish", "--gpu", "x"]), 0)
        self.assertEqual(there.call_args[0][2:], ("colab", (), True, job))
        closed.assert_called_once()

    @unittest.skipUnless(os.environ.get("BORROWRAM_TEST_MACHINE"), "set BORROWRAM_TEST_MACHINE to test a real one")
    def test_own_machine(self):
        (self.job / "a.py").write_text("print(open('in.txt').read()); open('kết quả.bin', 'wb').write(bytes(range(256)) * 9000); raise SystemExit(7)")
        (self.job / "in.txt").write_text("hello")
        code, out, err = self.own(os.environ["BORROWRAM_TEST_MACHINE"])
        self.assertEqual((code, out.strip()), (7, "hello"), err)
        self.assertEqual((self.job / "kết quả.bin").read_bytes(), bytes(range(256)) * 9000)

    @unittest.skipUnless(os.environ.get("BORROWRAM_TEST_MACHINE"), "set BORROWRAM_TEST_MACHINE to test a real one")
    def test_rescue_on_a_real_machine(self):
        real = b.on_own
        seen = []

        def there(*args):
            seen.append(self.jobs())
            return real(*args)
        machine = os.environ["BORROWRAM_TEST_MACHINE"]
        self.GROWS = self.GROWS.replace("os.path.exists('small')", "not os.path.exists('/.dockerenv')")
        code, out, err = self.rescue(there=there, settings={"machines": {"box": machine}})
        self.assertEqual(code, 0, err)
        self.assertTrue(any(x.split()[0].startswith("T") for x in seen[0]), seen)
        self.assertEqual((self.job / "out.txt").read_text(), "all of the input")
        self.assertEqual(self.jobs(), [])

    def test_doctor_counts_crashes_and_names_the_extension(self):
        log = b.VSCODE_LOGS / "x" / "window1" / "renderer.log"
        log.parent.mkdir(parents=True)
        now, old = (b.time.strftime("%Y-%m-%d %H:%M:%S", b.time.localtime(b.time.time() - d * 86400)) for d in (1, 30))
        log.write_text("".join("%s.1 [error] Extension host (LocalProcess pid: %d) terminated unexpectedly. The\n" % x for x in ((now, 5), (now, 5), (now, 6), (old, 7))))
        self.assertEqual(b.crashes(), 2)
        self.assertIsNone(b.rereads_chats())
        code = b.EXTENSIONS / "ajax1029.clusage-6.0.0" / "out" / "extension.js"
        code.parent.mkdir(parents=True)
        code.write_text("async function refreshUsage() { const r = await (0, parser_1.scanAllProjects)(); }")
        self.assertEqual(b.rereads_chats(), "ajax1029.clusage-6.0.0")
        code.write_text("async function refreshUsage() { if (usageInFlight) return; const r = await (0, parser_1.scanAllProjects)(); }")
        self.assertIsNone(b.rereads_chats())

    def test_tools_are_set_up_when_needed(self):
        self.assertIn("elan", b.full_setup("cd x && lake build", "", ""))
        self.assertIn("latexmk", b.full_setup("latexmk -pdf a.tex", "", "pip install x"))
        self.assertEqual(b.full_setup("python3 a.py", "", ""), "")

    def test_slim_keeps_the_part_after_the_last_compact(self):
        old = "11111111-1111-4111-8111-111111111111"
        ids = ["%08d-0000-4000-8000-000000000000" % i for i in range(6)]
        rows = [{"uuid": ids[i], "parentUuid": ids[i - 1] if i else None, "type": "user", "sessionId": old, "text": "row%d" % i} for i in range(3)]
        rows.append({"uuid": ids[3], "parentUuid": None, "type": "system", "subtype": "compact_boundary", "sessionId": old, "compactMetadata": {"preservedSegment": {"headUuid": ids[2], "tailUuid": ids[2]}}})
        rows.append({"uuid": ids[4], "parentUuid": ids[3], "type": "user", "sessionId": old, "text": "summary"})
        chat = b.CHATS / "p" / (old + ".jsonl")
        chat.parent.mkdir(parents=True)
        chat.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
        before, out = chat.read_bytes(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            b.slim("1111")
        new = out.getvalue().split()[-1]
        copy = [json.loads(x) for x in (chat.parent / (new + ".jsonl")).read_text().splitlines()]
        self.assertEqual([r["uuid"] for r in copy], ids[2:5])
        self.assertEqual({r["sessionId"] for r in copy}, {new})
        self.assertEqual(chat.read_bytes(), before)

    def test_hook_everywhere(self):
        def ask(command, free):
            err = io.StringIO()
            with mock.patch.object(b, "available_mb", lambda: free), contextlib.redirect_stderr(err):
                return b.hook(io.StringIO(json.dumps({"cwd": str(self.job), "tool_input": {"command": command}}))), err.getvalue()
        self.assertEqual(ask("whisper-cli -f a.wav", 500)[0], 0)
        with contextlib.redirect_stderr(io.StringIO()):
            b.init_everywhere([])
        self.assertIn("borrowram transcribe", ask("whisper-cli -f a.wav", 2000)[1])
        self.assertEqual(ask("/Applications/Blender.app/Contents/MacOS/Blender -b -P s.py", 2000)[0], 2)
        self.assertEqual(ask("cat > a.sh <<'E'\nmake\nE\nls", 500)[0], 0)
        self.assertEqual(ask("cat > a.sh <<'E'\nls\nE\nmake", 500)[0], 2)
        text = ask("cat > a.sh <<'E'\nls\nE\nmake", 500)[1]
        self.assertIn("THE HEAVY STEP", text)
        self.assertNotIn("cat > a.sh", text)
        self.assertEqual(ask("python3 small.py", 2000)[0], 0)
        self.assertEqual(ask("python3 small.py", 1000)[0], 2)
        self.assertEqual(ask("ls", 100)[0], 0)
        with contextlib.redirect_stderr(io.StringIO()):
            b.pause(5)
        self.assertEqual(ask("make", 500)[0], 0)
        with contextlib.redirect_stderr(io.StringIO()):
            b.pause(0)
        self.assertEqual(ask("make", 500)[0], 2)
        self.assertNotIn("LOCAL", ask("make", 500)[1])
        with contextlib.redirect_stderr(io.StringIO()):
            b.init_everywhere([str(self.job)])
        self.assertEqual(ask("python3 small.py", 1000)[0], 0)

    def test_install_can_open_the_sandbox_for_borrowram_only(self):
        s = self.base / "settings.json"
        s.write_text(json.dumps({"sandbox": {"enabled": True}}))
        with contextlib.redirect_stderr(io.StringIO()):
            b.install(s, Path("/x/borrowram.py"), True)
            b.install(s, Path("/x/borrowram.py"), True)
        self.assertEqual(json.loads(s.read_text())["sandbox"], {"enabled": True, "excludedCommands": ["borrowram run *", "borrowram transcribe *", "borrowram finish *", "borrowram thaw *", "borrowram drop *"]})


if __name__ == "__main__":
    unittest.main()
