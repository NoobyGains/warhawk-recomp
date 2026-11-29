#!/usr/bin/env python3
"""Draw the README graphics (purple theme) and fill the README status blocks from status.json.

    python -B tools/readme/make_readme_art.py           writes docs/readme/*.svg and updates README.md
    python -B tools/readme/make_readme_art.py --check   prints the scores and changes nothing

Edit tools/readme/status.json, run this script, commit README.md and docs/readme/.
Standard library only, so it runs anywhere Python 3.8+ does.

The aircraft in the header is assets/nemesis-render.webp, rendered with assets/render_nemesis.py from
"Chernovan Nemesis" by Swiss_Fox (Sketchfab, CC BY-NC 4.0); see the Credits section of README.md.
"""
import base64
import json
import math
import random
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape as _escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = HERE / "status.json"
PLANE = HERE / "assets" / "nemesis-render.webp"
OUT = ROOT / "docs" / "readme"
README = ROOT / "README.md"

FONT = "Inter, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, sans-serif"
# violet -> magenta -> pink -> orange: the bar colour at the fill's tip shows how far along it is
GRAD = [(0.0, "#7c5cff"), (0.38, "#b84ee0"), (0.68, "#ff3d7f"), (1.0, "#ff8a3d")]
THEMES = {
    "light": dict(card="#ffffff", border="#e7e1f4", eyebrow="#6e6987", text="#17122b", sub="#625c7a",
                  tile="#f5f2fc", track="#ece7f7", todo="#c3bbd9", check="#ffffff"),
    "dark": dict(card="#140f24", border="#2b2244", eyebrow="#a99fca", text="#f4f0ff", sub="#b0a6d0",
                 tile="#1f1835", track="#2a2142", todo="#4d4370", check="#ffffff"),
}
# "built" = built and host-tested on the PC but never run in the game: shown, but it scores nothing until a run proves it
STATE_SCORE = {"done": 1.0, "half": 0.5, "built": 0.0, "todo": 0.0}


def esc(text):
    return _escape(str(text), {'"': "&quot;"})


# ----------------------------------------------------------------------------- scoring

def item_score(item):
    if "count" in item:
        return max(0.0, min(1.0, item["count"] / item["of"]))
    return STATE_SCORE[item["state"]]


def stage_fraction(stage):
    if "checklist" in stage:
        total = sum(i.get("weight", 1) for i in stage["checklist"])
        return sum(i.get("weight", 1) * item_score(i) for i in stage["checklist"]) / total
    return STATE_SCORE[stage["state"]]


def compute(data):
    core = [s for s in data["stages"] if not s.get("stretch")]
    weight_sum = sum(s["weight"] for s in core)
    if abs(weight_sum - 100) > 1e-9:
        raise SystemExit(f"status.json: the weights of the non-stretch stages add up to {weight_sum}, not 100")
    frac = {s["key"]: stage_fraction(s) for s in data["stages"]}
    overall = sum(s["weight"] * frac[s["key"]] for s in core)
    return frac, overall


def pct(x):
    return f"{int(math.floor(x * 100 + 0.5))}%"


def stage_detail(stage, frac):
    items = stage.get("checklist")
    if not items:
        return stage.get("note", "")
    counted = [i for i in items if "count" in i]
    if counted:
        c = counted[0]
        return f"{c['count']} of {c['of']} combinations"
    got = sum(item_score(i) for i in items)
    return f"{got:g} of {len(items)} checks"


# ----------------------------------------------------------------------------- SVG helpers

def svg(width, height, body, title, defs=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">'
            f'<title>{esc(title)}</title><defs>{defs}</defs>{body}</svg>\n')


def bar_gradient(gid, x1, x2):
    stops = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in GRAD)
    return f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x1}" y1="0" x2="{x2}" y2="0">{stops}</linearGradient>'


def text(x, y, s, size, fill, weight=400, anchor="start", spacing=0, extra=""):
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    return (f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{ls}{extra}>{esc(s)}</text>')


def shimmer(clip_id, x, y, w, h, rx):
    """A soft light band that slides along a filled bar (SMIL, works inside <img>)."""
    if w <= 0:
        return ""
    band = 140
    return (f'<clipPath id="{clip_id}"><rect x="{x}" y="{y}" width="{w:.1f}" height="{h}" rx="{rx}"/></clipPath>'
            f'<g clip-path="url(#{clip_id})"><rect x="{x - band}" y="{y}" width="{band}" height="{h}" fill="url(#{clip_id}-band)">'
            f'<animate attributeName="x" from="{x - band}" to="{x + w:.1f}" dur="3.2s" repeatCount="indefinite"/></rect></g>')


def shimmer_def(clip_id):
    return (f'<linearGradient id="{clip_id}-band" x1="0" y1="0" x2="1" y2="0">'
            '<stop offset="0" stop-color="#ffffff" stop-opacity="0"/>'
            '<stop offset="0.5" stop-color="#ffffff" stop-opacity="0.45"/>'
            '<stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient>')


def webp_size(data):
    """Width and height of a WebP file (VP8X, VP8L or VP8 chunk), without third-party libraries."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise SystemExit("assets/nemesis-render.webp is not a WebP file")
    kind = data[12:16]
    if kind == b"VP8X":
        return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
    if kind == b"VP8L":
        b = int.from_bytes(data[21:25], "little")
        return 1 + (b & 0x3FFF), 1 + ((b >> 14) & 0x3FFF)
    if kind == b"VP8 ":
        return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
    raise SystemExit(f"unknown WebP chunk {kind!r}")


# ----------------------------------------------------------------------------- hero

def trail(gid, x0, y0, dx, dy, length, w0, w1, opacity):
    """A contrail that starts thin at (x0, y0) and widens and fades along (dx, dy)."""
    nx, ny = -dy, dx
    x1, y1 = x0 + dx * length, y0 + dy * length
    pts = [(x0 + nx * w0, y0 + ny * w0), (x1 + nx * w1, y1 + ny * w1), (x1 - nx * w1, y1 - ny * w1), (x0 - nx * w0, y0 - ny * w0)]
    grad = (f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}">'
            f'<stop offset="0" stop-color="#ffe6f4" stop-opacity="{opacity}"/><stop offset="1" stop-color="#ffb3d9" stop-opacity="0"/></linearGradient>')
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    return grad, f'<polygon points="{poly}" fill="url(#{gid})"/>'


def hero(data, frac, overall):
    W, H = 1200, 480
    rnd = random.Random(1007)
    cur = data["current"]
    cur_frac = frac.get(cur.get("stage"), 0.0)
    raw = PLANE.read_bytes()
    pw, ph = webp_size(raw)
    plane_uri = "data:image/webp;base64," + base64.b64encode(raw).decode("ascii")
    # the aircraft: nose to the upper left, wing tips at (580, 90) and (210, 800), tail nozzle at (718, 572) in image pixels
    s = 412 / ph
    px, py = W - pw * s - 40, 26
    to_svg = lambda ix, iy: (px + ix * s, py + iy * s)
    fdx, fdy = 0.909, 0.417          # direction the trails stream away in (opposite the flight path)

    defs = [
        '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#0b061d"/><stop offset="0.36" stop-color="#241058"/>'
        '<stop offset="0.6" stop-color="#55278a"/><stop offset="0.8" stop-color="#b53d8c"/>'
        '<stop offset="0.93" stop-color="#ff7a5c"/><stop offset="1" stop-color="#ffb05c"/></linearGradient>',
        '<radialGradient id="halo"><stop offset="0" stop-color="#ff8fc8" stop-opacity="0.5"/>'
        '<stop offset="0.55" stop-color="#b44fe0" stop-opacity="0.18"/><stop offset="1" stop-color="#b44fe0" stop-opacity="0"/></radialGradient>',
        '<radialGradient id="burn"><stop offset="0" stop-color="#fff6d6" stop-opacity="0.95"/>'
        '<stop offset="0.35" stop-color="#ffb35c" stop-opacity="0.8"/><stop offset="1" stop-color="#ff3d7f" stop-opacity="0"/></radialGradient>',
        '<linearGradient id="answer" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#ffb35c"/><stop offset="1" stop-color="#ff4f8b"/></linearGradient>',
        '<linearGradient id="cloudlit" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#ffb0c8"/><stop offset="1" stop-color="#c2508f"/></linearGradient>',
        '<linearGradient id="cloud" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#5b2580"/><stop offset="1" stop-color="#1c0b35"/></linearGradient>',
        '<clipPath id="frame"><rect width="1200" height="480" rx="26"/></clipPath>',
        bar_gradient("cardbar", 360, 548),
    ]
    b = ['<g clip-path="url(#frame)">', f'<rect width="{W}" height="{H}" fill="url(#sky)"/>']
    for _ in range(110):
        x, y = rnd.uniform(8, W - 8), rnd.uniform(6, 260)
        r, o = rnd.uniform(0.5, 1.7), rnd.uniform(0.2, 0.9)
        b.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.2f}" fill="#ffffff" opacity="{o:.2f}"/>')
    cx, cy = to_svg(pw / 2, ph / 2)
    b.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="300" ry="250" fill="url(#halo)"/>')
    # wing-tip vortex trails, under the aircraft
    for i, (ix, iy, length) in enumerate([(580, 90, 200), (210, 800, 380)]):
        x0, y0 = to_svg(ix, iy)
        g, p = trail(f"tr{i}", x0, y0, fdx, fdy, length, 0.8, 4.5, 0.75)
        defs.append(g)
        b.append(p)
    b.append(f'<image x="{px:.1f}" y="{py:.1f}" width="{pw * s:.1f}" height="{ph * s:.1f}" href="{plane_uri}" xlink:href="{plane_uri}"/>')
    nx, ny = to_svg(718, 572)
    b.append(f'<ellipse cx="{nx + 6:.1f}" cy="{ny + 3:.1f}" rx="22" ry="13" fill="url(#burn)" transform="rotate(24 {nx + 6:.1f} {ny + 3:.1f})"/>')
    # sunlit cloud deck along the bottom
    lit, body = [], []
    x = -30.0
    while x < W + 60:
        r = rnd.uniform(34, 62)
        yc = H + 4 - rnd.uniform(0, 26)
        lit.append(f'<circle cx="{x:.1f}" cy="{yc - 5:.1f}" r="{r:.1f}"/>')
        body.append(f'<circle cx="{x + 4:.1f}" cy="{yc + 3:.1f}" r="{r:.1f}"/>')
        x += r * 1.15
    b.append(f'<g fill="url(#cloudlit)" opacity="0.55">{"".join(lit)}</g>')
    b.append(f'<g fill="url(#cloud)" opacity="0.96">{"".join(body)}</g>')

    # left: pills, question, answer, explanation, current milestone
    x = 48
    for label in ("PS3 → WINDOWS x64", "BRING YOUR OWN GAME"):
        w = int(len(label) * 9.4 + 34)
        b.append(f'<rect x="{x}" y="38" width="{w}" height="34" rx="17" fill="#0e0820" fill-opacity="0.75" stroke="#ff6fae" stroke-opacity="0.65"/>')
        b.append(text(x + w / 2, 60, label, 14, "#ffe6f2", 700, "middle", 1.4))
        x += w + 12
    b.append(text(48, 146, "Does Warhawk run", 60, "#ffffff", 800))
    b.append(text(48, 210, "natively on PC yet?", 60, "#ffffff", 800))
    b.append(text(48, 290, data.get("answer", "Getting there."), 74, "url(#answer)", 800))
    b.append(text(50, 328, "A fan port of the 2007 PS3 game by static recompilation: the game's own", 19, "#efe4ff", 500))
    b.append(text(50, 353, "code, translated to C++ and compiled. No emulator runs while you play.", 19, "#efe4ff", 500))
    b.append('<rect x="48" y="378" width="572" height="58" rx="16" fill="#120828" fill-opacity="0.62" stroke="#ffffff" stroke-opacity="0.3"/>')
    b.append('<circle cx="72" cy="401" r="6" fill="#ff9a4d" stroke="#ffd2a8" stroke-width="2"/>')
    b.append(text(86, 406, cur["eyebrow"], 13, "#ffe3f0", 700, spacing=1.8))
    b.append(text(72, 426, f'{cur["title"]} · {cur["subtitle"]}', 16, "#ffffff", 700))
    b.append('<rect x="360" y="417" width="188" height="9" rx="4.5" fill="#ffffff" fill-opacity="0.22"/>')
    b.append(f'<rect x="360" y="417" width="{188 * cur_frac:.1f}" height="9" rx="4.5" fill="url(#cardbar)"/>')
    b.append(text(600, 426, pct(cur_frac), 16, "#ffffff", 800, "end"))
    b.append('</g>')
    title = f"Does Warhawk run natively on PC yet? {data.get('answer', 'Getting there.')} Overall {pct(overall / 100)}."
    return svg(W, H, "".join(b), title, "".join(defs))


# ----------------------------------------------------------------------------- progress card

def progress_card(data, frac, overall, theme):
    t = THEMES[theme]
    W, H = 1200, 336
    X0, X1 = 40, 1160
    BW = X1 - X0
    fill_w = BW * overall / 100
    defs = [bar_gradient("pbar", X0, X1), bar_gradient("pnum", 40, 300), shimmer_def("pshim")]
    b = [f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="2"/>',
         text(40, 54, "ROAD TO A PLAYABLE GAME · EVERY MAP AND MODE", 16, t["eyebrow"], 700, spacing=2),
         text(36, 166, pct(overall / 100), 96, "url(#pnum)", 800),
         text(42, 210, f'Updated {data["updated"]}', 16, t["sub"], 500)]
    stats = data["stats"][:4]
    gap = 10
    tile_w = (1160 - 450 - gap * (len(stats) - 1)) / len(stats)
    tx = 450
    for st in stats:
        b.append(f'<rect x="{tx:.1f}" y="80" width="{tile_w:.1f}" height="104" rx="16" fill="{t["tile"]}"/>')
        b.append(text(round(tx + 18, 1), 128, st["value"], 30, t["text"], 800))
        b.append(text(round(tx + 18, 1), 162, st["label"], 16, t["sub"], 500))
        tx += tile_w + gap
    b.append(f'<rect x="{X0}" y="222" width="{BW}" height="28" rx="14" fill="{t["track"]}"/>')
    b.append(f'<rect x="{X0}" y="222" width="{fill_w:.1f}" height="28" rx="14" fill="url(#pbar)"/>')
    b.append(shimmer("pshim", X0, 222, fill_w, 28, 14))
    # milestone boundaries along the bar
    cum = 0.0
    for st in [s for s in data["stages"] if not s.get("stretch")]:
        start, cum = cum, cum + st["weight"]
        if cum < 100:
            xb = X0 + BW * cum / 100
            b.append(f'<rect x="{xb - 1.5:.1f}" y="218" width="3" height="36" rx="1.5" fill="{t["card"]}"/>')
        mid = X0 + BW * (start + st["weight"] / 2) / 100
        done = frac[st["key"]] >= 1.0
        label = ("✓ " if done else "") + st["short"]
        b.append(text(round(mid, 1), 286, label, 14, t["text"] if frac[st["key"]] > 0 else t["sub"],
                      700 if 0 < frac[st["key"]] < 1 else 500, "middle"))
        b.append(text(round(mid, 1), 308, f'{pct(frac[st["key"]])} done', 14, t["sub"], 400, "middle"))
    return svg(W, H, "".join(b), f"Overall progress {pct(overall / 100)}", "".join(defs))


# ----------------------------------------------------------------------------- milestone road

CHECK = "M-7,0.5 L-2.2,5.2 L7.5,-5"


def road(data, frac, theme):
    t = THEMES[theme]
    stages = {s["key"]: s for s in data["stages"]}
    nodes = []
    for n in data["road"]:
        st = stages.get(n.get("stage"))
        f = frac[st["key"]] if st else STATE_SCORE[n["state"]]
        stretch = bool(st and st.get("stretch"))
        nodes.append((n["name"].split("|"), f, stretch))
    W, H = 1200, 300
    x0, x1, cy, r = 92, 1108, 128, 25
    step = (x1 - x0) / (len(nodes) - 1)
    defs = [bar_gradient("road", x0, x1)]
    b = [f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="2"/>',
         text(40, 54, "MILESTONES · THE ROAD TO EVERY MAP AND MODE", 16, t["eyebrow"], 700, spacing=2)]
    # the line: coloured up to the furthest point reached
    reached = 0.0
    for i, (_, f, stretch) in enumerate(nodes):
        if stretch:
            break
        if f >= 1.0:
            reached = i
        else:
            reached = i - 1 + f if i else f
            break
    b.append(f'<rect x="{x0}" y="{cy - 3}" width="{x1 - x0}" height="6" rx="3" fill="{t["track"]}"/>')
    b.append(f'<rect x="{x0}" y="{cy - 3}" width="{max(0.0, reached) * step:.1f}" height="6" rx="3" fill="url(#road)"/>')
    for i, (lines, f, stretch) in enumerate(nodes):
        cx = x0 + i * step
        if f >= 1.0:
            b.append(f'<circle cx="{cx:.1f}" cy="{cy}" r="{r}" fill="url(#road)"/>')
            b.append(f'<path d="{CHECK}" transform="translate({cx:.1f},{cy})" fill="none" stroke="{t["check"]}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')
            status, scol = "Done", t["text"]
        elif f > 0:
            circ = 2 * math.pi * (r - 1)
            b.append(f'<circle cx="{cx:.1f}" cy="{cy}" r="{r}" fill="{t["card"]}" stroke="{t["track"]}" stroke-width="5"/>')
            b.append(f'<circle cx="{cx:.1f}" cy="{cy}" r="{r - 1}" fill="none" stroke="url(#road)" stroke-width="5" '
                     f'stroke-linecap="round" stroke-dasharray="{circ * f:.1f} {circ:.1f}" transform="rotate(-90 {cx:.1f} {cy})"/>')
            b.append(text(round(cx, 1), cy + 5, pct(f), 15, t["text"], 800, "middle"))
            status, scol = "In progress", t["text"]
        else:
            dash = ' stroke-dasharray="4 4"' if stretch else ""
            b.append(f'<circle cx="{cx:.1f}" cy="{cy}" r="{r}" fill="{t["card"]}" stroke="{t["todo"]}" stroke-width="3"{dash}/>')
            status, scol = ("Stretch goal" if stretch else "To do"), t["sub"]
        col = t["text"] if f > 0 else t["sub"]
        for j, line in enumerate(lines):
            b.append(text(round(cx, 1), 186 + j * 21, line, 16, col, 700 if 0 < f < 1 else 500, "middle"))
        b.append(text(round(cx, 1), 186 + len(lines) * 21 + 9, status, 14, scol, 600, "middle"))
    return svg(W, H, "".join(b), "Project milestones", "".join(defs))


# ----------------------------------------------------------------------------- per-stage bars

def rungs(data, frac, theme):
    t = THEMES[theme]
    rows = data["stages"]
    W, H = 1200, 84 + len(rows) * 58
    bx0, bx1 = 560, 1060
    defs = [bar_gradient("rbar", bx0, bx1)]
    b = [f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="2"/>',
         text(40, 54, "PROGRESS BY STAGE", 16, t["eyebrow"], 700, spacing=2)]
    y = 100
    for st in rows:
        f = frac[st["key"]]
        stretch = st.get("stretch")
        b.append(text(40, y, st["name"], 19, t["sub"] if stretch else t["text"], 700))
        detail = ("stretch goal · outside the 100%" if stretch else
                  f'{st["weight"]}% of the bar · {stage_detail(st, frac)}')
        if len(detail) > 58:
            print(f"  warning: stage note too long for the panel ({len(detail)} > 58 chars): {detail}")
        b.append(text(40, y + 23, detail, 15, t["sub"], 400))
        stroke = f' stroke="{t["todo"]}" stroke-dasharray="5 5"' if stretch else ""
        b.append(f'<rect x="{bx0}" y="{y - 9}" width="{bx1 - bx0}" height="16" rx="8" fill="{t["track"]}"{stroke}/>')
        if f > 0:
            b.append(f'<rect x="{bx0}" y="{y - 9}" width="{(bx1 - bx0) * f:.1f}" height="16" rx="8" fill="url(#rbar)"/>')
        b.append(text(1160, y + 5, "—" if stretch else pct(f), 19, t["sub"] if stretch else t["text"], 800, "end"))
        y += 58
    return svg(W, H, "".join(b), "Progress by stage", "".join(defs))


# ----------------------------------------------------------------------------- side tracks (outside the main bar)

def track_fraction(track):
    """Share shown for a side track: proven work only ("built" scores 0)."""
    if track.get("kind") == "bytes":
        return track["strict_bytes"] / track["total_bytes"]
    total = sum(i.get("weight", 1) for i in track["checklist"])
    return sum(i.get("weight", 1) * item_score(i) for i in track["checklist"]) / total


def track_detail(track):
    if track.get("kind") == "bytes":
        media = track["media_bytes"] / track["total_bytes"]
        return f'{pct(track_fraction(track))} strict, +{pct(media)} standard media · {track["extra"]}'
    items = track["checklist"]
    proven = sum(item_score(i) for i in items)
    built = sum(1 for i in items if i["state"] == "built")
    s = f"{proven:g} of {len(items)} steps proven"
    return s + (f" · {built} built, not yet run" if built else "")


def tracks_card(data, theme):
    t = THEMES[theme]
    rows = data["tracks"]
    W, H = 1200, 84 + len(rows) * 58
    bx0, bx1 = 560, 1060
    defs = [bar_gradient("tbar", bx0, bx1)]
    b = [f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="2"/>',
         text(40, 54, "SIDE TRACKS · NOT IN THE MAIN BAR", 16, t["eyebrow"], 700, spacing=2)]
    y = 100
    for tr in rows:
        f = track_fraction(tr)
        b.append(text(40, y, tr["name"], 19, t["text"], 700))
        detail = track_detail(tr)
        if len(detail) > 58:
            print(f"  warning: track note too long for the panel ({len(detail)} > 58 chars): {detail}")
        b.append(text(40, y + 23, detail, 15, t["sub"], 400))
        b.append(f'<rect x="{bx0}" y="{y - 9}" width="{bx1 - bx0}" height="16" rx="8" fill="{t["track"]}"/>')
        if tr.get("kind") == "bytes":
            sw = (bx1 - bx0) * f
            mw = (bx1 - bx0) * tr["media_bytes"] / tr["total_bytes"]
            if mw > 0:  # standard media: a lighter segment after the strict share, never merged into it
                b.append(f'<rect x="{bx0}" y="{y - 9}" width="{sw + mw:.1f}" height="16" rx="8" fill="url(#tbar)" fill-opacity="0.35"/>')
            if sw > 0:
                b.append(f'<rect x="{bx0}" y="{y - 9}" width="{sw:.1f}" height="16" rx="8" fill="url(#tbar)"/>')
        else:
            items = tr["checklist"]
            total = sum(i.get("weight", 1) for i in items)
            x = bx0
            for k, it in enumerate(items):
                w = (bx1 - bx0) * it.get("weight", 1) / total
                inner_x, inner_w = x + (2 if k else 0), w - (2 if k else 0) - (2 if k < len(items) - 1 else 0)
                if it["state"] == "done":
                    b.append(f'<rect x="{inner_x:.1f}" y="{y - 9}" width="{inner_w:.1f}" height="16" rx="8" fill="url(#tbar)"/>')
                elif it["state"] == "half":
                    b.append(f'<rect x="{inner_x:.1f}" y="{y - 9}" width="{inner_w / 2:.1f}" height="16" rx="8" fill="url(#tbar)"/>')
                elif it["state"] == "built":
                    b.append(f'<rect x="{inner_x + 1:.1f}" y="{y - 8}" width="{inner_w - 2:.1f}" height="14" rx="7" fill="none" '
                             f'stroke="url(#tbar)" stroke-width="2" stroke-dasharray="5 4"/>')
                if k < len(items) - 1:  # gap between steps
                    b.append(f'<rect x="{x + w - 2:.1f}" y="{y - 10}" width="4" height="18" fill="{t["card"]}"/>')
                x += w
        b.append(text(1160, y + 5, pct(f), 19, t["text"], 800, "end"))
        y += 58
    return svg(W, H, "".join(b), "Side tracks, scored outside the main bar", "".join(defs))


def tracks_block(data):
    out = []
    for tr in data["tracks"]:
        out.append(f"#### {tr['name']} — {pct(track_fraction(tr))}")
        out.append("")
        out.append(f"_Goal: {tr['goal']}_")
        out.append("")
        if tr.get("kind") == "bytes":
            out.append(f"- {tr['how']}")
            out.append("")
            continue
        out.append("| | Step | Evidence |")
        out.append("|:-:|---|---|")
        for it in tr["checklist"]:
            out.append(f"| {MARK[it['state']]} | {it['label']} | {it.get('evidence', '')} |")
        out.append("")
    out.append(f"{MARK['done']} proven · {MARK['half']} half · {MARK['built']} built and tested on the PC, not yet run in the game (scores 0) · {MARK['todo']} not yet")
    return "\n".join(out)


# ----------------------------------------------------------------------------- README blocks

MARK = {"done": "✅", "half": "◐", "built": "🔧", "todo": "⬜"}


def changes_block(data):
    out = [f"_Last updated {data['updated']}._", ""]
    for c in data["changes"]:
        out.append(f"- **{c['date']}** · {c['text']}")
    return "\n".join(out)


def checklists_block(data, frac):
    out = []
    for st in data["stages"]:
        if "checklist" not in st:
            continue
        out.append(f"#### {st['name']} — {pct(frac[st['key']])}")
        out.append("")
        out.append("| | Check | Evidence |")
        out.append("|:-:|---|---|")
        for it in st["checklist"]:
            mark = f"{it['count']}/{it['of']}" if "count" in it else MARK[it["state"]]
            out.append(f"| {mark} | {it['label']} | {it.get('evidence', '')} |")
        out.append("")
    out.append(f"{MARK['done']} proven · {MARK['half']} half (seen, but not yet in the full setting) · {MARK['todo']} not yet")
    return "\n".join(out)


def replace_block(readme, name, content):
    start, end = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pattern.search(readme):
        raise SystemExit(f"README.md has no {start} ... {end} block")
    return pattern.sub(lambda _m: f"{start}\n{content}\n{end}", readme)


# ----------------------------------------------------------------------------- header raster

BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]


def rasterize_hero():
    """Bake hero.svg into hero.webp at 2x with a headless Chromium browser (fonts fixed, no SVG security-policy surprises).
    Needs Edge or Chrome, plus Pillow for the WebP step; without them the old hero.webp is kept and a note is printed."""
    import shutil, subprocess, tempfile
    exe = next((b for b in BROWSERS if Path(b).exists()), None) or shutil.which("msedge") or shutil.which("chrome")
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if not exe or Image is None:
        print("  note: hero.webp NOT refreshed (needs Edge/Chrome and Pillow); the README shows the previous one")
        return
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "hero.png"
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/profile",
                        "--window-size=1200,480", "--force-device-scale-factor=2", "--default-background-color=00000000",
                        f"--screenshot={png}", (OUT / "hero.svg").resolve().as_uri()],
                       check=True, capture_output=True, timeout=120)
        im = Image.open(png).convert("RGBA")
        if im.size != (2400, 960):
            raise SystemExit(f"header raster has size {im.size}, expected (2400, 960)")
        im.save(OUT / "hero.webp", "WEBP", quality=90, method=6)
    print(f"  wrote docs/readme/hero.webp ({(OUT / 'hero.webp').stat().st_size:,} bytes, 2400x960)")


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    frac, overall = compute(data)
    for st in data["stages"]:
        tag = " (stretch)" if st.get("stretch") else f" x {st['weight']}%"
        print(f"  {st['name']:<36} {pct(frac[st['key']]):>5}{tag}")
    print(f"  overall {overall:.2f}% -> shown as {pct(overall / 100)}")
    if "--check" in sys.argv:
        return
    OUT.mkdir(parents=True, exist_ok=True)
    files = {"hero.svg": hero(data, frac, overall)}
    for theme in THEMES:
        files[f"progress-{theme}.svg"] = progress_card(data, frac, overall, theme)
        files[f"milestones-{theme}.svg"] = road(data, frac, theme)
        files[f"stages-{theme}.svg"] = rungs(data, frac, theme)
        if data.get("tracks"):
            files[f"tracks-{theme}.svg"] = tracks_card(data, theme)
    for name, content in files.items():
        (OUT / name).write_text(content, encoding="utf-8", newline="\n")
        print(f"  wrote docs/readme/{name} ({len(content):,} bytes)")
    rasterize_hero()
    readme = README.read_text(encoding="utf-8")
    readme = replace_block(readme, "CHANGES", changes_block(data))
    readme = replace_block(readme, "CHECKLISTS", checklists_block(data, frac))
    if data.get("tracks"):
        readme = replace_block(readme, "TRACKS", tracks_block(data))
    readme = re.sub(r"Overall progress: \d+%", f"Overall progress: {pct(overall / 100)}", readme)
    README.write_text(readme, encoding="utf-8", newline="\n")
    print("  updated README.md")


if __name__ == "__main__":
    main()
