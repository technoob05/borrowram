import sys
from collections import deque


def explore(runs, locked_clean, keep_on_failure, failures=1):
    start = (None, None, (), tuple(("begin", None) for _ in range(runs)), failures)
    seen, queue = {start: None}, deque([start])
    while queue:
        state = queue.popleft()
        machine, lock, notes, procs, fails = state
        dead = {i for i, p in enumerate(procs) if p[0] in ("dead", "end")}
        problem = None
        for i, (at, _) in enumerate(procs):
            if at == "work" and machine != i:
                problem = "run %d is working and its machine is gone" % i
        if machine is not None and not notes:
            problem = "a machine is on and no note says so"
        if problem:
            path = []
            while state is not None:
                path.append(state)
                state = seen[state]
            return len(seen), problem, path[::-1]
        for i, (at, arg) in enumerate(procs):
            for change in moves(i, at, arg, machine, lock, notes, dead, fails, locked_clean, keep_on_failure):
                m, l, n, step, f = change
                new = (m, l, n, procs[:i] + (step,) + procs[i + 1:], f)
                if new not in seen:
                    seen[new] = state
                    queue.append(new)
    return len(seen), None, []


def moves(i, at, arg, machine, lock, notes, dead, fails, locked_clean, keep):
    def drop(x):
        return tuple(n for n in notes if n != x)

    if at in ("dead", "end"):
        return
    free = None if lock == i else lock
    yield machine, free, notes, ("dead", None), fails
    if at == "begin":
        yield machine, lock, notes, ("wait", None), fails
        for n in notes:
            if n in dead:
                if not locked_clean:
                    yield machine, lock, notes, ("clean", n), fails
                elif lock is None:
                    yield machine, i, notes, ("clean", n), fails
    elif at == "clean":
        yield None, lock, notes, ("forget", arg), fails
        if fails:
            yield machine, free, notes, ("wait", None), fails - 1
    elif at == "forget":
        yield machine, free, drop(arg), ("begin", None), fails
    elif at == "wait" and lock is None:
        yield machine, i, notes, ("check", None), fails
    elif at == "check":
        yield None, lock, notes, ("note", None), fails
    elif at == "note":
        yield machine, lock, notes + (i,), ("new", None), fails
    elif at == "new":
        yield i, lock, notes, ("work", None), fails
    elif at == "work":
        yield machine, lock, notes, ("stop", None), fails
    elif at == "stop":
        yield None, lock, notes, ("done", None), fails
        if fails:
            yield machine, lock, notes, ("give up" if keep else "done", None), fails - 1
    elif at == "done":
        yield machine, None, drop(i), ("end", None), fails
    elif at == "give up":
        yield machine, None, notes, ("end", None), fails


if __name__ == "__main__":
    wrong = 0
    for name, locked, keep, good in (("0.3.2", False, False, False), ("only the lock fixed", True, False, False), ("only the note fixed", False, True, False), ("0.4.0", True, True, True)):
        count, problem, path = explore(3, locked, keep)
        print("%-20s %7d states  %s" % (name, count, problem or "no problem in any order of steps"))
        for state in path:
            print("    machine=%s lock=%s notes=%s runs=%s" % (state[0], state[1], state[2], " ".join(p[0] for p in state[3])))
        wrong += (problem is None) != good
    sys.exit(wrong)
