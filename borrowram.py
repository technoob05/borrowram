#!/usr/bin/env python3
import argparse
import ctypes
import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

VERSION = "0.1.0"
CONFIG = ".borrowram.json"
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
    "heavy": [
        r"pytest", r"unittest", r"tox", r"cargo\s+(build|test|check|clippy|bench)", r"lake\s+(build|env|exe)", r"lean",
        r"go\s+(build|test|vet)", r"(npm|pnpm|yarn|bun)\s+(run\s+)?(build|test)", r"tsc", r"jest", r"vitest",
        r"make", r"ninja", r"cmake\s+--build", r"latexmk", r"mvn", r"(\./)?gradlew?", r"docker\s+build",
    ],
}
SECRET_NAMES = [".env", ".env.*", "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*", "credentials.json", "kaggle.json", ".netrc", ".npmrc", ".pypirc"]
SECRET_OK = [".env.example", ".env.sample", ".env.template", "*.pub"]
SECRET_TEXT = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_[A-Za-z0-9_]{60,}|\bsk-ant-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bhf_[A-Za-z0-9]{30,}")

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


def say(text):
    print("borrowram: " + text, file=sys.stderr, flush=True)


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
    path = root / CONFIG
    extra = json.loads(path.read_text()) if path.exists() else {}
    unknown = set(extra) - set(DEFAULTS)
    if unknown:
        raise Stop("unknown key in %s: %s" % (CONFIG, ", ".join(sorted(unknown))))
    return dict(DEFAULTS, **extra)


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
        elif size < 2**20 and SECRET_TEXT.search(git(root, "cat-file", "blob", sha, env=env)):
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


def apply_changes(root, ref, result):
    done, aside = [], []
    base = root.resolve()
    for c in result["changes"]:
        path = root / c["path"]
        parent = path.parent.resolve()
        if c["mode"] in ("120000", "160000") or path.is_symlink() or not (parent == base or base in parent.parents):
            aside.append(c["path"] + " (link, not copied)")
            continue
        local = git_text(root, "hash-object", "--", c["path"]) if path.is_file() else "0" * 40
        if local == c["new"]:
            continue
        if path.is_dir() or local != c["old"]:
            if c["status"] == "D":
                aside.append(c["path"] + " (deleted there, kept here)")
                continue
            path = path.with_name(path.name + ".borrowram")
            aside.append(str(path.relative_to(root)) + " (you changed the original meanwhile)")
        elif c["status"] == "D":
            path.unlink()
            done.append(c["path"])
            continue
        else:
            done.append(c["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(git(root, "cat-file", "--filters", "%s:files/%s" % (ref, c["path"])))
        path.chmod(0o755 if c["mode"] == "100755" else 0o644)
    return done, aside


def run(command, cwd, get=(), allow_public=False):
    root = find_root(cwd)
    if not root:
        raise Stop("run this inside a git repo that is on GitHub")
    config = load_config(root)
    info = repo_info(root)
    if not info["private"] and not (allow_public or config["allow_public"]):
        raise Stop("%s is public, so your unsaved work would be visible for a short time. Add --allow-public if that is fine" % info["slug"])
    branch = "borrowram/" + uuid.uuid4().hex[:12]
    job = {
        "command": command, "cwd": os.path.relpath(Path(cwd).resolve(), root.resolve()), "setup": config["setup"],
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


def available_mb():
    if sys.platform == "darwin":
        text = subprocess.run(["vm_stat"], stdout=subprocess.PIPE, text=True, timeout=5).stdout
        page = int(re.search(r"page size of (\d+)", text).group(1))
        total = sum(int(m.group(1)) for k in ("free", "inactive", "speculative", "purgeable") for m in [re.search(r"Pages %s:\s+(\d+)" % k, text)] if m)
        return total * page // 2**20
    return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) // 1024


def is_heavy(command, patterns):
    launch = r"(?:^|[\n;&|(])\s*(?:\w+=\S*\s+)*(?:(?:time|nice|env|uv\s+run|poetry\s+run|npx|bunx|python3?\s+-m)\s+)*(?:\S*/)?(?:%s)(?=\s|$|[;&|)])"
    return any(re.search(launch % p, command) for p in patterns)


def hook(stream):
    try:
        data = json.load(stream)
        command = (data.get("tool_input") or {}).get("command", "")
        root = find_root(data.get("cwd") or os.getcwd())
        if not command or not root or not (root / CONFIG).exists() or "borrowram" in command or "BORROWRAM_LOCAL=1" in command:
            return 0
        config = load_config(root)
        free = available_mb()
        if free >= config["low_memory_mb"] or not is_heavy(command, config["heavy"]):
            return 0
    except Exception:
        return 0
    print("Only %.1f GB of memory is available on this computer, so this heavy command was not started.\n"
          "Run it on a GitHub machine instead (allow up to 10 minutes):\n  borrowram run -- %s\n"
          "Changed files come back by themselves. If it must run here, put BORROWRAM_LOCAL=1 in front of it."
          % (free / 1024, shlex.quote(command)), file=sys.stderr)
    return 2


def install(settings, script):
    data = json.loads(settings.read_text()) if settings.exists() else {}
    groups = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    if any("borrowram" in h.get("command", "") for g in groups for h in g.get("hooks", [])):
        say("the hook is already in " + str(settings))
        return 0
    groups.append({"matcher": "Bash", "hooks": [{"type": "command", "command": "%s %s hook" % (shlex.quote(sys.executable), shlex.quote(str(script))), "timeout": 10}]})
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
    parser = argparse.ArgumentParser(prog="borrowram", description="When your laptop runs out of memory, run this repo's builds and tests on a GitHub machine.")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("run", help="run a command on a GitHub machine and bring changed files back")
    p.add_argument("--get", action="append", default=[], metavar="GLOB", help="also bring back this ignored file, for example build/*.pdf")
    p.add_argument("--allow-public", action="store_true", help="allow this in a public repo")
    p.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("init", help="turn the low memory check on for this repo")
    sub.add_parser("doctor", help="show what is using memory on this computer")
    p = sub.add_parser("install", help="add the low memory check to Claude Code")
    p.add_argument("--settings", type=Path, default=Path.home() / ".claude" / "settings.json")
    sub.add_parser("hook", help="used by Claude Code")
    args = parser.parse_args(argv)
    try:
        if args.action == "hook":
            return hook(sys.stdin)
        if args.action == "doctor":
            return doctor()
        if args.action == "install":
            return install(args.settings, Path(__file__).resolve())
        if args.action == "init":
            root = find_root(os.getcwd())
            if not root:
                raise Stop("run this inside a git repo")
            return init(root)
        words = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not words:
            raise Stop("no command given. Example: borrowram run -- pytest -q")
        return run(words[0] if len(words) == 1 else shlex.join(words), os.getcwd(), args.get, args.allow_public)
    except Stop as e:
        say(str(e))
        return 125
    except KeyboardInterrupt:
        say("stopped")
        return 130


if __name__ == "__main__":
    sys.exit(main())
