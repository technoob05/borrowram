import html
import sys
from pathlib import Path

lines = [x for x in Path(sys.argv[1]).read_text().splitlines() if x.strip()]
rows, step, hold = ["$ borrowram demo", *lines], 1.1, 5
total = len(rows) * step + hold
body = []
for i, text in enumerate(rows):
    at = 100 * i * step / total
    kind = "cmd" if i == 0 else "tool" if text.startswith("borrowram:") else "out"
    body.append('<style>@keyframes k%d{0%%,%.2f%%{opacity:0}%.2f%%,100%%{opacity:1}}</style><text class="%s" x="24" y="%d" style="animation:k%d %.1fs infinite">%s</text>'
                % (i, at, at + 0.01, kind, 66 + i * 26, i, total, html.escape(text)))
width, height = 60 + max(map(len, rows)) * 8.5, 66 + len(rows) * 26
print('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="ui-monospace,Menlo,Consolas,monospace" font-size="14">'
      '<style>.cmd{fill:#fff;font-weight:700}.tool{fill:#7ee0a1}.out{fill:#c9d1d9}@media (prefers-reduced-motion:reduce){text{animation:none!important}}</style>'
      '<rect width="100%%" height="100%%" rx="10" fill="#10151c"/><circle cx="24" cy="22" r="6" fill="#ff5f57"/><circle cx="44" cy="22" r="6" fill="#febc2e"/><circle cx="64" cy="22" r="6" fill="#28c840"/>%s</svg>' % (width, height, "".join(body)))
