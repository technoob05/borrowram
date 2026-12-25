import math
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

INK, WOOL, HORN, FACE, CRATE = "#1b2430", "#fff6e6", "#d9743f", "#5a4350", "#e4472e"
SKY, HILL, FAR, STEEL, GLOW = "#ffc94a", "#2f7d5b", "#69a765", "#3b6ea8", "#7ee0a1"
HERE = Path(__file__).parent
FONTS = {w: instantiateVariableFont(TTFont(sys.argv[1]), {"wght": w}) for w in (600, 800)}


def text(x, y, size, words, fill=INK, weight=800, anchor="start"):
    font = FONTS[weight]
    glyphs, names, scale = font.getGlyphSet(), font.getBestCmap(), size / font["head"].unitsPerEm
    width = sum(glyphs[names[ord(c)]].width for c in words) * scale
    x -= {"start": 0, "middle": width / 2, "end": width}[anchor]
    pen = SVGPathPen(glyphs, ntos=lambda v: "%g" % round(v, 1))
    for c in words:
        glyph = glyphs[names[ord(c)]]
        glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, x, y)))
        x += glyph.width * scale
    return '<path fill="%s" d="%s"/>' % (fill, pen.getCommands())


def at(x, y, body, scale=1, flip=False, cls=""):
    inner = '<g class="%s">%s</g>' % (cls, body) if cls else body
    return '<g transform="translate(%g %g) scale(%g %g)">%s</g>' % (x, y, -scale if flip else scale, scale, inner)


def crate(label="8 GB", flip=False):
    word = text(0, 16, 46, label, WOOL, anchor="middle")
    return ('<g stroke="%s" stroke-width="7" stroke-linejoin="round"><rect x="-76" y="-54" width="152" height="108" rx="8" fill="%s"/>'
            '<path d="M-76 -32H76M-76 32H76" stroke-width="5"/></g><g fill="%s"><circle cx="-62" cy="-43" r="4"/><circle cx="62" cy="-43" r="4"/><circle cx="-62" cy="43" r="4"/><circle cx="62" cy="43" r="4"/></g>%s'
            % (INK, CRATE, INK, '<g transform="scale(-1 1)">%s</g>' % word if flip else word))


def ice():
    return ('<path d="M-96 -58L-84 -72H88L98 -58V62L86 72H-86L-98 60Z" fill="#8fd3ff" fill-opacity=".55" stroke="%s" stroke-width="7" stroke-linejoin="round"/>'
            '<path d="M-84 -34V-56H-58M-84 -16V-8M66 56H84V34" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>'
            '<path d="M-60 72l8 24l8 -24M-22 72l6 16l6 -16M34 72l9 28l9 -28" fill="#cfeeff" stroke="%s" stroke-width="5" stroke-linejoin="round"/>' % (INK, INK))


def horn():
    points = []
    for i in range(61):
        t = i / 60
        a, r = -2.5 + t * 2 * math.pi * 1.32, 45 * (1 - t) ** 0.85 + 7
        points.append((r * math.cos(a), r * math.sin(a)))
    d = "M" + "L".join("%.1f %.1f" % p for p in points)
    ribs = "".join('<path d="M%.1f %.1fL%.1f %.1f"/>' % (points[i][0] * 0.82, points[i][1] * 0.82, points[i][0] * 1.17, points[i][1] * 1.17) for i in range(4, 34, 5))
    return ('<g fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="%s" stroke="%s" stroke-width="31"/><path d="%s" stroke="%s" stroke-width="18"/>'
            '<g stroke="%s" stroke-width="4">%s</g></g>' % (d, INK, d, HORN, INK, ribs))


def ram(load="", mouth=""):
    legs = "".join('<g class="leg l%d"><path d="M%d -74V-10" stroke="%s" stroke-width="31" stroke-linecap="round"/><path d="M%d -74V-12" stroke="%s" stroke-width="18" stroke-linecap="round"/><path d="M%d -4H%d" stroke="%s" stroke-width="17" stroke-linecap="round"/></g>'
                   % (i % 2, x, INK, x, FACE, x - 5, x + 9, INK) for i, x in enumerate((-84, -40, 40, 84)))
    puffs = [(-88, -132, 40), (-62, -172, 38), (-16, -186, 40), (34, -182, 40), (76, -160, 40), (88, -118, 36), (50, -92, 36), (2, -84, 36), (-50, -92, 38), (0, -134, 62), (-122, -138, 17)]
    ring = "".join('<circle cx="%d" cy="%d" r="%d"/>' % p for p in puffs)
    curls = '<path d="M-70 -140q14 -20 28 0M-20 -112q14 -20 28 0M-16 -158q14 -20 28 0M28 -136q14 -20 28 0" fill="none" stroke="#e3cfae" stroke-width="7" stroke-linecap="round"/>'
    head = ('<g class="head"><path d="M108 -222C140 -238 172 -222 182 -192L202 -150C212 -124 186 -108 164 -116L122 -132C94 -150 88 -206 108 -222Z" fill="%s" stroke="%s" stroke-width="8" stroke-linejoin="round"/>'
            '<path d="M168 -128q14 8 27 -3" fill="none" stroke="%s" stroke-width="5" stroke-linecap="round"/><circle cx="190" cy="-152" r="4.5" fill="%s"/>'
            '<circle cx="161" cy="-184" r="13" fill="#fff"/><circle cx="165" cy="-183" r="6.5" fill="%s"/><path d="M149 -205l25 7" stroke="%s" stroke-width="7" stroke-linecap="round"/>'
            '<g stroke="%s" stroke-width="7">%s</g>%s<g transform="translate(94 -184) scale(.84)">%s</g></g>'
            % (FACE, INK, WOOL, INK, INK, INK, INK, "".join('<circle cx="%d" cy="%d" r="%d" fill="%s"/>' % (x, y, r, WOOL) for x, y, r in ((112, -230, 17), (138, -236, 17))), mouth, horn()))
    return ('<ellipse cx="6" cy="2" rx="142" ry="13" fill="%s" opacity=".22"/><g>%s</g><g class="bob">%s<g stroke="%s" stroke-width="16">%s</g><g fill="%s">%s</g>%s%s</g>'
            % (INK, legs, load, INK, ring, WOOL, ring, curls, head))


def laptop(mood="calm", note="3.9 GB left"):
    eyes = {"calm": '<path d="M-36 -98q10 -13 20 0M16 -98q10 -13 20 0"/>', "crushed": '<path d="M-38 -108l18 10l-18 10M38 -108l-18 10l18 10"/>'}[mood]
    smile = {"calm": '<path d="M-20 -76q20 20 40 0"/>', "crushed": '<path d="M-18 -66q18 -16 36 0"/>'}[mood]
    sweat = "" if mood == "calm" else '<g class="sweat" fill="#8fd3ff" stroke="%s" stroke-width="4"><path d="M100 -140q14 20 0 26q-14 -6 0 -26Z"/><path d="M-104 -124q14 20 0 26q-14 -6 0 -26Z"/></g>' % INK
    return ('<ellipse cx="0" cy="4" rx="122" ry="11" fill="%s" opacity=".22"/><g stroke="%s" stroke-width="8" stroke-linejoin="round"><rect x="-82" y="-142" width="164" height="118" rx="13" fill="#dfe8f2"/>'
            '<rect x="-68" y="-128" width="136" height="90" rx="5" fill="%s" stroke-width="5"/><path d="M-94 -24H94L112 0H-112Z" fill="#b9c8d8"/></g><g fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">%s%s</g>%s'
            % (INK, INK, STEEL if mood == "calm" else "#a8453f", eyes, smile, sweat))


def stable():
    racks = "".join('<g><rect x="-62" y="%d" width="124" height="30" rx="5" fill="#26364a" stroke="%s" stroke-width="5"/><circle class="led d%d" cx="-44" cy="%d" r="5.5" fill="%s"/><circle class="led d%d" cx="-26" cy="%d" r="5.5" fill="%s"/><path d="M-4 %dH46" stroke="#5b7591" stroke-width="5" stroke-linecap="round"/></g>'
                    % (y, INK, i, y + 15, GLOW, i + 1, y + 15, GLOW, y + 15) for i, y in enumerate((-142, -106, -70, -34)))
    return ('<g stroke="%s" stroke-width="8" stroke-linejoin="round"><path d="M-130 0V-176L0 -262L130 -176V0Z" fill="%s"/><path d="M-152 -166L0 -270L152 -166" fill="none" stroke-width="26" stroke-linecap="round"/><path d="M-152 -166L0 -270L152 -166" fill="none" stroke="%s" stroke-width="12" stroke-linecap="round"/>'
            '<path d="M-78 0V-156H78V0Z" fill="#101820"/></g>%s<g><rect x="-66" y="-214" width="132" height="42" rx="8" fill="%s" stroke="%s" stroke-width="6"/>%s</g>'
            % (INK, "#b8402e", WOOL, racks, WOOL, INK, text(0, -184, 24, "12 GB free", INK, anchor="middle")))


def scroll():
    return '<g transform="translate(190 -108) rotate(-8)" stroke="%s" stroke-width="6" stroke-linejoin="round"><rect x="-34" y="-17" width="68" height="34" rx="6" fill="#fff"/><path d="M-20 -4H18M-20 7H6" stroke-width="5" stroke="%s" stroke-linecap="round"/></g>' % (INK, STEEL)


def cloud(x, y, s):
    return '<g class="cloud" fill="#fff" opacity=".85"><g transform="translate(%g %g) scale(%g)"><circle cx="0" cy="0" r="26"/><circle cx="32" cy="-12" r="32"/><circle cx="68" cy="0" r="25"/><rect x="0" y="0" width="70" height="25" rx="12"/></g></g>' % (x, y, s)


def grass(points):
    return "".join('<path d="M%g %gl-7 -15M%g %gl1 -20M%g %gl9 -14" stroke="#1f5c43" stroke-width="5" stroke-linecap="round"/>' % (x, y, x, y, x, y) for x, y in points)


STYLE = """<style>
.bob{animation:bob .9s ease-in-out infinite alternate}@keyframes bob{to{transform:translateY(-5px)}}
.leg{animation:step .9s ease-in-out infinite alternate;transform-box:fill-box;transform-origin:50% 0}.l1{animation-direction:alternate-reverse}@keyframes step{from{transform:rotate(-7deg)}to{transform:rotate(7deg)}}
.led{animation:blink 1.6s steps(2,jump-none) infinite}.d1{animation-delay:-.4s}.d2{animation-delay:-.8s}.d3{animation-delay:-1.1s}.d4{animation-delay:-1.4s}@keyframes blink{from{opacity:1}to{opacity:.35}}
.sweat{animation:drip 1.2s ease-in infinite}@keyframes drip{to{transform:translateY(22px);opacity:0}}
.cloud{animation:drift 14s ease-in-out infinite alternate}@keyframes drift{to{transform:translateX(26px)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}</style>"""


def page(w, h, label, body, radius=26):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img" aria-label="%s"><title>%s</title>%s<clipPath id="c"><rect width="%d" height="%d" rx="%d"/></clipPath><g clip-path="url(#c)">%s</g></svg>\n'
            % (w, h, label, label, STYLE, w, h, radius, body))


def scene(h, big):
    g = h - 98
    sky = '<rect width="1280" height="%d" fill="%s"/><circle cx="905" cy="118" r="62" fill="#fff1bd"/>%s%s' % (h, SKY, cloud(720, 78, 0.9), cloud(1130, 92, 1.0))
    land = ('<path d="M0 %d C260 %d 420 %d 700 %d S1120 %d 1280 %d V%d H0Z" fill="%s"/>' % (g - 40, g - 110, g - 10, g - 80, g - 170, g - 130, h, FAR)
            + '<path d="M0 %d C300 %d 560 %d 800 %d S1140 %d 1280 %d V%d H0Z" fill="%s"/>' % (g + 6, g + 14, g + 24, g - 4, g - 62, g - 66, h, HILL))
    path = '<path d="M250 %d C520 %d 760 %d 1010 %d" fill="none" stroke="#f1d9a0" stroke-width="20" stroke-linecap="round" stroke-dasharray="2 38" opacity=".8"/>' % (g + 62, g + 74, g + 48, g - 14)
    cast = (at(1096, g - 44, stable(), 1.05) + at(196, g + 44, laptop("calm"), 1.0)
            + at(690, g + 42, ram(load=at(-14, -262, crate())), 1.0))
    title = text(66, 140, big, "borrowram") + text(70, 196, 38, "Your laptop is out of memory.", weight=600) + text(70, 240, 38, "Free machines are not.", weight=600)
    return sky + land + path + cast + grass([(420, g + 74), (930, g + 52), (60, g + 82), (1236, g + 20)]) + title


def steps():
    out, names = "", ("A job fills the memory", "Frozen, not killed", "Finished somewhere else")
    skies = ("#ffd9c7", "#bfe6f5", SKY)
    for i in range(3):
        x = i * 432
        body = '<rect width="416" height="330" fill="%s"/><path d="M0 238C120 218 280 252 416 226V330H0Z" fill="%s"/>' % (skies[i], HILL)
        if i == 0:
            body += at(208, 262, laptop("crushed"), 1.0) + at(208, 68, crate(), 0.92, cls="bob")
        if i == 1:
            body += at(208, 262, laptop("calm"), 1.0) + at(208, 62, crate() + ice(), 0.8)
        if i == 2:
            body += at(332, 240, stable(), 0.53) + at(122, 266, ram(load=at(-14, -262, crate())), 0.68)
        out += '<g transform="translate(%d 0)"><clipPath id="p%d"><rect width="416" height="400" rx="22"/></clipPath><g clip-path="url(#p%d)">%s<rect y="296" width="416" height="104" fill="%s"/>%s%s</g></g>' % (
            x, i, i, body, INK, text(30, 361, 42, str(i + 1), SKY), text(66, 359, 31, names[i], "#fff", 600))
    return out


(HERE / "banner.svg").write_text(page(1280, 560, "borrowram. Your laptop is out of memory. Free machines are not.", scene(560, 118)))
(HERE / "steps.svg").write_text(page(1280, 400, "A job fills the memory. It is frozen, not killed. The ram finishes it on another machine.", steps(), 0))
(HERE.parent / "launch" / "social.svg").write_text(page(1280, 640, "borrowram", scene(640, 118), 0)) if (HERE.parent / "launch").exists() else None
