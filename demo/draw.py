import html
import re
from pathlib import Path

HERE = Path(__file__).parent
ROWS = ["$ borrowram demo", *(HERE / "output.txt").read_text().splitlines()]
WAIT = [1.0, 1.0, 1.0, 0.9, 1.8, 1.4] + [0.45] * 8 + [1.0, 1.0, 5.0]
WIDTH, TOP = 880, 66 + len(ROWS) * 24


def items():
    end = len(ROWS)
    for i, row in enumerate(ROWS):
        kind = "cmd" if i == 0 else "tool" if row.startswith("borrowram:") else "out"
        yield i, end, '<text class="%s" x="24" y="%d">%s</text>' % (kind, 64 + i * 24, html.escape(row))
    frozen = next(i for i, x in enumerate(ROWS) if "frozen at 1.0" in x and x.startswith("borrowram"))
    closed = next(i for i, x in enumerate(ROWS) if "was closed" in x)
    levels = {"Darwin": [], "Linux": []}
    for i, row in enumerate(ROWS):
        m = re.match(r"holding (\d) GB of memory on (\w+)", row)
        if m:
            levels[m.group(2)].append((i, int(m.group(1))))
    y = TOP + 18
    for name, title, x in (("Darwin", "Your laptop", 24), ("Linux", "A free machine", 450)):
        yield 0, end, '<text class="cmd" x="%d" y="%d">%s</text><rect x="%d" y="%d" width="406" height="34" rx="7" fill="#1f2833"/>' % (x, y, title, x, y + 14)
        for n, (i, gb) in enumerate(levels[name]):
            stop = levels[name][n + 1][0] if n + 1 < len(levels[name]) else closed if name == "Linux" else frozen
            yield i, stop, '<rect x="%d" y="%d" width="%g" height="34" rx="7" fill="#e4472e"/><text class="cmd" x="%d" y="%d">%d GB</text>' % (x, y + 14, gb * 50.75, x + 10, y + 36, gb)
    yield frozen, closed, '<rect x="24" y="%d" width="50.75" height="34" rx="7" fill="#8fd3ff"/><text x="86" y="%d" fill="#8fd3ff" font-weight="700">frozen, not killed</text>' % (y + 14, y + 36)
    yield closed, end, '<text class="tool" x="36" y="%d">result is here, memory is free</text><text class="tool" x="462" y="%d">done and released</text>' % (y + 36, y + 36)


def frame(shown):
    return page("".join(body for first, last, body in items() if first <= shown < last))


def moving():
    total, marks = sum(WAIT), [sum(WAIT[:i]) for i in range(len(WAIT) + 1)]
    out = []
    for n, (first, last, body) in enumerate(items()):
        a, b = 100 * marks[first] / total, 100 * marks[last] / total
        steps = "0%%,%.2f%%{opacity:0}" % a if first else ""
        steps += "%.2f%%,%.2f%%{opacity:1}" % (a + 0.01 if first else 0, b - 0.01 if b < 100 else 100)
        steps += "%.2f%%,100%%{opacity:0}" % b if b < 100 else ""
        still = "" if last == len(ROWS) else " passing"
        out.append('<style>@keyframes k%d{%s}</style><g class="on%s" style="animation:k%d %.1fs infinite">%s</g>' % (n, steps, still, n, total, body))
    return page("".join(out))


def page(body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="ui-monospace,Menlo,Consolas,monospace" font-size="14">'
            '<style>.cmd{fill:#fff;font-weight:700}.tool{fill:#7ee0a1}.out{fill:#c9d1d9}@media (prefers-reduced-motion:reduce){.on{animation:none!important}.passing{display:none}}</style>'
            '<rect width="100%%" height="100%%" rx="10" fill="#10151c"/><circle cx="24" cy="22" r="6" fill="#ff5f57"/><circle cx="44" cy="22" r="6" fill="#febc2e"/><circle cx="64" cy="22" r="6" fill="#28c840"/>%s</svg>\n' % (WIDTH, TOP + 84, body))


if __name__ == "__main__":
    assert len(WAIT) == len(ROWS)
    (HERE / "demo.svg").write_text(moving())
