#!/usr/bin/env python3
import argparse
import contextlib
import ctypes
import fcntl
import fnmatch
import hashlib
import io
import json
import mmap
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from pathlib import Path

VERSION = "0.5.0"
CONFIG = ".borrowram.json"
HOME_CONFIG = Path(os.environ.get("BORROWRAM_CONFIG") or Path.home() / ".config" / "borrowram.json")
PAUSE = Path.home() / ".cache" / "borrowram" / "paused-until"
PEAKS = Path.home() / ".cache" / "borrowram" / "peaks.json"
LEFT = Path.home() / ".cache" / "borrowram" / "left"
CHATS = Path.home() / ".claude" / "projects"
EXTENSIONS = Path.home() / ".vscode" / "extensions"
VSCODE_LOGS = Path.home() / ("Library/Application Support/Code/logs" if sys.platform == "darwin" else ".config/Code/logs")
JOB_DIR = ".borrowram"
WORKFLOW = ".github/workflows/borrowram.yml"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
MAX_FILE = 95 * 2**20
DEFAULTS = {
    "runner": "ubuntu-latest",
    "timeout_minutes": 30,
    "setup": "",
    "get": [],
    "max_return_mb": 50,
    "low_memory_mb": 3000,
    "allow_public": False,
    "max_send_mb": 200,
    "very_low_memory_mb": 1500,
    "rescue": False,
    "rescue_mb": 1000,
    "freeze_mb": 0,
    "agree": False,
    "then": [],
    "everywhere": False,
    "never": [],
    "on": "auto",
    "machines": {},
    "kaggle": "kaggle",
    "kaggle_push": "kaggle kernels push -p {dir}",
    "apps": [r"whisper-cli", r"llama-\w+", r"mlx_\w+", r"[Bb]lender"],
    "heavy": [
        r"pytest", r"unittest", r"tox", r"cargo\s+(build|test|check|clippy|bench)", r"lake\s+(build|env|exe)", r"lean",
        r"go\s+(build|test|vet)", r"(npm|pnpm|yarn|bun)\s+(run\s+)?(build|test)", r"tsc", r"jest", r"vitest",
        r"make", r"ninja", r"cmake\s+--build", r"latexmk", r"mvn", r"(\./)?gradlew?", r"docker\s+build",
    ],
}
PERSONAL = {"on", "machines", "then", "agree", "rescue", "kaggle", "kaggle_push"}
SECRET_NAMES = [".env", ".env.*", "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*", "credentials.json", "kaggle*.json", "access_token", ".netrc", ".npmrc", ".pypirc"]
SECRET_OK = [".env.example", ".env.sample", ".env.template", "*.pub"]
SECRET_TEXT = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:\s|\\r|\\n){1,4}(?:Proc-Type|[A-Za-z0-9+/]{20})|\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_[A-Za-z0-9_]{60,}|\bsk-ant-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bhf_[A-Za-z0-9]{30,}|\bKGAT_[A-Za-z0-9]{20,}|\bAIza[0-9A-Za-z_-]{35}|\bsk-proj-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[0-9A-Za-z-]{20,}")

RUNNER = r'''
import json, os, resource, subprocess, sys, tempfile, time
job = json.load(open(".borrowram/job.json"))
root = os.getcwd()
index = os.path.join(tempfile.mkdtemp(), "index")
env = dict(os.environ, GIT_INDEX_FILE=index)
for who in ("AUTHOR", "COMMITTER"):
    env["GIT_%s_NAME" % who] = "borrowram"
    env["GIT_%s_EMAIL" % who] = "borrowram@users.noreply.github.com"

def git(*args, data=None):
    return subprocess.run(["git", "-C", root, *args], env=env, input=data, stdout=subprocess.PIPE, check=True).stdout

def tree():
    git("add", "-A", "--", ".", ":!.borrowram", ":!.github/workflows")
    for pattern in job["get"]:
        subprocess.run(["git", "-C", root, "add", "-A", "-f", "--", ":(glob)" + pattern], env=env, stderr=subprocess.DEVNULL)
    return git("write-tree").decode().strip()

log = open(os.path.join(os.path.dirname(index), "log"), "wb")

def shell(text, cwd):
    p = subprocess.Popen(["bash", "-o", "pipefail", "-c", text], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    while True:
        chunk = p.stdout.read1(65536)
        if not chunk:
            break
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        log.write(chunk)
    code = p.wait()
    return 128 - code if code < 0 else code

git("read-tree", "HEAD")
code, stage = 0, "setup"
if job["setup"]:
    code = shell(job["setup"], root)
before = tree()
started = time.time()
if code == 0:
    stage = "command"
    code = shell(job["command"], os.path.join(root, job["cwd"]))
seconds = round(time.time() - started, 1)
peak = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024)
after = tree()
log.close()

fields = git("diff-tree", "-r", "-z", "--no-renames", before, after).decode("utf-8", "surrogateescape").split("\0")
changes, size = [], 0
for head, path in zip(fields[::2], fields[1::2]):
    old_mode, mode, old, new, status = head[1:].split()
    item = {"path": path, "status": status[0], "mode": mode, "old": old, "new": new}
    if status[0] != "D" and mode != "160000":
        item["bytes"] = int(git("cat-file", "-s", new))
        size += item["bytes"]
    changes.append(item)
too_big = size > job["max_return_mb"] * 2**20
os.remove(index)
if not too_big:
    lines = "".join("%s %s\tfiles/%s\0" % (c["mode"], c["new"], c["path"]) for c in changes if c["status"] != "D" and c["mode"] != "160000")
    git("update-index", "-z", "--index-info", data=lines.encode("utf-8", "surrogateescape"))
data = open(log.name, "rb").read()
if len(data) > 4 * 2**20:
    data = data[:2**20] + b"\n[borrowram: middle of the log removed]\n" + data[-3 * 2**20:]
result = {"exit": code, "stage": stage, "seconds": seconds, "peak_mb": peak, "changes": changes, "too_big": too_big, "return_mb": round(size / 2**20, 1)}
for name, body in (("log", data), ("result.json", json.dumps(result).encode())):
    sha = git("hash-object", "-w", "--stdin", data=body).decode().strip()
    git("update-index", "--add", "--cacheinfo", "100644," + sha + "," + name)
commit = git("commit-tree", git("write-tree").decode().strip(), "-m", "borrowram result").decode().strip()
git("push", "--quiet", "origin", commit + ":refs/heads/" + job["branch"] + "-out")
'''


class Stop(Exception):
    pass


class NoMachine(Stop):
    pass


def say(text):
    print("borrowram: " + text, file=sys.stderr, flush=True)


TOOLS = [
    (r"\b(lake|lean)\b", "command -v lake >/dev/null || { curl -fsSL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y --default-toolchain none >/dev/null 2>&1; $(command -v sudo) ln -sf $HOME/.elan/bin/* /usr/local/bin/; }"),
    (r"\b(latexmk|pdflatex|xelatex|lualatex|bibtex|biber)\b", "command -v latexmk >/dev/null || { $(command -v sudo) apt-get update -qq && $(command -v sudo) apt-get install -y -qq --no-install-recommends latexmk biber texlive-latex-extra texlive-fonts-recommended texlive-fonts-extra texlive-bibtex-extra texlive-science texlive-publishers cm-super; } >/dev/null 2>&1"),
]


def full_setup(command, first, setup):
    steps = [first, *[step for pattern, step in TOOLS if re.search(pattern, command)], setup]
    return " && ".join("{ %s; }" % x.rstrip("; \n") for x in steps if x)


def git(root, *args, env=None, data=None, check=True):
    p = subprocess.run(["git", "-C", str(root), *args], env=env, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and p.returncode:
        raise Stop("git %s failed: %s" % (args[0], p.stderr.decode(errors="replace").strip()))
    return p.stdout


def git_text(root, *args, **kw):
    return git(root, *args, **kw).decode("utf-8", "surrogateescape").strip()


def find_root(cwd):
    p = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return Path(p.stdout.decode().strip()) if p.returncode == 0 else None


def load_config(root):
    config = dict(DEFAULTS)
    for path in (HOME_CONFIG, root / CONFIG if root else None):
        if not path or not path.exists():
            continue
        extra = json.loads(path.read_text())
        unknown = set(extra) - set(DEFAULTS)
        if unknown:
            raise Stop("unknown key in %s: %s" % (path, ", ".join(sorted(unknown))))
        if path != HOME_CONFIG and PERSONAL & set(extra):
            say("ignored in %s: %s. Set it in %s" % (path, ", ".join(sorted(PERSONAL & set(extra))), HOME_CONFIG))
            extra = {k: v for k, v in extra.items() if k not in PERSONAL}
        extra["never"] = config["never"] + extra.get("never", [])
        config.update(extra)
    return config


def is_blocked(path, config):
    real = Path(path).resolve()
    for folder in config["never"]:
        base = Path(folder).expanduser().resolve()
        if real == base or base in real.parents:
            return str(base)
    return None


def gh(*args):
    try:
        p = subprocess.run(["gh", "api", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
    except FileNotFoundError:
        raise Stop("the GitHub CLI is missing. Install it from https://cli.github.com and run: gh auth login")
    except subprocess.TimeoutExpired:
        return None, "timeout"
    return (json.loads(p.stdout) if p.stdout.strip() else {}) if p.returncode == 0 else None, p.stderr.strip()


def repo_info(root):
    url = git_text(root, "remote", "get-url", "origin", check=False)
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(\.git)?/?$", url)
    if not m:
        raise Stop("this repo has no GitHub remote called origin")
    info, error = gh("repos/" + m.group(1))
    if info is None:
        raise Stop("cannot read %s on GitHub: %s" % (m.group(1), error))
    if not info.get("permissions", {}).get("push"):
        raise Stop("you cannot push to " + m.group(1))
    return {"slug": m.group(1), "private": info["private"]}


def check_files(root, env, tree):
    base = git_text(root, "rev-parse", "--verify", "--quiet", "@{upstream}^{tree}", check=False) or EMPTY_TREE
    fields = git(root, "diff-tree", "-r", "-z", "--no-renames", "--diff-filter=AMT", base, tree, env=env).decode("utf-8", "surrogateescape").split("\0")
    bad = []
    for head, path in zip(fields[::2], fields[1::2]):
        mode, sha = head.split()[1], head.split()[3]
        name = os.path.basename(path)
        if mode == "160000":
            continue
        if any(fnmatch.fnmatch(name, p) for p in SECRET_NAMES) and not any(fnmatch.fnmatch(name, p) for p in SECRET_OK):
            bad.append(path + " (looks like a secret)")
            continue
        size = int(git(root, "cat-file", "-s", sha, env=env))
        if size > MAX_FILE:
            bad.append("%s (%d MB, too large for GitHub)" % (path, size // 2**20))
        elif SECRET_TEXT.search(git(root, "cat-file", "blob", sha, env=env)):
            bad.append(path + " (contains a key or token)")
    if bad:
        raise Stop("nothing was sent. Add these files to .gitignore first:\n  " + "\n  ".join(bad))


def workflow(config):
    return json.dumps({
        "name": "borrowram",
        "on": {"push": {"branches": ["borrowram/**"]}},
        "permissions": {"contents": "write"},
        "jobs": {"run": {
            "runs-on": config["runner"],
            "timeout-minutes": config["timeout_minutes"],
            "steps": [{"uses": "actions/checkout@v4"}, {"run": "python3 .borrowram/runner.py"}],
        }},
    }, indent=2)


def snapshot(root, config, job):
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        for who in ("AUTHOR", "COMMITTER"):
            env["GIT_%s_NAME" % who] = "borrowram"
            env["GIT_%s_EMAIL" % who] = "borrowram@users.noreply.github.com"
        real = Path(git_text(root, "rev-parse", "--git-path", "index"))
        real = real if real.is_absolute() else root / real
        if real.exists():
            shutil.copy(real, env["GIT_INDEX_FILE"])
        git(root, "add", "-A", env=env)
        check_files(root, env, git_text(root, "write-tree", env=env))
        git(root, "rm", "-r", "-q", "--cached", "--ignore-unmatch", ".github/workflows", JOB_DIR, env=env)
        files = {WORKFLOW: workflow(config), JOB_DIR + "/job.json": json.dumps(job), JOB_DIR + "/runner.py": RUNNER}
        for path, body in files.items():
            sha = git_text(root, "hash-object", "-w", "--stdin", data=body.encode(), env=env)
            git(root, "update-index", "--add", "--cacheinfo", "100644,%s,%s" % (sha, path), env=env)
        return git_text(root, "commit-tree", git_text(root, "write-tree", env=env), "-m", "borrowram job", env=env)


def push(root, *refs, check=True):
    return git(root, "-c", "core.hooksPath=/dev/null", "push", "--quiet", "origin", *refs, check=check)


def wait_for_run(slug, branch, minutes, resend):
    started, link, last, resent = time.time(), None, None, False
    while time.time() - started < (minutes + 15) * 60:
        data, _ = gh("repos/%s/actions/runs?branch=%s&per_page=1" % (slug, branch))
        runs = (data or {}).get("workflow_runs", [])
        if runs:
            if not link:
                link = runs[0]["html_url"]
                say("live log " + link)
            if runs[0]["status"] != last:
                last = runs[0]["status"]
                say("%s (%ds)" % (last.replace("_", " "), time.time() - started))
            if last == "completed":
                return runs[0]
        elif not resent and time.time() - started > 30:
            resent = True
            say("GitHub has not started the job yet, sending it once more")
            resend()
        elif time.time() - started > 120:
            raise Stop("GitHub did not start the job. Check that Actions is on and that you have minutes left: https://github.com/%s/settings/actions" % slug)
        time.sleep(4)
    raise Stop("gave up waiting for the job")


def cancel(slug, branch):
    data, _ = gh("repos/%s/actions/runs?branch=%s&per_page=1" % (slug, branch))
    for run in (data or {}).get("workflow_runs", []):
        if run["status"] != "completed":
            gh("-X", "POST", "repos/%s/actions/runs/%d/cancel" % (slug, run["id"]))


def put(path, source, mode, still=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if still is None:
        with open(path, "xb") as out:
            try:
                shutil.copyfileobj(source, out)
                os.chmod(path, mode)
            except BaseException:
                os.unlink(path)
                raise
        return True
    handle, part = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".borrowram-")
    try:
        with open(handle, "wb") as out:
            shutil.copyfileobj(source, out)
        os.chmod(part, mode)
        if still():
            os.replace(part, path)
            return True
        return False
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(part)


def local_mode(path, mode):
    with contextlib.suppress(OSError):
        now = os.stat(path).st_mode & 0o777
        return now | (now & 0o444) >> 2 if mode & 0o100 else now
    return mode


def keep_both(path, body, mode):
    mode = local_mode(path, mode)
    for i in range(1, 1000):
        name = "%s.borrowram%s" % (path, "-%d" % i if i > 1 else "")
        with contextlib.suppress(FileExistsError):
            put(name, io.BytesIO(body), mode)
            return name
    raise Stop("too many saved copies of %s" % path)


def write_back(path, body, mode, still):
    mode = local_mode(path, mode)
    with contextlib.suppress(FileExistsError):
        if put(path, io.BytesIO(body), mode, still):
            return None
    return keep_both(path, body, mode)


@contextlib.contextmanager
def try_lock(path):
    with open(path, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


@contextlib.contextmanager
def remember(*commands, lock=None):
    LEFT.mkdir(parents=True, exist_ok=True)
    note = LEFT / uuid.uuid4().hex
    draft = LEFT.with_name("draft-" + note.name)
    with open(draft, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        json.dump({"commands": commands, "lock": lock}, f)
        f.flush()
        os.rename(draft, note)
        keep = []
        try:
            yield keep
        finally:
            if not keep:
                note.unlink()


def clean_left():
    for note in LEFT.glob("*"):
        with contextlib.suppress(OSError, ValueError, KeyError, subprocess.TimeoutExpired), try_lock(note) as dead:
            data = json.loads(note.read_text()) if dead else None
            if not data:
                continue
            with try_lock(data["lock"]) if data.get("lock") else contextlib.nullcontext(True) as idle:
                if not idle:
                    continue
                say("deleting what a stopped job left online")
                failed = [words for words in data["commands"] if subprocess.run(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120).returncode]
                if not failed or time.time() - note.stat().st_mtime > 3 * 86400:
                    note.unlink()


def apply_changes(root, ref, result):
    done, aside = [], []
    base = root.resolve()

    def local(name):
        path = root / name
        return git_text(root, "hash-object", "--", name) if path.is_file() else None if os.path.lexists(path) else "0" * 40

    for c in result["changes"]:
        path = root / c["path"]
        parent = path.parent.resolve()
        if c["mode"] in ("120000", "160000") or path.is_symlink() or not (parent == base or base in parent.parents):
            aside.append(c["path"] + " (link, not copied)")
            continue
        now = local(c["path"])
        if now == c["new"]:
            continue
        if c["status"] == "D":
            if now == c["old"]:
                path.unlink()
                done.append(c["path"])
            else:
                aside.append(c["path"] + " (deleted there, kept here)")
            continue
        body = git(root, "cat-file", "--filters", "%s:files/%s" % (ref, c["path"]))
        mode = 0o755 if c["mode"] == "100755" else 0o644
        if now != c["old"]:
            other = keep_both(str(path), body, mode)
        else:
            other = write_back(str(path), body, mode, None if now == "0" * 40 else lambda: local(c["path"]) == c["old"])
        if other:
            aside.append(os.path.relpath(other, root) + " (you changed the original meanwhile)")
        else:
            done.append(c["path"])
    return done, aside


def run_github(command, cwd, get=(), allow_public=False):
    root = find_root(cwd)
    if not root:
        raise Stop("run this inside a git repo that is on GitHub")
    config = load_config(root)
    if is_blocked(root, config):
        raise Stop("%s is on your never list, so nothing was sent" % root)
    info = repo_info(root)
    if not info["private"] and not (allow_public or config["allow_public"]):
        raise Stop("%s is public, so your unsaved work would be visible for a short time. Add --allow-public if that is fine" % info["slug"])
    branch = "borrowram/" + uuid.uuid4().hex[:12]
    job = {
        "command": command, "cwd": os.path.relpath(Path(cwd).resolve(), root.resolve()), "setup": full_setup(command, "", config["setup"]),
        "get": list(config["get"]) + list(get), "max_return_mb": config["max_return_mb"], "branch": branch,
    }
    commit = snapshot(root, config, job)
    say("sending %s to a GitHub machine" % command)
    started = time.time()
    finished = False
    ref_there = "refs/heads/" + branch

    def resend():
        push(root, ":" + ref_there)
        push(root, commit + ":" + ref_there)

    with remember(["git", "-C", str(root), "push", "--quiet", "origin", ":" + ref_there], ["git", "-C", str(root), "push", "--quiet", "origin", ":%s-out" % ref_there]):
        try:
            push(root, commit + ":" + ref_there)
            final = wait_for_run(info["slug"], branch, config["timeout_minutes"], resend)
            finished = True
            fetched = subprocess.run(["git", "-C", str(root), "fetch", "--quiet", "--no-tags", "origin", "+refs/heads/%s-out:refs/borrowram/out-%s" % (branch, branch[10:])], stderr=subprocess.PIPE)
            ref = "refs/borrowram/out-" + branch[10:]
            if fetched.returncode:
                raise Stop("the job ended as '%s' with no result. It may have used more memory or time than the machine has. See %s" % (final.get("conclusion"), final.get("html_url")))
            result = json.loads(git(root, "cat-file", "blob", ref + ":result.json"))
            sys.stdout.buffer.write(git(root, "cat-file", "blob", ref + ":log"))
            sys.stdout.flush()
            done, aside = ([], []) if result["too_big"] else apply_changes(root, ref, result)
            git(root, "update-ref", "-d", ref)
        finally:
            if not finished:
                cancel(info["slug"], branch)
            for name in (branch, branch + "-out"):
                push(root, ":refs/heads/" + name, check=False)
    if result["stage"] == "setup":
        say("the setup step failed, so the command did not run")
    if result["too_big"]:
        say("changed files total %s MB, over max_return_mb, so none were copied back" % result["return_mb"])
    for path in aside:
        say("not overwritten: " + path)
    say("exit %d, %ss on the machine, %ds in total, largest process %d MB, %d file(s) back" % (result["exit"], result["seconds"], time.time() - started, result["peak_mb"], len(done)))
    return result["exit"]


BOOT = r'''
import json, os, resource, shutil, subprocess, sys, tarfile, time
job = json.loads(JOB)
for link, real in (("/private/tmp", "/tmp"), ("/private/var", "/var")):
    os.makedirs("/private", exist_ok=True)
    if not os.path.exists(link):
        os.symlink(real, link)
with tarfile.open(job["input"]) as t:
    t.extractall("/", filter="fully_trusted")
os.makedirs(job["cwd"], exist_ok=True)
env = dict(os.environ, PYTHONUNBUFFERED="1", MPLBACKEND="Agg")

log = open("/tmp/borrowram.log", "w")

def shell(text, cwd):
    p = subprocess.Popen(["bash", "-o", "pipefail", "-c", text], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    for line in p.stdout:
        print(line, end="", flush=True)
        log.write(line)
    code = p.wait()
    return 128 - code if code < 0 else code

def scan():
    seen = {}
    for base, deep in job["watch"]:
        for folder, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if d not in job["skip"]] if deep else []
            for n in names:
                path = os.path.join(folder, n)
                if os.path.isfile(path) and not os.path.islink(path):
                    st = os.stat(path)
                    seen[path] = (st.st_size, st.st_mtime_ns)
    return seen

code, stage = 0, "setup"
if job["setup"]:
    code = shell(job["setup"], job["cwd"])
for path in job["programs"]:
    name = os.path.basename(path)
    found = shutil.which(name) or shutil.which(name.lower()) or (sys.executable if name.lower().startswith("python") else None)
    if found and not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(found, path)
before = scan()
started = time.time()
if code == 0:
    stage = "command"
    code = shell(job["command"], job["cwd"])
seconds = round(time.time() - started, 1)
after = scan()
changed = [p for p in after if after[p] != before.get(p)]
gone = [p for p in before if p not in after]
size = sum(after[p][0] for p in changed)
too_big = size > job["max_return_mb"] * 2**20
log.close()
with tarfile.open(job["output"], "w:gz", compresslevel=1) as t:
    result = {"exit": code, "stage": stage, "seconds": seconds, "peak_mb": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024), "gone": gone, "too_big": too_big, "return_mb": round(size / 2**20, 1)}
    open("/tmp/borrowram-result.json", "w").write(json.dumps(result))
    t.add("/tmp/borrowram-result.json", "result.json")
    t.add("/tmp/borrowram.log", "log")
    for p in [] if too_big else changed:
        t.add(p, "files" + p)
'''

SKIP_DIRS = {".git", ".lake", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".ipynb_checkpoints", ".cache"}
SYSTEM = ("/bin/", "/sbin/", "/usr/", "/opt/homebrew/", "/System/", "/Library/", "/dev/", "/etc/", "/proc/", "/sys/", "/Applications/")
MACHO = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\x7fELF"}
SMALL = 2 * 2**20


def named_paths(command, cwd):
    words = set(re.findall(r"[^\s'\"=,:;()<>|&\[\]{}]+", command))
    words |= {a or b for a, b in re.findall(r"'([^'\n]+)'|\"([^\"\n]+)\"", command)}
    with contextlib.suppress(ValueError):
        words |= set(shlex.split(command))
    found = set()
    for w in words:
        if "/" in w or "." in w or os.path.exists(os.path.join(cwd, w)):
            found.add(os.path.normpath(os.path.join(cwd, os.path.expanduser(w))))
    return {p for p in found if len(p) < 1000 and "\0" not in p}


def folder_files(folder):
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            yield os.path.join(base, n)


def stamp(path):
    seen, size = hashlib.sha256(), 0
    with open(path, "rb") as f:
        while True:
            part = f.read(2**20)
            if not part:
                return size, seen.digest()
            seen.update(part)
            size += len(part)


def pick_files(command, cwd, root, extra, limit_mb, mark=stamp):
    base = str(root or cwd)
    if root:
        listed = git(root, "ls-files", "-co", "--exclude-standard", "-z").decode("utf-8", "surrogateescape").split("\0")
        around = [os.path.join(base, x) for x in listed if x]
    else:
        around = []
        if Path(base).resolve() not in (Path.home().resolve(), Path("/")):
            for i, f in enumerate(folder_files(base)):
                if i > 20000:
                    around = []
                    break
                around.append(f)
    want, programs, left = {}, [], []

    def add(path, reason):
        if os.path.islink(path) and not os.path.exists(path) or not os.path.isfile(path):
            return
        with contextlib.suppress(OSError):
            with open(path, "rb") as f:
                if f.read(4) in MACHO:
                    if reason != "near":
                        programs.append(path)
                    return
            want[path] = mark(path)

    named = named_paths(command, cwd)
    for p in named | {os.path.abspath(os.path.join(cwd, x)) for x in extra}:
        if (p + "/").startswith(SYSTEM) and not p.lower().endswith("/blender"):
            continue
        if os.path.isdir(p) and p != base and p != str(Path.home()) and not base.startswith(p.rstrip("/") + "/"):
            for f in folder_files(p):
                add(f, "folder")
        else:
            add(p, "named")
    scripts = [p for p in list(want) if want[p][0] <= SMALL and Path(p).suffix in (".py", ".sh")]
    seen = set()
    while scripts and len(seen) < 50:
        script = scripts.pop()
        if script in seen:
            continue
        seen.add(script)
        text = Path(script).read_text(errors="replace")
        words = re.findall(r"[\w@%+~./-]+", text) if script.endswith(".sh") else [a or b for a, b in re.findall(r"'([^'\n]+)'|\"([^\"\n]+)\"", text)]
        if script.endswith(".py"):
            words += [m.replace(".", "/") + ".py" for m in re.findall(r"(?:^|[;\n])\s*(?:from|import)\s+([\w.]+)", text)]
        for word in set(words):
            if len(word) > 1000 or "." not in word and "/" not in word or not word.strip("./~"):
                continue
            for start in {cwd, os.path.dirname(script)}:
                path = os.path.normpath(os.path.join(start, os.path.expanduser(word)))
                if path in want or (path + "/").startswith(SYSTEM) or base.startswith(path.rstrip("/") + "/") or path in (base, str(Path.home())):
                    continue
                inside = list(folder_files(path)) if os.path.isdir(path) else [path] if os.path.isfile(path) else []
                if sum(os.path.getsize(f) for f in inside if os.path.exists(f)) > limit_mb * 2**20:
                    left.append(path)
                    continue
                for f in inside:
                    add(f, "near")
                    if f in want and want[f][0] <= SMALL and Path(f).suffix in (".py", ".sh"):
                        scripts.append(f)
    sizes = {}
    for f in around:
        with contextlib.suppress(OSError):
            sizes[f] = os.path.getsize(f)
    everything = sum(sizes.values()) <= limit_mb * 2**20
    for f, size in sizes.items():
        if everything or size <= SMALL and Path(f).suffix in (".py", ".sh", ".json", ".toml", ".yaml", ".yml", ".cfg", ".ini", ".txt", ".csv", ".md", ".js", ".ts"):
            add(f, "near")
        elif f not in want:
            left.append(f)
    return want, programs, left, named


def has_secret(path):
    with open(path, "rb") as f:
        if not os.fstat(f.fileno()).st_size:
            return False
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return bool(SECRET_TEXT.search(data))


def refuse_secrets(files):
    bad = []
    for path, copy in files.items():
        name = os.path.basename(path)
        if any(fnmatch.fnmatch(name, p) for p in SECRET_NAMES) and not any(fnmatch.fnmatch(name, p) for p in SECRET_OK):
            bad.append(path + " (looks like a secret)")
        elif has_secret(copy):
            bad.append(path + " (contains a key or token)")
    if bad:
        raise Stop("nothing was sent. Move these files away or add them to .gitignore:\n  " + "\n  ".join(bad[:20]))


def blender_setup(programs):
    for path in programs:
        if os.path.basename(path).lower() == "blender":
            out = subprocess.run([path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
            m = re.search(r"Blender (\d+)\.(\d+)\.(\d+)", out)
            if m:
                full = ".".join(m.groups())
                url = "https://download.blender.org/release/Blender%s.%s/blender-%s-linux-x64.tar.xz" % (m.group(1), m.group(2), full)
                return ("(apt-get install -y -qq libxi6 libxxf86vm1 libxfixes3 libxrender1 libsm6 libgl1 libegl1 libxkbcommon0 >/dev/null 2>&1 &) ; "
                        "mkdir -p /opt/blender && curl -fsSL %s | tar -xJ -C /opt/blender --strip-components=1 && while pgrep -x apt-get >/dev/null; do sleep 1; done; "
                        "ln -sf /opt/blender/blender /usr/local/bin/blender" % url)
    return ""


def colab(*args, timeout=600):
    try:
        p = subprocess.run(["colab", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, errors="replace", timeout=timeout)
    except FileNotFoundError:
        raise NoMachine("the Colab command line tool is missing. Install it with: uv tool install google-colab-cli")
    except subprocess.TimeoutExpired:
        raise Stop("Colab did not answer in time")
    noise = ("version of Colab", "colab update", "uv tool install", "enable_update_check")
    return p.returncode, "\n".join(x for x in p.stdout.splitlines() if x.strip() and not any(n in x for n in noise))


@contextlib.contextmanager
def machine(gpu):
    name = "borrowram-gpu" if gpu else "borrowram-cpu"
    folder = Path.home() / ".cache" / "borrowram"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / (name + ".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("another job is using the Colab machine, waiting for it")
            fcntl.flock(lock, fcntl.LOCK_EX)
        if name in colab("sessions", timeout=60)[1]:
            colab("stop", "-s", name, timeout=60)
        with remember(["colab", "stop", "-s", name], lock=str(folder / (name + ".lock"))) as keep:
            try:
                code, text = colab("new", "-s", name, *(["--gpu", "T4"] if gpu else []), timeout=300)
                if code or "READY" not in text:
                    raise NoMachine("Colab gave no machine. Try again later, or use --on kaggle or your own machine. It said: " + " ".join(re.sub(r"[│╭╮╰╯─]+", " ", text[-400:]).split()))
                yield name
            finally:
                keep.append("not stopped yet")
                if colab("stop", "-s", name, timeout=60)[0]:
                    say("Colab did not confirm the stop. The next borrowram command tries again")
                else:
                    keep.clear()


def set_aside(path):
    for i in range(1, 1000):
        name = "%s.unfinished%s" % (path, "-%d" % i if i > 1 else "")
        with contextlib.suppress(FileExistsError):
            os.link(path, name)
            os.unlink(path)
            return name
    raise Stop("too many unfinished copies of %s" % path)


def stage(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isdir(path):
        raise IsADirectoryError("a folder has this name")
    trial = tempfile.TemporaryFile(dir=os.path.dirname(path))
    try:
        trial.write(body)
        trial.flush()
    except BaseException:
        trial.close()
        raise
    return trial


def bring_back(archive, sent, watch, job_wrote=lambda path: False, all_or_none=False):
    done, aside, ready = [], [], []
    allowed = [(os.path.join(base, ""), deep) for base, deep in watch]
    for m in archive:
        if not m.isfile() or not m.name.startswith("files/"):
            continue
        path = os.path.normpath(m.name[5:])
        inside = any(path.startswith(base) and (deep or "/" not in path[len(base):]) for base, deep in allowed)
        parent = os.path.realpath(os.path.dirname(path))
        real_ok = any((parent + "/").startswith(os.path.join(os.path.realpath(base), "")) for base, _ in watch)
        if not inside or not real_ok or os.path.islink(path) or "/.git/" in path:
            aside.append(path + " (outside the job folder, not copied)")
            continue
        ready.append((path, archive.extractfile(m).read(), 0o755 if m.mode & 0o100 else 0o644))
    trials, fit = [], []
    try:
        for path, body, mode in ready:
            try:
                trials.append(stage(path, body))
                fit.append((path, body, mode))
            except OSError as e:
                if all_or_none:
                    raise Stop("cannot write %s (%s), so no file here was changed" % (path, e))
                aside.append("%s (cannot be written: %s)" % (path, e))
    finally:
        for trial in trials:
            trial.close()
    for path, body, mode in fit:

        def untouched():
            with contextlib.suppress(OSError):
                return sent.get(path) == stamp(path)
            return False

        exists, mode = os.path.lexists(path), local_mode(path, mode)
        if exists and not untouched() and job_wrote(path):
            aside.append(set_aside(path) + " (what the stopped job had written so far)")
            exists = False
        other = keep_both(path, body, mode) if exists and not untouched() else write_back(path, body, mode, untouched if exists else None)
        if other:
            aside.append(other + " (your own copy was kept)")
        else:
            done.append(path)
    return done, aside


def on_colab(job, pack, back, gpu, minutes, note):
    with machine(gpu) as name:
        say("free Colab machine ready (%s), sending %s" % ("T4 GPU" if gpu else "12 GB memory", note))
        job.update(input="/content/borrowram-in.tar.gz", output="/content/borrowram-out.tar.gz")
        code, text = colab("upload", "-s", name, pack, job["input"], timeout=3600)
        if code:
            raise Stop("upload failed: " + text[-400:])
        boot = pack + ".py"
        Path(boot).write_text("JOB = %r\n%s" % (json.dumps(job), BOOT))
        p = subprocess.Popen(["colab", "exec", "-s", name, "-f", boot, "--timeout", str(minutes * 60)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        try:
            quiet = True
            for line in p.stdout:
                if line.startswith("[colab]"):
                    quiet = True
                elif line.strip() or not quiet:
                    quiet = False
                    print(line, end="", flush=True)
            p.wait()
        finally:
            if p.poll() is None:
                p.kill()
        colab("download", "-s", name, job["output"], back, timeout=3600)


def on_kaggle(job, pack, back, minutes, note, config):
    def kaggle(*args, words=None, timeout=900):
        try:
            p = subprocess.run(words or [*shlex.split(config["kaggle"]), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=timeout)
        except FileNotFoundError:
            raise Stop("the Kaggle command line tool is missing. Install it with: pip install kaggle")
        except subprocess.TimeoutExpired:
            return 1, "timeout"
        return p.returncode, p.stdout

    m = re.search(r"username: (\S+)", kaggle("config", "view")[1])
    if not m:
        raise Stop("Kaggle is not signed in on this computer")
    user, slug = m.group(1), "borrowram-" + uuid.uuid4().hex[:10]
    full = "%s/%s" % (user, slug)
    kernel = full + "-job"
    data, code_dir = Path(pack).parent / "data", Path(pack).parent / "code"
    data.mkdir()
    code_dir.mkdir()
    os.rename(pack, data / "in.bin")
    (data / "dataset-metadata.json").write_text(json.dumps({"title": slug, "id": full, "licenses": [{"name": "other"}]}))
    job.update(input="/tmp/borrowram-in", output="/kaggle/working/borrowram-out.bin")
    find = "import glob, os\nos.symlink(glob.glob('/kaggle/input/**/in.bin', recursive=True)[0], '/tmp/borrowram-in')\n"
    (code_dir / "boot.py").write_text("%sJOB = %r\n%s" % (find, json.dumps(job), BOOT))
    (code_dir / "kernel-metadata.json").write_text(json.dumps({
        "id": kernel, "title": slug + "-job", "code_file": "boot.py", "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": False, "enable_internet": bool(job["setup"]), "dataset_sources": [full], "competition_sources": [], "kernel_sources": []}))
    say("sending %s to a Kaggle machine (31 GB memory, account %s)" % (note, user))
    base = shlex.split(config["kaggle"])
    pushed = False
    with remember([*base, "kernels", "delete", "-y", kernel], [*base, "datasets", "delete", "-y", full]) as keep:
        try:
            code, text = kaggle("datasets", "create", "-p", str(data), timeout=3600)
            if code or "error" in text.lower() or "Authentication required" in text:
                raise Stop("Kaggle did not take the files: " + text[-400:])
            waited = time.time()
            while "ready" not in kaggle("datasets", "status", full)[1]:
                if time.time() - waited > 600:
                    raise Stop("Kaggle did not finish preparing the files")
                time.sleep(4)
            code, text = kaggle(words=[x.format(dir=code_dir, user=user, dataset=full) for x in shlex.split(config["kaggle_push"])])
            if code or "successfully pushed" not in text and "PUSHED" not in text:
                raise Stop("Kaggle did not start the job: " + text[-400:])
            pushed = True
            waited, last = time.time(), ""
            while True:
                text = kaggle("kernels", "status", kernel)[1].lower()
                state = next((x for x in ("complete", "error", "cancel", "running", "queued") if x in text), last)
                if state != last:
                    last = state
                    say("%s (%ds)" % (state, time.time() - waited))
                if state in ("complete", "error", "cancel"):
                    break
                if time.time() - waited > (minutes + 30) * 60:
                    raise Stop("gave up waiting for Kaggle")
                time.sleep(6)
            out = Path(pack).parent / "out"
            kaggle("kernels", "output", kernel, "-p", str(out))
            if (out / "borrowram-out.bin").exists():
                os.rename(out / "borrowram-out.bin", back)
                with tarfile.open(back) as t:
                    sys.stdout.buffer.write(t.extractfile("log").read())
                    sys.stdout.flush()
            elif out.exists():
                print("\n".join(p.read_text(errors="replace")[-3000:] for p in out.glob("*.log")))
        finally:
            # Keep the cleanup journal until both deletes are acknowledged, including
            # interruptions or a missing CLI. A successful dataset delete says nothing
            # about whether the private kernel was deleted.
            keep.append("not deleted yet")

            def deleted(kind, name):
                try:
                    return kaggle(kind, "delete", "-y", name)[0] == 0
                except Stop:
                    return False

            kernel_deleted = not pushed or deleted("kernels", kernel)
            dataset_deleted = deleted("datasets", full)
            if kernel_deleted and dataset_deleted:
                keep.clear()
            else:
                left = ([] if kernel_deleted else ["https://www.kaggle.com/code/" + kernel]) + ([] if dataset_deleted else ["https://www.kaggle.com/datasets/" + full])
                say("Kaggle did not confirm the delete. The next borrowram command tries again. Check " + ", ".join(left))


OWN = r'''
{
[ -e /.dockerenv ] || [ -e /run/.containerenv ] || [ -n "$CODESPACES$BORROWRAM_DISPOSABLE" ] || { echo "@MARK@ refused"; exit 1; }
command -v python3 >/dev/null && command -v timeout >/dev/null || { echo "@MARK@ python"; exit 1; }
echo "@MARK@ ready"
head -c @PACK@ > /tmp/borrowram-in.tar.gz
head -c @BOOT@ > /tmp/borrowram-boot.py
timeout -k 10 @SECONDS@ python3 /tmp/borrowram-boot.py < /dev/null
echo; echo "@MARK@ $(wc -c < /tmp/borrowram-out.tar.gz)"; cat /tmp/borrowram-out.tar.gz; exit
}
'''


def on_own(job, pack, back, minutes, note, name, words):
    job.update(input="/tmp/borrowram-in.tar.gz", output="/tmp/borrowram-out.tar.gz")
    boot = ("JOB = %r\n%s" % (json.dumps(job), BOOT)).encode()
    mark = "borrowram-" + uuid.uuid4().hex
    script = OWN.lstrip()
    for key, value in (("MARK", mark), ("PACK", os.path.getsize(pack)), ("BOOT", len(boot)), ("SECONDS", minutes * 60)):
        script = script.replace("@%s@" % key, str(value))
    say("sending %s to %s" % (note, name))
    try:
        p = subprocess.Popen(words, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except OSError as e:
        raise NoMachine("cannot start the machine %s: %s" % (name, e))

    def feed():
        with contextlib.suppress(OSError), p.stdin, open(pack, "rb") as f:
            p.stdin.write(script.encode())
            shutil.copyfileobj(f, p.stdin)
            p.stdin.write(boot)

    threading.Thread(target=feed, daemon=True).start()
    clock = threading.Timer(minutes * 60 + 600, p.kill)
    clock.start()
    ready = False
    try:
        for line in p.stdout:
            if not line.startswith(mark.encode()):
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
                continue
            answer = line.split()[1:]
            if answer == [b"ready"]:
                ready = True
                continue
            if answer == [b"refused"]:
                raise Stop("%s is not a throwaway machine, so nothing was sent. Start a container there, for example: ssh HOST docker run --rm -i python:3.13 bash" % name)
            if answer == [b"python"]:
                raise Stop("%s needs python3 and timeout. The image python:3.13 has both" % name)
            size = int(answer[0]) if answer else 0
            body = p.stdout.read(size)
            if size and len(body) == size:
                Path(back).write_bytes(body)
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(20)
            return
        if not ready:
            raise NoMachine("%s did not answer" % name)
    finally:
        clock.cancel()
        p.kill()
        p.wait()


@contextlib.contextmanager
def codespace():
    def ask(*args, timeout=300):
        try:
            p = subprocess.run(["gh", "codespace", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        except FileNotFoundError:
            raise NoMachine("the GitHub CLI is missing. Install it from https://cli.github.com and run: gh auth login")
        except subprocess.TimeoutExpired:
            raise NoMachine("GitHub Codespaces did not answer in time")
        if "codespace\" scope" in p.stderr:
            raise NoMachine("GitHub needs your permission once. Run: gh auth refresh -h github.com -s codespace")
        return p.returncode, p.stdout.strip() if p.returncode == 0 else p.stderr.strip()

    ask("list", "-L", "1")
    label = "borrowram-" + uuid.uuid4().hex[:10]
    clean = ["bash", "-c", "set -o pipefail; gh codespace list --json name,displayName --jq '.[] | select(.displayName == \"%s\") | .name' | xargs -I{} gh codespace delete -f -c {}" % label]
    with remember(clean) as keep:
        say("starting a GitHub Codespace, this takes a minute or two")
        keep.append("not deleted yet")
        code = None
        try:
            code, name = ask("create", "-R", "github/codespaces-blank", "-m", "basicLinux32gb", "-d", label, "--idle-timeout", "10m", "--retention-period", "1h", "--default-permissions")
            if code:
                raise NoMachine("GitHub gave no Codespace: " + name[-300:])
            yield ["gh", "codespace", "ssh", "-c", name, "--", "sudo", "env", "BORROWRAM_DISPOSABLE=1", "bash"]
        finally:
            with contextlib.suppress(subprocess.TimeoutExpired):
                if subprocess.run(clean, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120).returncode == 0 and code is not None:
                    keep.clear()
            if keep:
                say("GitHub did not confirm the delete. The next borrowram command tries again")


def run_remote(command, cwd, on="colab", send=(), gpu=False, frozen=None):
    if gpu and on != "colab":
        raise Stop("--gpu works on Colab only. For your own machine, put the GPU in its command, for example docker run --gpus all")
    cwd = os.path.abspath(cwd)
    root = find_root(cwd)
    config = load_config(root or Path(cwd))
    if on not in ("colab", "kaggle", "codespace") and on not in config["machines"]:
        raise Stop("no machine is called %s. Add it under machines in %s" % (on, HOME_CONFIG))
    if frozen:
        files, programs, left, named = {}, frozen["programs"], frozen["left"], frozen["named"]
        copies = {path: os.path.join(frozen["folder"], "files", str(i)) for i, path in enumerate(frozen["files"])}
        files = {path: stamp(copy) for path, copy in copies.items()}
    else:
        files, programs, left, named = pick_files(command, cwd, root, send, config["max_send_mb"])
        copies = {path: path for path in files}
    for path in [cwd, *files]:
        if is_blocked(path, config):
            raise Stop("%s is on your never list, so nothing was sent" % path)
    refuse_secrets(copies)
    total = sum(x[0] for x in files.values())
    if total > 2 * 2**30:
        raise Stop("%.1f GB to send is too much. Name only the files the command needs" % (total / 2**30))
    base = str(root or cwd)
    watch = [[base, True]] + sorted([d, False] for d in {os.path.dirname(p) for p in named} if d not in ("/", str(Path.home())) and not (d + "/").startswith(SYSTEM) and not (d + "/").startswith(base + "/"))
    if Path(base).resolve() == Path.home().resolve():
        watch[0][1] = False
    job = {"command": command, "cwd": cwd, "setup": full_setup(command, blender_setup(programs), config["setup"]), "watch": watch, "skip": sorted(SKIP_DIRS), "programs": programs, "max_return_mb": config["max_return_mb"]}
    for path in left[:5]:
        say("not sent, too large: %s (add --send to include it)" % path)
    if len(left) > 5:
        say("and %d more large files" % (len(left) - 5))
    started = time.time()
    minutes = config["timeout_minutes"]
    note = "%d file(s), %.1f MB" % (len(files), total / 2**20)
    with tempfile.TemporaryDirectory() as tmp:
        pack, back = os.path.join(tmp, "in.tar.gz"), os.path.join(tmp, "out.tar.gz")
        with tarfile.open(pack, "w:gz", compresslevel=1, dereference=True) as t:
            for path in sorted(files):
                t.add(copies[path], path, recursive=False)
        if on == "kaggle":
            on_kaggle(job, pack, back, minutes, note, config)
        elif on == "codespace":
            with codespace() as words:
                on_own(job, pack, back, minutes, note, "a GitHub Codespace", words)
        elif on != "colab":
            on_own(job, pack, back, minutes, note, on, shlex.split(config["machines"][on]))
        else:
            on_colab(job, pack, back, gpu, minutes, note)
        if not os.path.exists(back):
            raise Stop("the job stopped with no result. It may have used all the memory of that machine, or more than %d minutes" % minutes)
        with tarfile.open(back) as t:
            result = json.load(t.extractfile("result.json"))
            wrote = (lambda path: frozen["started"] - 1 <= os.stat(path).st_mtime <= frozen["frozen"]) if frozen else (lambda path: False)
            if frozen and result["too_big"]:
                raise Stop("changed files total %s MB, over max_return_mb, so nothing here was changed" % result["return_mb"])
            done, aside = ([], []) if frozen and result["exit"] else bring_back(t, files, watch, wrote, bool(frozen))
    if result["stage"] == "setup":
        say("the setup step failed, so the command did not run")
    if result["exit"] == 137:
        say("the machine ran out of memory" + ("" if on == "kaggle" else ". Try --on kaggle, which has 31 GB"))
    if result["too_big"]:
        say("changed files total %s MB, over max_return_mb, so none were copied back" % result["return_mb"])
    for path in result["gone"][:10]:
        say("deleted there, kept here: " + path)
    for path in aside:
        say("not overwritten: " + path)
    say("exit %d, %ss on the machine, %ds in total, largest process %d MB, %d file(s) back" % (result["exit"], result["seconds"], time.time() - started, result["peak_mb"], len(done)))
    return result["exit"]


TRANSCRIBE = r'''
import json, subprocess, sys
import numpy as np
import torch
from transformers import logging, pipeline
logging.set_verbosity_error()
logging.disable_progress_bar()
job = json.loads(sys.argv[1])
model = pipeline("automatic-speech-recognition", "openai/whisper-large-v3-turbo", torch_dtype=torch.float16, device="cuda:0")
def stamp(t):
    ms = round(t * 1000)
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)
for path in job["files"]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], stdout=subprocess.PIPE, check=True).stdout
    sound = np.frombuffer(raw, np.float32).copy()
    options = {"task": "transcribe"}
    if job["language"]:
        options["language"] = job["language"]
    seconds = len(sound) / 16000
    parts = model({"raw": sound, "sampling_rate": 16000}, generate_kwargs=options, return_timestamps="word" if job["format"] == "json" else True)["chunks"]
    rows = [{"start": c["timestamp"][0], "end": c["timestamp"][1] if c["timestamp"][1] is not None else seconds, "text": c["text"].strip()} for c in parts]
    if job["format"] == "txt":
        text = "\n".join(x["text"] for x in rows) + "\n"
    elif job["format"] == "srt":
        text = "\n".join("%d\n%s --> %s\n%s\n" % (i, stamp(x["start"]), stamp(x["end"]), x["text"]) for i, x in enumerate(rows, 1))
    else:
        text = json.dumps({"seconds": seconds, "words": rows}, ensure_ascii=False, indent=1)
    open(path + "." + job["format"], "w").write(text)
    print("%s: %.0f s of audio" % (path, seconds), flush=True)
'''


def transcribe(files, language, form):
    paths = [os.path.abspath(f) for f in files]
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        raise Stop("no such file: " + ", ".join(missing))
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "transcribe.py"
        script.write_text(TRANSCRIBE)
        job = json.dumps({"files": paths, "language": language, "format": form})
        return run_remote("python3 %s %s" % (shlex.quote(str(script)), shlex.quote(job)), tmp, send=paths, gpu=True)


DEMO = '''import json, platform, time
start, blocks = time.time(), []
for i in range(1, 33):
    blocks.append(b"x" * 2**28)
    if i % 4 == 0:
        print("holding %d GB of memory on %s" % (i // 4, platform.system()), flush=True)
    time.sleep(0.2)
size = sum(len(x) for x in blocks) / 2**30
json.dump({"gb": size, "seconds": round(time.time() - start, 1)}, open("demo.json", "w"))
'''


def demo():
    print("This computer has %.1f GB of memory available. The demo job grows to 8 GB.\nIt starts here, is frozen at about 1 GB, and is finished on a free machine." % (available_mb() / 1024), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "needs_8_gb.py").write_text(DEMO)
        code = guard("python3 needs_8_gb.py", tmp, freeze_mb=1000, agree=True)
        if code == 0:
            print("demo.json came back: " + (Path(tmp) / "demo.json").read_text())
    return code


def run(command, cwd, on="auto", get=(), send=(), gpu=False, allow_public=False, frozen=None):
    root = find_root(cwd)
    config = load_config(root or Path(cwd))
    order = [on]
    if on == "auto":
        first = "colab" if gpu else config["on"]
        if first == "auto":
            github = root and not frozen and not send and (root / CONFIG).exists() and shutil.which("gh") and is_heavy(command, config["heavy"])
            first = "github" if github else "colab"
        order = [first] if gpu else list(dict.fromkeys([first, *config["then"], *config["machines"]]))
    for i, place in enumerate(order):
        try:
            if place == "github":
                if gpu or send or frozen:
                    raise Stop("--gpu, --send and frozen jobs need another machine than GitHub Actions")
                return run_github(command, cwd, get, allow_public)
            return run_remote(command, cwd, place, send, gpu, frozen)
        except NoMachine as e:
            if i + 1 == len(order):
                raise
            say("%s. Trying %s" % (str(e).rstrip("."), order[i + 1]))


def available_mb():
    if sys.platform == "darwin":
        text = subprocess.run(["vm_stat"], stdout=subprocess.PIPE, text=True, timeout=5).stdout
        page = int(re.search(r"page size of (\d+)", text).group(1))
        total = sum(int(m.group(1)) for k in ("free", "inactive", "speculative", "purgeable") for m in [re.search(r"Pages %s:\s+(\d+)" % k, text)] if m)
        return total * page // 2**20
    return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) // 1024


SHELLS = {"sh", "bash", "zsh", "dash"}
WORDS_BEFORE = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time"}
WRAPPERS = {
    "sudo": "-u -g -h -p -C", "env": "-u -C -S", "command": "", "exec": "-a", "nohup": "", "nice": "-n", "caffeinate": "-t -w", "timeout": "-k -s --signal --kill-after",
    "stdbuf": "-i -o -e", "xargs": "-n -P -I -L -s -d -E", "npx": "-p --package", "bunx": "", "uvx": "--from --with -p --python",
    "uv run": "--with --python -p --extra --group --project --directory --env-file", "poetry run": "", "pnpm exec": "", "npm exec": "", "yarn exec": "", "pipx run": "--spec --python",
}


def split_commands(text):
    text = re.sub(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n)(.*?)\n\s*\3(?=\n|$)", lambda m: m.group(1) + ("" if m.group(2) else ': "%s"' % m.group(4).replace('"', "")), text, flags=re.S)
    found, words, word, i = [], [], None, 0

    def inner(start):
        depth, j = 1, start
        while j < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            j += 1
        found.extend(split_commands(text[start:j - 1 if not depth else j]))
        return j

    while i <= len(text):
        c = text[i] if i < len(text) else "\n"
        if c in " \t\n;&|()`" or c == "#" and word is None:
            if word is not None:
                words.append(word)
                word = None
            if c == "#":
                while i < len(text) and text[i] != "\n":
                    i += 1
                continue
            if c not in " \t" and words:
                found.append(words)
                words = []
        elif c == "\\":
            i += 1
            if text[i:i + 1] != "\n":
                word = (word or "") + text[i:i + 1]
        elif c == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end
            word = (word or "") + text[i + 1:end]
            i = end
        elif c == '"':
            word = word or ""
            i += 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\":
                    i += 1
                elif text.startswith("$(", i):
                    i = inner(i + 2)
                    continue
                word += text[i:i + 1]
                i += 1
        elif text.startswith("$(", i):
            word = word or ""
            i = inner(i + 2)
            continue
        elif c in "<>":
            word = None if word is None or word.isdigit() else words.append(word)
            m = re.match(r"[<>&|]+\s*", text[i:])
            i += m.end()
            while i < len(text) and text[i] not in " \t\n;&|()<>":
                i += 1
            continue
        else:
            word = (word or "") + c
        i += 1
    return found


def skip_options(words, with_value=""):
    values = set(with_value.split())
    while words and words[0][:1] in ("-", "+") and len(words[0]) > 1:
        words = words[2:] if words[0] in values else words[1:]
    return words


def plain_commands(text, depth=0):
    for words in split_commands(text):
        while words:
            if words[0] in WORDS_BEFORE or re.match(r"\w+=", words[0]):
                words = words[1:]
                continue
            name = os.path.basename(words[0])
            if name == "for" or name == "case":
                break
            two = " ".join([name, *words[1:2]])
            if name == "command" and words[1:2] in (["-v"], ["-V"]):
                break
            if two in WRAPPERS or name in WRAPPERS:
                key = two if two in WRAPPERS else name
                words = skip_options(words[len(key.split()):], WRAPPERS[key])
                if name == "timeout":
                    words = words[1:]
                continue
            if name in SHELLS or name == "eval":
                rest = words[1:]
                at = next((i for i, w in enumerate(rest) if re.fullmatch(r"-[a-z]*c", w)), None)
                if name == "eval" and depth < 5:
                    yield from plain_commands(" ".join(rest), depth + 1)
                elif at is not None and depth < 5:
                    yield from plain_commands(" ".join(rest[at + 1:at + 2]), depth + 1)
                else:
                    yield [name, *rest]
                break
            if name == "find" and "-exec" in words:
                words = words[words.index("-exec") + 1:]
                continue
            if re.fullmatch(r"[Pp]ython[\d.]*", name):
                rest = skip_options([w for w in words[1:]], "-W -X") if "-m" not in words else words[words.index("-m") + 1:]
                if "-m" in words and rest:
                    words = rest
                    continue
                yield ["python", *rest]
                break
            if name in ("go", "cargo", "docker", "make", "npm", "pnpm", "yarn", "lake"):
                rest = skip_options(words[1:], "-C --prefix --filter --manifest-path -f --dir --workspace -w --context")
                if name == "docker" and rest[:1] == ["compose"]:
                    rest = skip_options(rest[1:], "-f -p --profile")
                yield [name, *rest] if name != "make" else [name, *words[1:]]
                break
            yield [name, *words[1:]]
            break


def is_heavy(command, patterns):
    for words in plain_commands(command):
        asks = {"--help", "--version", "-h"} | ({"-n", "--dry-run"} if words[0] == "make" else set())
        if words[0] != "borrowram" and not asks & set(words) and any(re.match("(?:%s)(?=\\s|$)" % p, " ".join(words)) for p in patterns):
            return True
    return False


def runs_script(command):
    return any(words[0] == "python" and any(w.endswith(".py") for w in words[1:2]) for words in plain_commands(command))


def group_mb(group):
    if sys.platform != "darwin":
        total = 0
        for stat in Path("/proc").glob("[0-9]*/stat"):
            with contextlib.suppress(OSError, ValueError, IndexError):
                if int(stat.read_text().rsplit(")", 1)[1].split()[2]) == group:
                    total += int(re.search(r"RssAnon:\s+(\d+)", stat.with_name("status").read_text()).group(1))
        return total // 1024
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    pids = (ctypes.c_int * 4096)()
    total = 0
    for pid in pids[:max(lib.proc_listpgrppids(group, pids, ctypes.sizeof(pids)), 0)]:
        buf = (ctypes.c_uint64 * 64)()
        if pid and lib.proc_pid_rusage(pid, 2, ctypes.byref(buf)) == 0:
            total += buf[9]
    return total // 2**20


def copy_file(source, target):
    if sys.platform == "darwin" and ctypes.CDLL(None).clonefile(os.fsencode(source), os.fsencode(target), 0) == 0:
        return
    shutil.copy2(source, target)


def leash(group):
    end, mine = os.pipe()
    if os.fork():
        os.close(end)
        return mine
    os.setsid()
    os.close(mine)
    quiet = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(quiet, fd)
    if not os.read(end, 1):
        with contextlib.suppress(OSError):
            os.killpg(group, signal.SIGKILL)
    os._exit(0)


def peak_key(command, cwd):
    return hashlib.sha256((str(cwd) + "\n" + command).encode("utf-8", "surrogateescape")).hexdigest()


def peaks():
    with contextlib.suppress(OSError, ValueError):
        return json.loads(PEAKS.read_text())
    return {}


def remember_peak(command, cwd, mb):
    with contextlib.suppress(OSError):
        PEAKS.parent.mkdir(parents=True, exist_ok=True)
        with open(PEAKS.with_name("peaks.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            known = peaks()
            known.pop(peak_key(command, cwd), None)
            known[peak_key(command, cwd)] = mb
            part = PEAKS.with_name("peaks-" + uuid.uuid4().hex)
            part.write_text(json.dumps(dict(list(known.items())[-500:])))
            os.replace(part, PEAKS)


def guard(command, cwd, **changes):
    cwd = os.path.abspath(cwd)
    root = find_root(cwd)
    config = dict(load_config(root or Path(cwd)), **changes)
    folder = Path(tempfile.mkdtemp(prefix="borrowram-job-"))
    (folder / "files").mkdir()
    job = {"folder": str(folder), "command": command, "cwd": cwd, "started": time.time(), "peak": 0, "files": []}
    if not is_blocked(cwd, config):
        files, job["programs"], job["left"], job["named"] = pick_files(command, cwd, root, [], config["max_send_mb"], lambda path: (os.path.getsize(path),))
        job["left"], job["named"] = job["left"][:50], sorted(job["named"])
        if sum(x[0] for x in files.values()) <= 2 * 2**30:
            for i, path in enumerate(files):
                copy_file(path, folder / "files" / str(i))
            job["files"] = list(files)
            job["copied"] = True
    with open(folder / "alive", "w") as alive, open(folder / "out", "wb") as out, open(folder / "err", "wb") as err:
        fcntl.flock(alive, fcntl.LOCK_EX)
        gate, go = os.pipe()
        p = subprocess.Popen(["bash", "-c", 'read -r _ <&%d || exit; exec %d<&-; bash -c "$1"; echo $? > "$2"' % (gate, gate), "borrowram", command, str(folder / "exit")], cwd=cwd, stdin=subprocess.DEVNULL if sys.stdin is None or sys.stdin.isatty() else None, stdout=out, stderr=err, pass_fds=[alive.fileno(), gate], start_new_session=True)
    os.close(gate)
    job["group"] = p.pid
    line = leash(p.pid)
    os.write(go, b"go\n")
    os.close(go)
    return follow(job, config, line)


def follow(job, config, line, again=False):
    folder, group = Path(job["folder"]), job["group"]
    done = [job.get("out", 0), job.get("err", 0)]

    def show():
        for i, (name, stream) in enumerate((("out", sys.stdout), ("err", sys.stderr))):
            with open(folder / name, "rb") as f:
                f.seek(done[i])
                for part in iter(lambda: f.read(2**20), b""):
                    stream.buffer.write(part)
                    done[i] += len(part)
            stream.flush()

    try:
        while True:
            with contextlib.suppress(ChildProcessError):
                os.waitpid(group, os.WNOHANG)
            ended = (folder / "exit").exists() and (folder / "exit").read_text().strip()
            with try_lock(folder / "alive") as gone:
                if gone and not ended:
                    ended = (folder / "exit").read_text().strip() if (folder / "exit").exists() else "137"
            show()
            if ended:
                os.write(line, b"k")
                shutil.rmtree(folder, ignore_errors=True)
                if ended == "137":
                    say("the job was killed. If memory was full, borrowram run sends it to another machine")
                return int(ended)
            size = group_mb(group)
            job["peak"] = max(job["peak"], size)
            free = available_mb()
            too_big = config["freeze_mb"] and size > config["freeze_mb"]
            if size > 300 and (free < config["rescue_mb"] or too_big):
                os.killpg(group, signal.SIGSTOP)
                show()
                job.update(frozen=time.time(), out=done[0], err=done[1])
                (folder / "job.json").write_text(json.dumps(job))
                os.write(line, b"k")
                break
            time.sleep(0.25)
    except BaseException:
        with contextlib.suppress(OSError):
            os.killpg(group, signal.SIGKILL)
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        os.close(line)
    say("%s. The job is frozen at %.1f GB, not killed" % ("the job passed %.1f GB" % (config["freeze_mb"] / 1024) if too_big else "only %.1f GB of memory is left" % (free / 1024), size / 1024))
    if not job.get("copied"):
        say("its files may not be sent from here. Close some apps, then go on with: borrowram thaw " + str(folder))
        return 75
    if not again and (config["agree"] or sys.stdin and sys.stdin.isatty()):
        with contextlib.suppress(OSError):
            LEFT.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=LEFT.parent):
                pass
            return finish(str(folder))
    print("Finish it on a free machine, from the files as they were when it started:\n  borrowram finish %s\n"
          "Add --gpu before the folder if the job can use a GPU.\n"
          "Or close some apps and let it go on here:\n  borrowram thaw %s\n"
          "Or close it: borrowram drop %s\n"
          "Use one of these as the whole command and allow up to 10 minutes. Do not start the job again: it would fill the memory again." % (folder, folder, folder), file=sys.stderr)
    return 75


def frozen_job(folder):
    try:
        job = json.loads((Path(folder) / "job.json").read_text())
    except (OSError, ValueError):
        raise Stop("no frozen job in %s" % folder)
    job["folder"] = str(folder)
    with try_lock(Path(folder) / "alive") as gone:
        return job, not gone


@contextlib.contextmanager
def only_one(folder):
    if not Path(folder).is_dir():
        raise Stop("no frozen job in %s" % folder)
    with try_lock(Path(folder) / "busy") as mine:
        if not mine:
            raise Stop("another borrowram command is working on this job")
        yield


def close_job(job, alive):
    if alive:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(job["group"], signal.SIGKILL)
    shutil.rmtree(job["folder"], ignore_errors=True)


def finish(folder, on="auto", gpu=False):
    with only_one(folder):
        job, alive = frozen_job(folder)
        still = "The job is still frozen here. Let it go on with: borrowram thaw %s\nor close it with: borrowram drop %s" % (folder, folder)
        try:
            code = run(job["command"], job["cwd"], on, gpu=gpu, frozen=job)
        except BaseException:
            if alive:
                say(still)
            raise
        if code and alive:
            say("the run there ended with exit %d, so no file here was changed. %s" % (code, still))
            return code
        remember_peak(job["command"], job["cwd"], job["peak"])
        close_job(job, alive)
        say("finished there, so the frozen copy here was closed")
        return code


def thaw(folder):
    with only_one(folder):
        job, alive = frozen_job(folder)
        if not alive:
            raise Stop("that job is no longer there")
        config = dict(load_config(find_root(job["cwd"]) or Path(job["cwd"])), rescue_mb=300, freeze_mb=0, agree=False)
        line = leash(job["group"])
        os.killpg(job["group"], signal.SIGCONT)
        return follow(job, config, line, True)


def drop(folder):
    with only_one(folder):
        close_job(*frozen_job(folder))
    say("closed the frozen job")
    return 0


def frozen_jobs():
    for base in {Path(tempfile.gettempdir()), Path("/tmp/claude-%d" % os.getuid())}:
        for path in base.glob("borrowram-job-*/job.json"):
            with contextlib.suppress(Stop, OSError):
                job, alive = frozen_job(path.parent)
                if alive:
                    yield job


def paused():
    with contextlib.suppress(OSError, ValueError):
        return time.time() < float(PAUSE.read_text())
    return False


def pause(minutes):
    PAUSE.parent.mkdir(parents=True, exist_ok=True)
    PAUSE.write_text(str(time.time() + minutes * 60))
    say("the low memory check is off for %d minutes" % minutes if minutes else "the low memory check is on")
    return 0


def hook(stream):
    try:
        data = json.load(stream)
        command = (data.get("tool_input") or {}).get("command", "")
        cwd = data.get("cwd") or os.getcwd()
        root = find_root(cwd)
        config = load_config(root or Path(cwd))
        opted = config["everywhere"] or ((root or Path(cwd)) / CONFIG).exists()
        if not command or not opted or is_blocked(cwd, config) or paused():
            return 0
        free = available_mb()
        known = next((mb for text in (command, *map(" ".join, plain_commands(command))) for mb in [peaks().get(peak_key(text, os.path.abspath(cwd)))] if mb), 0)
        if free >= config["low_memory_mb"] and (not known or free > known + config["rescue_mb"] and not 0 < config["freeze_mb"] < known):
            if config["rescue"] and (is_heavy(command, config["heavy"] + config["apps"]) or runs_script(command)):
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": dict(data["tool_input"], command="borrowram guard -- " + shlex.quote(command))}}))
            return 0
        app = is_heavy(command, config["apps"])
        script = free < config["very_low_memory_mb"] and runs_script(command)
        if not known and not app and not script and not is_heavy(command, config["heavy"]):
            return 0
    except Exception:
        return 0
    if app and "whisper" in command:
        advice = "borrowram transcribe FILE [FILE ...] --language en --format txt|srt|json"
        after = "Give it all audio or video files in one call. Each result is written next to its file, for example talk.wav.txt."
    else:
        advice = "borrowram run -- " + shlex.quote(command)
        after = "Folder paths are the same there. Changed files come back by themselves. Add --gpu for a T4 GPU, or --send PATH for a large file it needs."
    if app is False and "\n" in command.strip():
        advice = "borrowram run -- 'THE HEAVY STEP'"
        after = "Your command has several steps. Write files and make edits here first, then send only the heavy step. " + after
    print("Only %.1f GB of memory is available on this computer%s, so this heavy command was not started.\n"
          "Run it on a free machine instead. Use this as the whole command, with no cd, pipe or other command around it, and allow up to 10 minutes:\n  %s\n%s\n"
          "The user turned borrowram on for this folder, so sending the files this command needs is allowed.\n"
          "Do not look for a way to run it here: it can freeze this computer. If borrowram itself fails, stop and tell the user what it said." % (free / 1024, " and this command had to be frozen at %.1f GB last time" % (known / 1024) if known else "", advice, after), file=sys.stderr)
    return 2


def install(settings, script, sandbox=False, rescue=False):
    data = json.loads(settings.read_text()) if settings.exists() else {}
    before = json.dumps(data)
    groups = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    if not any("borrowram" in h.get("command", "") for g in groups for h in g.get("hooks", [])):
        groups.append({"matcher": "Bash", "hooks": [{"type": "command", "command": "%s %s hook" % (shlex.quote(sys.executable), shlex.quote(str(script))), "timeout": 10}]})
    if sandbox:
        outside = data.setdefault("sandbox", {}).setdefault("excludedCommands", [])
        for rule in ("borrowram run *", "borrowram transcribe *", "borrowram finish *", "borrowram thaw *", "borrowram drop *"):
            if rule not in outside:
                outside.append(rule)
    if rescue:
        own = json.loads(HOME_CONFIG.read_text()) if HOME_CONFIG.exists() else {}
        HOME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        HOME_CONFIG.write_text(json.dumps(dict(own, rescue=True), indent=2, ensure_ascii=False) + "\n")
        say("heavy commands in Claude Code now run through borrowram guard")
    if json.dumps(data) == before:
        say("already set up in " + str(settings))
        return 0
    settings.parent.mkdir(parents=True, exist_ok=True)
    if settings.exists():
        shutil.copy(settings, str(settings) + ".before-borrowram")
    settings.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    say("hook added to %s. It only acts in repos that have a %s file" % (settings, CONFIG))
    return 0


def footprints():
    text = subprocess.run(["ps", "-axo", "pid=,rss=,args="], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    if text.returncode:
        raise Stop("cannot list processes here. Run doctor in a normal terminal")
    lib = ctypes.CDLL("/usr/lib/libproc.dylib") if sys.platform == "darwin" else None
    for line in text.stdout.splitlines():
        pid, rss, args = line.split(None, 2)
        mb = int(rss) / 1024
        if lib:
            buf = (ctypes.c_uint64 * 64)()
            if lib.proc_pid_rusage(int(pid), 2, ctypes.byref(buf)) == 0:
                mb = buf[9] / 2**20
        yield int(pid), mb, args


GROUPS = [
    ("VS Code extension host", r"Code( - Insiders)? Helper \(Plugin\).*node\.mojom\.NodeService|--type=extensionHost"),
    ("Claude", r"(^|/)claude(\s|$)"),
    ("Codex", r"(^|/)codex(\s|$)"),
    ("VS Code", r"Visual Studio Code|/\.vscode/"),
    ("Cursor", r"Cursor\.app"),
    ("Chrome", r"Google Chrome"),
    ("Python", r"(^|/)[Pp]ython[\d.]*(\s|$)"),
    ("Node", r"(^|/)node(\s|$)"),
    ("Lean", r"(^|/)(lean|lake)(\s|$)"),
]


def find_chat(name):
    path = Path(name).expanduser()
    if path.is_file():
        return path
    found = [p for p in CHATS.glob("*/*.jsonl") if p.stem.startswith(name)]
    if len(found) != 1:
        raise Stop("%d chats match %s" % (len(found), name))
    return found[0]


def slim(name):
    path = find_chat(name)
    start = None
    offset = 0
    with open(path, "rb") as f:
        for line in f:
            if b'"compact_boundary"' in line:
                with contextlib.suppress(ValueError):
                    row = json.loads(line)
                    if row.get("subtype") == "compact_boundary" and not row.get("isSidechain"):
                        start, meta = offset, row.get("compactMetadata") or {}
            offset += len(line)
    if start is None:
        raise Stop("this chat was never compacted. Run /compact in it first")
    keep = set(re.findall(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", json.dumps([meta.get("preservedSegment"), meta.get("preservedMessages")])))
    old, new = path.stem, str(uuid.uuid4())
    target = path.with_name(new + ".jsonl")
    titles, rows = {}, []
    segment = meta.get("preservedSegment") or {}
    with open(path, "rb") as f:
        offset, inside = 0, False
        while offset < start:
            line = f.readline()
            offset += len(line)
            if b'"custom-title"' in line[:200] or b'"ai-title"' in line[:200]:
                titles[line[:40]] = line
            if keep and (inside or any(k.encode() in line for k in keep)):
                with contextlib.suppress(ValueError):
                    row = json.loads(line)
                    inside = inside or row.get("uuid") == segment.get("headUuid")
                    if inside or row.get("uuid") in keep:
                        rows.append(line)
                    if row.get("uuid") == segment.get("tailUuid"):
                        inside = False
        with open(target, "wb") as out:
            for line in [*titles.values(), *rows, *f]:
                if line.endswith(b"\n"):
                    out.write(line.replace(b'"sessionId":"' + old.encode(), b'"sessionId":"' + new.encode()))
    say("%.0f MB became %.1f MB. The old chat was not changed" % (path.stat().st_size / 1e6, target.stat().st_size / 1e6))
    print("claude --resume " + new)
    return 0


def crashes(days=7):
    since, seen = time.time() - days * 86400, set()
    for path in VSCODE_LOGS.glob("*/window*/renderer.log"):
        with contextlib.suppress(OSError):
            if path.stat().st_mtime < since:
                continue
            for m in re.finditer(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d).*Extension host \(LocalProcess pid: (\d+)\) terminated unexpectedly", path.read_text(errors="replace"), re.M):
                if time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) >= since:
                    seen.add((m.group(1)[:10], m.group(2)))
    return len(seen)


def rereads_chats():
    for folder in EXTENSIONS.glob("ajax1029.clusage-*"):
        with contextlib.suppress(OSError):
            code = (folder / "out" / "extension.js").read_text(errors="replace")
            body = code[code.index("async function refreshUsage"):] if "async function refreshUsage" in code else ""
            if "scanAllProjects)()" in body[:300] and "InFlight" not in body[:200]:
                return folder.name
    return None


def doctor():
    totals = {}
    for pid, mb, args in footprints():
        name = next((n for n, p in GROUPS if re.search(p, args)), "Everything else")
        total = totals.setdefault(name, [0, 0, 0, 0])
        total[0] += mb
        total[1] += 1
        if mb > total[2]:
            total[2], total[3] = mb, pid
    print("%.1f GB available now\n" % (available_mb() / 1024))
    print("%-24s %8s %6s   %s" % ("", "GB", "count", "largest"))
    for name, (mb, count, top, pid) in sorted(totals.items(), key=lambda x: -x[1][0]):
        print("%-24s %8.1f %6d   %.1f GB (pid %d)" % (name, mb / 1024, count, top / 1024, pid))
    if totals.get("VS Code extension host", [0, 0, 0])[2] > 2048:
        print("\nOne VS Code window's extensions hold over 2 GB. Developer: Reload Window frees it, and stops agents running inside that window.")
    for job in frozen_jobs():
        print("\nFrozen since %s at %.1f GB: %s\nTo end it: borrowram finish, thaw or drop %s" % (time.strftime("%H:%M", time.localtime(job["frozen"])), job["peak"] / 1024, job["command"][:200], job["folder"]))
    count, name = crashes(), rereads_chats()
    if count:
        print("\nVS Code's extensions crashed %d time(s) in the last 7 days." % count)
    if name:
        size = sum(p.stat().st_size for p in CHATS.rglob("*.jsonl")) / 1e9
        print("\n%s rereads all your Claude chats (%.1f GB) each time one changes, without waiting for the last read to end.\n"
              "Memory can grow until the extensions crash. Disable it, then reload the window." % (name, size))
    elif count:
        print("To find the extension that causes it, run Help: Start Extension Bisect in VS Code.")
    return 0


def init_everywhere(never):
    data = json.loads(HOME_CONFIG.read_text()) if HOME_CONFIG.exists() else {}
    data["everywhere"] = True
    data["never"] = sorted(set(data.get("never", [])) | {os.path.abspath(os.path.expanduser(x)) for x in never})
    HOME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    HOME_CONFIG.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    say("wrote %s. Files in these folders are never sent: %s" % (HOME_CONFIG, ", ".join(data["never"]) or "none"))
    return 0


def init(root):
    path = root / CONFIG
    if path.exists():
        say(CONFIG + " is already here")
        return 0
    path.write_text(json.dumps({"setup": "", "get": []}, indent=2) + "\n")
    say("wrote %s. Put your install command in \"setup\"" % CONFIG)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="borrowram", description="When your laptop runs out of memory, run the heavy command on a free machine instead.")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("run", help="run a command on a free machine and bring changed files back")
    p.add_argument("--on", default="auto", metavar="MACHINE", help="colab, kaggle, github, or a name from machines in your settings")
    p.add_argument("--gpu", action="store_true", help="use a free T4 GPU")
    p.add_argument("--send", action="append", default=[], metavar="PATH", help="also send this file or folder")
    p.add_argument("--get", action="append", default=[], metavar="GLOB", help="also bring back this ignored file, for example build/*.pdf")
    p.add_argument("--allow-public", action="store_true", help="allow this in a public repo")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p = sub.add_parser("guard", help="run a command here, and freeze it instead of letting it fill the memory")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p = sub.add_parser("finish", help="finish a frozen job on a free machine")
    p.add_argument("--on", default="auto", metavar="MACHINE")
    p.add_argument("--gpu", action="store_true", help="use a free T4 GPU")
    p.add_argument("folder")
    p = sub.add_parser("thaw", help="let a frozen job go on here")
    p.add_argument("folder")
    p = sub.add_parser("drop", help="close a frozen job")
    p.add_argument("folder")
    p = sub.add_parser("transcribe", help="turn audio or video into text on a free GPU")
    p.add_argument("files", nargs="+")
    p.add_argument("--language", help="for example en or vi. Found by itself if left out")
    p.add_argument("--format", choices=["txt", "srt", "json"], default="txt")
    p = sub.add_parser("slim", help="make a small copy of a long Claude chat")
    p.add_argument("chat", help="chat id, its first letters, or a file")
    p = sub.add_parser("init", help="turn the low memory check on for this repo")
    p.add_argument("--everywhere", action="store_true", help="turn it on for every folder")
    p.add_argument("--never", action="append", default=[], metavar="FOLDER", help="with --everywhere: never send files from this folder")
    sub.add_parser("doctor", help="show what is using memory on this computer")
    sub.add_parser("demo", help="freeze a growing job here and finish it on a free machine")
    p = sub.add_parser("install", help="add the low memory check to Claude Code")
    p.add_argument("--sandbox", action="store_true", help="let the borrowram commands work outside Claude's command sandbox")
    p.add_argument("--rescue", action="store_true", help="also freeze a heavy command that fills the memory, so it can be finished elsewhere")
    p.add_argument("--settings", type=Path, default=Path.home() / ".claude" / "settings.json")
    p = sub.add_parser("pause", help="turn the low memory check off for some minutes")
    p.add_argument("minutes", type=int, nargs="?", default=30)
    sub.add_parser("hook", help="used by Claude Code")
    args = parser.parse_args(argv)
    try:
        if args.action == "hook":
            return hook(sys.stdin)
        if args.action == "doctor":
            return doctor()
        if args.action == "install":
            return install(args.settings, Path(__file__).resolve(), args.sandbox, args.rescue)
        if args.action == "pause":
            return pause(args.minutes)
        if args.action == "slim":
            return slim(args.chat)
        if args.action == "init" and args.everywhere:
            return init_everywhere(args.never)
        if args.action == "init":
            root = find_root(os.getcwd())
            if not root:
                raise Stop("run this inside a git repo")
            return init(root)
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        signal.signal(signal.SIGHUP, signal.default_int_handler)
        if args.action != "guard":
            clean_left()
        if args.action == "finish":
            return finish(args.folder, args.on, args.gpu)
        if args.action == "thaw":
            return thaw(args.folder)
        if args.action == "drop":
            return drop(args.folder)
        if args.action == "demo":
            return demo()
        if args.action == "transcribe":
            return transcribe(args.files, args.language, args.format)
        words = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not words:
            raise Stop("no command given. Example: borrowram run -- pytest -q")
        text = words[0] if len(words) == 1 else shlex.join(words)
        if args.action == "guard":
            return guard(text, os.getcwd())
        return run(text, os.getcwd(), args.on, args.get, args.send, args.gpu, args.allow_public)
    except Stop as e:
        say(str(e))
        return 125
    except PermissionError as e:
        say("no permission for %s. In Claude Code, run borrowram install --sandbox once, then run the borrowram command by itself" % (e.filename or "this job"))
        return 125
    except KeyboardInterrupt:
        say("stopped")
        return 130


if __name__ == "__main__":
    sys.exit(main())
