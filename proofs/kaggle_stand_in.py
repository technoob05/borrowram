import json, os, subprocess, sys, tempfile
from pathlib import Path

FAKE = '''#!%s
import json, os, shutil, subprocess, sys
from pathlib import Path
base = Path(%r)
a = sys.argv[1:]
with open(base / "calls", "a") as f:
    f.write(" ".join(a[:2]) + "\\n")
where = lambda name: base / name.replace("/", "_")
if a[:2] == ["config", "view"]:
    print("- username: tester")
elif a[:2] == ["datasets", "create"]:
    d = Path(a[a.index("-p") + 1])
    shutil.copytree(d, where(json.loads((d / "dataset-metadata.json").read_text())["id"]))
elif a[:2] == ["datasets", "status"]:
    print("ready")
elif a[:2] == ["kernels", "push"]:
    d = Path(a[a.index("-p") + 1])
    meta = json.loads((d / "kernel-metadata.json").read_text())
    k = where(meta["id"])
    (k / "out").mkdir(parents=True)
    os.chmod(k / "out", 0o777)
    data = where(meta["dataset_sources"][0])
    p = subprocess.run(["docker", "run", "--rm", "--network", "none", "-w", "/kaggle/working", "-v", "%%s:/kaggle/input/data:ro" %% data, "-v", "%%s:/kaggle/working" %% (k / "out"),
                        "-v", "%%s:/code:ro" %% d, "python:3.13", "python3", "/code/" + meta["code_file"]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (k / "state").write_text("complete" if p.returncode == 0 else "error")
    (k / "job.log").write_bytes(p.stdout)
    print("Kernel version 1 successfully pushed")
elif a[:2] == ["kernels", "status"]:
    print("has status " + (where(a[2]) / "state").read_text())
elif a[:2] == ["kernels", "output"]:
    out = Path(a[a.index("-p") + 1])
    out.mkdir(exist_ok=True)
    for p in (where(a[2]) / "out").iterdir():
        shutil.copy(p, out / p.name)
    shutil.copy(where(a[2]) / "job.log", out)
elif a[1] == "delete":
    subprocess.run(["sudo", "-n", "rm", "-rf", str(where(a[3]))]) if where(a[3]).exists() else sys.exit(1)
else:
    sys.exit(2)
'''

JOB = '''import os, sys, time
there = os.path.exists("/.dockerenv")
text = open("in.txt").read()
open("half.txt", "w").write("half")
keep = []
for i in range(8):
    keep.append(b"x" * 2**27)
    time.sleep(0.3 if not there else 0)
if there and os.path.exists("fail"):
    sys.exit(5)
open("k\\u1ebft qu\\u1ea3.txt", "w").write(text + " finished " + ("there" if there else "here"))
open("half.txt", "w").write("whole")
'''


def case(base, fail):
    work = base / ("fail" if fail else "pass")
    work.mkdir()
    fake = work / "kaggle"
    state = work / "state"
    state.mkdir()
    fake.write_text(FAKE % (sys.executable, str(state)))
    fake.chmod(0o755)
    job = work / "job"
    job.mkdir()
    (job / "job.py").write_text(JOB)
    (job / "in.txt").write_text("input")
    if fail:
        (job / "fail").write_text("")
    config = work / "config.json"
    config.write_text(json.dumps({"everywhere": True, "on": "kaggle", "kaggle": str(fake), "kaggle_push": str(fake) + " kernels push -p {dir}", "freeze_mb": 400, "agree": True}))
    env = dict(os.environ, BORROWRAM_CONFIG=str(config), HOME=str(work))
    tool = [sys.executable, str(Path(__file__).resolve().parents[1] / "borrowram.py")]
    p = subprocess.run([*tool, "guard", "--", "python3", "job.py"], cwd=job, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=240)
    print(p.stdout)
    calls = (state / "calls").read_text().split("\n")
    assert "frozen at" in p.stdout and "sending" in p.stdout
    assert "kernels delete" in calls and "datasets delete" in calls
    assert [x.name for x in state.iterdir()] == ["calls"], "something was left online"
    result = job / "k\u1ebft qu\u1ea3.txt"
    if fail:
        assert p.returncode == 5 and not result.exists() and (job / "half.txt").read_text() == "half"
        assert "still frozen here" in p.stdout
        folder = p.stdout.split("borrowram thaw ")[1].split()[0]
        q = subprocess.run([*tool, "thaw", folder], cwd=job, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
        print(q.stdout)
        assert q.returncode == 0 and result.read_text() == "input finished here"
    else:
        assert p.returncode == 0 and result.read_text() == "input finished there"
    assert (job / "half.txt").read_text() == "whole"


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    case(Path(d), False)
    case(Path(d), True)
print("Kaggle stand-in: a frozen job finished there, and a failed one stayed here and went on")
