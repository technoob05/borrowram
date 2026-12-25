import sys
from collections import deque


def problem(state):
    job, watched, files, lock, procs, closed = state
    guard, finish, thaw = procs
    if job == "runs" and not watched and "dead" in (guard, thaw):
        return "the job runs and nobody watches it"
    if closed and files != "all":
        return "the job here was closed and its results are not here"
    if finish == "write" and job == "runs":
        return "results are written while the job here is running"
    return None


def moves(state, gate, one, strict):
    job, watched, files, lock, (guard, finish, thaw), closed = state
    free = lambda who: None if lock == who else lock

    if guard not in ("dead", "end"):
        yield job, watched, files, lock, ("dead", finish, thaw), closed
    if guard == "start":
        yield "held" if gate else "runs", watched, files, lock, ("launched", finish, thaw), closed
    if guard == "launched":
        yield job, True, files, lock, ("watching", finish, thaw), closed
    if guard == "watching" and job == "held":
        yield "runs", watched, files, lock, (guard, finish, thaw), closed
    if guard == "watching" and job == "runs":
        yield "frozen", False, files, lock, ("end", finish, thaw), closed
        yield "over", False, "all", lock, ("end", finish, thaw), closed
    if job == "held" and guard == "dead":
        yield "over", False, files, lock, (guard, finish, thaw), closed
    if job == "runs" and watched and (guard == "dead" and thaw == "idle" or thaw == "dead"):
        yield "over", False, files, lock, (guard, finish, thaw), closed

    open_ = lambda who: lock is None if one else True
    if finish not in ("idle", "dead", "end"):
        yield job, watched, files, free("finish"), (guard, "dead", thaw), closed
    if finish == "idle" and guard == "end" and job == "frozen" and open_("finish"):
        yield job, watched, files, "finish", (guard, "away", thaw), closed
    if finish == "away":
        yield job, watched, files, lock, (guard, "write", thaw), closed
        yield job, watched, files, free("finish") if strict else lock, (guard, "end" if strict else "close", thaw), closed
    if finish == "write":
        yield job, watched, "all", lock, (guard, "close", thaw), closed
    if finish == "close":
        yield "over", False, files, free("finish"), (guard, "end", thaw), True

    if thaw not in ("idle", "dead", "end"):
        yield job, watched, files, free("thaw"), (guard, finish, "dead"), closed
    if thaw == "idle" and guard == "end" and job == "frozen" and open_("thaw"):
        yield job, watched, files, "thaw", (guard, finish, "ready"), closed
    if thaw == "ready" and job == "frozen":
        if gate:
            yield job, True, files, lock, (guard, finish, "watched"), closed
        else:
            yield "runs", watched, files, lock, (guard, finish, "resumed"), closed
    if thaw == "watched" and job == "frozen":
        yield "runs", watched, files, lock, (guard, finish, "watching"), closed
    if thaw == "resumed":
        yield job, True, files, lock, (guard, finish, "watching"), closed
    if thaw == "watching" and job == "runs":
        yield "over", False, "all", free("thaw"), (guard, finish, "end"), closed
        yield "frozen", False, files, free("thaw"), (guard, finish, "end"), closed


def explore(*rules):
    start = ("none", False, "none", None, ("start", "idle", "idle"), False)
    seen, queue = {start: None}, deque([start])
    while queue:
        state = queue.popleft()
        wrong = problem(state)
        if wrong:
            path = []
            while state is not None:
                path.append(state)
                state = seen[state]
            return len(seen), wrong, path[::-1]
        for new in moves(state, *rules):
            if new not in seen:
                seen[new] = state
                queue.append(new)
    return len(seen), None, []


if __name__ == "__main__":
    bad = 0
    for name, rules in (("job starts before it is watched", (False, True, True)), ("two commands on one job", (True, False, True)), ("closed after a failed run", (True, True, False)), ("0.5.0", (True, True, True))):
        count, wrong, path = explore(*rules)
        print("%-32s %4d states  %s" % (name, count, wrong or "no problem in any order of steps"))
        for state in path:
            print("    job=%s watched=%s results=%s guard=%s finish=%s thaw=%s" % (state[0], state[1], state[2], *state[4]))
        bad += (wrong is None) != (name == "0.5.0")
    sys.exit(bad)
