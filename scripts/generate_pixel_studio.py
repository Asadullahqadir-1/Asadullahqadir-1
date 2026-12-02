#!/usr/bin/env python3
"""Generate the "Pixel Studio" animated GitHub profile SVG (and refresh README sections).

Pure Python 3 standard library. Uses only real data:
  * GitHub public API  -> display name, repos, languages, recent commits
  * Open-Meteo API     -> live Karachi weather (no API key)
  * zoneinfo           -> current Asia/Karachi time

Usage:
  python3 scripts/generate_pixel_studio.py
  python3 scripts/generate_pixel_studio.py --now 14:30 --weather 0 --day 1 --out /tmp/day.svg --no-readme
Env:
  GH_USER       GitHub login (default: Asadullahqadir-1)
  GITHUB_TOKEN  optional, raises the API rate limit (set automatically in Actions)
"""
import argparse, datetime as dt, json, math, os, re, sys, urllib.request, urllib.error
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = os.environ.get("GH_USER", "Asadullahqadir-1")
LAT, LON = 24.8607, 67.0011  # Karachi
W, H = 840, 480

LANG_COLORS = {
    "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "CSS": "#663399", "HTML": "#e34c26",
    "Python": "#3572A5", "Jupyter Notebook": "#DA5B0B", "Go": "#00ADD8", "C++": "#f34b7d",
    "C": "#555555", "Java": "#b07219", "Shell": "#89e051", "PHP": "#4F5D95", "Rust": "#dea584",
    "Dart": "#00B4AB", "Kotlin": "#A97BFF", "Swift": "#F05138", "SCSS": "#c6538c", "Ruby": "#701516",
    "C#": "#178600", "Vue": "#41b883", "Dockerfile": "#384d54", "Lua": "#000080", "R": "#198CE7",
}

# ---------------------------------------------------------------- HTTP helpers
def http_json(url, timeout=20):
    headers = {"User-Agent": "pixel-studio-readme", "Accept": "application/vnd.github+json"}
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and "api.github.com" in url:
        headers["Authorization"] = "Bearer " + tok
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def gh(path):
    return http_json("https://api.github.com/" + path)

# ---------------------------------------------------------------- data
def load_github():
    prof = gh(f"users/{USER}")
    repos = gh(f"users/{USER}/repos?per_page=100&sort=pushed")
    own = [r for r in repos if not r["fork"] and r["name"].lower() != USER.lower()]
    # languages: bytes per repo (falls back to primary-language repo counts if rate limited)
    bytes_by_lang, mode = {}, "bytes"
    try:
        for r in own:
            if r.get("size", 0) == 0 or not r.get("language"):
                continue
            for k, v in gh(f"repos/{USER}/{r['name']}/languages").items():
                bytes_by_lang[k] = bytes_by_lang.get(k, 0) + v
    except Exception as e:  # rate limit etc.
        print("language bytes unavailable, using repo counts:", e, file=sys.stderr)
        bytes_by_lang, mode = {}, "repos"
        for r in own:
            if r.get("language"):
                bytes_by_lang[r["language"]] = bytes_by_lang.get(r["language"], 0) + 1
    total = sum(bytes_by_lang.values()) or 1
    langs = sorted(((k, v, 100.0 * v / total) for k, v in bytes_by_lang.items()), key=lambda t: -t[1])
    # recent commits authored by the user, across the most recently pushed repos
    commits = []
    for r in own[:5]:
        try:
            for c in gh(f"repos/{USER}/{r['name']}/commits?per_page=10"):
                au = (c.get("author") or {}).get("login", "")
                if au.lower() != USER.lower():
                    continue
                commits.append({
                    "sha": c["sha"], "repo": r["name"],
                    "msg": c["commit"]["message"].split("\n")[0].strip(),
                    "date": c["commit"]["author"]["date"],
                })
        except Exception as e:
            print("commits unavailable for", r["name"], e, file=sys.stderr)
    commits.sort(key=lambda c: c["date"], reverse=True)
    stars = sum(r["stargazers_count"] for r in own)
    return dict(profile=prof, repos=own, langs=langs, lang_mode=mode, commits=commits[:8], stars=stars)

WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
       51: "Drizzle", 53: "Drizzle", 55: "Drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
       61: "Rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
       71: "Snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Showers", 81: "Showers",
       82: "Heavy showers", 85: "Snow showers", 86: "Snow showers", 95: "Thunderstorm",
       96: "Thunderstorm", 99: "Thunderstorm"}

def load_weather():
    try:
        d = http_json(f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
                      "&current=temperature_2m,weather_code,is_day&timezone=Asia%2FKarachi")
        c = d["current"]
        return dict(code=int(c["weather_code"]), temp=float(c["temperature_2m"]), day=bool(c["is_day"]), ok=True)
    except Exception as e:
        print("weather unavailable:", e, file=sys.stderr)
        return dict(code=0, temp=None, day=None, ok=False)

def karachi_now():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("Asia/Karachi"))
    except Exception:
        return dt.datetime.now(dt.timezone(dt.timedelta(hours=5)))

# ---------------------------------------------------------------- svg helpers
def R(x, y, w, h, fill, extra=""):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" {extra}/>'

def bitmap(rows, cell, x0, y0, colors):
    """rows: list of strings; chars map to colors (None/'.' = empty). Horizontal runs merged."""
    out = []
    for j, row in enumerate(rows):
        i = 0
        while i < len(row):
            ch = row[i]
            if ch in colors and colors[ch]:
                k = i
                while k + 1 < len(row) and row[k + 1] == ch:
                    k += 1
                out.append(R(x0 + i * cell, y0 + j * cell, (k - i + 1) * cell, cell, colors[ch]))
                i = k + 1
            else:
                i += 1
    return "".join(out)

FONT = {
 "A":"01110 10001 10001 11111 10001 10001 10001","B":"11110 10001 10001 11110 10001 10001 11110",
 "C":"01110 10001 10000 10000 10000 10001 01110","D":"11110 10001 10001 10001 10001 10001 11110",
 "E":"11111 10000 10000 11110 10000 10000 11111","F":"11111 10000 10000 11110 10000 10000 10000",
 "G":"01110 10001 10000 10111 10001 10001 01110","H":"10001 10001 10001 11111 10001 10001 10001",
 "I":"01110 00100 00100 00100 00100 00100 01110","J":"00111 00010 00010 00010 00010 10010 01100",
 "K":"10001 10010 10100 11000 10100 10010 10001","L":"10000 10000 10000 10000 10000 10000 11111",
 "M":"10001 11011 10101 10101 10001 10001 10001","N":"10001 11001 10101 10011 10001 10001 10001",
 "O":"01110 10001 10001 10001 10001 10001 01110","P":"11110 10001 10001 11110 10000 10000 10000",
 "Q":"01110 10001 10001 10001 10101 10010 01101","R":"11110 10001 10001 11110 10100 10010 10001",
 "S":"01111 10000 10000 01110 00001 00001 11110","T":"11111 00100 00100 00100 00100 00100 00100",
 "U":"10001 10001 10001 10001 10001 10001 01110","V":"10001 10001 10001 10001 10001 01010 00100",
 "W":"10001 10001 10001 10101 10101 11011 10001","X":"10001 10001 01010 00100 01010 10001 10001",
 "Y":"10001 10001 01010 00100 00100 00100 00100","Z":"11111 00001 00010 00100 01000 10000 11111",
 "0":"01110 10011 10101 10101 11001 10001 01110","1":"00100 01100 00100 00100 00100 00100 01110",
 "2":"01110 10001 00001 00110 01000 10000 11111","3":"11110 00001 00001 01110 00001 00001 11110",
 "4":"00010 00110 01010 10010 11111 00010 00010","5":"11111 10000 11110 00001 00001 10001 01110",
 "6":"00110 01000 10000 11110 10001 10001 01110","7":"11111 00001 00010 00100 01000 01000 01000",
 "8":"01110 10001 10001 01110 10001 10001 01110","9":"01110 10001 10001 01111 00001 00010 01100",
 "-":"00000 00000 00000 11111 00000 00000 00000",".":"00000 00000 00000 00000 00000 01100 01100",
 " ":"00000 00000 00000 00000 00000 00000 00000",
}

def pixel_text(text, cx, y, px, fill, shadow=None):
    text = "".join(ch for ch in text.upper() if ch in FONT)
    adv = 6 * px
    width = len(text) * adv - px
    x0 = int(cx - width / 2)
    out = []
    for layer, dx, dy, col in ([(0, px // 2 or 1, px // 2 or 1, shadow)] if shadow else []) + [(1, 0, 0, fill)]:
        for n, ch in enumerate(text):
            rows = FONT[ch].split()
            for j, row in enumerate(rows):
                i = 0
                while i < 5:
                    if row[i] == "1":
                        k = i
                        while k + 1 < 5 and row[k + 1] == "1":
                            k += 1
                        out.append(R(x0 + n * adv + i * px + dx, y + j * px + dy, (k - i + 1) * px, px, col))
                        i = k + 1
                    else:
                        i += 1
    return "".join(out), width

# ---------------------------------------------------------------- scene pieces
def cloud(x, y, color, shade):
    u = 4
    rows = ["...XXXX.....", ".XXXXXXXXX..", "XXXXXXXXXXXX", "SSSSSSSSSSSS"]
    return bitmap(rows, u, x, y, {"X": color, "S": shade})

def window(weather, day, hour):
    code = weather["code"]
    clear = code in (0, 1)
    partly = code == 2
    overcast = code == 3
    fog = code in (45, 48)
    snow = code in (71, 73, 75, 77, 85, 86)
    rain = code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82)
    storm = code in (95, 96, 99)
    wet = rain or storm
    if day:
        sky = "#6eb5ff" if (clear or partly) else ("#8a9bb0" if (overcast or fog or snow) else "#5d6b82")
    else:
        sky = "#0a1030" if (clear or partly) else ("#151c33" if not wet else "#10172b")
    cloud_c, cloud_s = ("#f4f7fb", "#cfd8e6") if day else ("#3a4466", "#2a3350")
    if day and (overcast or wet or fog or snow):
        cloud_c, cloud_s = "#c9d2de", "#a6b2c4"
    s = [f'<clipPath id="win"><rect x="48" y="48" width="154" height="154"/></clipPath>',
         R(48, 48, 154, 154, sky), '<g clip-path="url(#win)">']
    # sky gradient bands (pixel style)
    band = "#8cc6ff" if day else "#0e1640"
    if clear or partly:
        s.append(R(48, 150, 154, 52, band, 'opacity="0.55"'))
    if day and (clear or partly):
        rays = "#f5d033"
        s.append(f'<g><rect x="159" y="62" width="6" height="8" fill="{rays}"/><rect x="159" y="98" width="6" height="8" fill="{rays}"/>'
                 f'<rect x="143" y="78" width="8" height="6" fill="{rays}"/><rect x="179" y="78" width="8" height="6" fill="{rays}"/>'
                 f'<rect x="147" y="66" width="6" height="6" fill="{rays}"/><rect x="177" y="66" width="6" height="6" fill="{rays}"/>'
                 f'<rect x="147" y="96" width="6" height="6" fill="{rays}"/><rect x="177" y="96" width="6" height="6" fill="{rays}"/>'
                 '<animate attributeName="opacity" values="1;0.55;1" dur="3s" repeatCount="indefinite"/></g>')
        s.append(R(153, 72, 24, 24, "#f5d033"))
        s.append(R(157, 76, 8, 6, "#fff2a0"))
    if (not day) and (clear or partly or overcast):
        stars = [(60, 62, 0), (96, 100, 1), (112, 58, 2), (74, 132, 3), (104, 170, 1), (138, 138, 2),
                 (186, 140, 0), (170, 180, 3), (190, 112, 1), (66, 186, 2), (124, 118, 0), (150, 150, 3)]
        for (sx, sy, d) in stars:
            if overcast and (sx + sy) % 2:
                continue
            s.append(f'<rect x="{sx}" y="{sy}" width="3" height="3" fill="#f4ead5"><animate attributeName="opacity" values="0.2;1;0.2" dur="{2 + d * 0.7:.1f}s" begin="-{d * 0.6:.1f}s" repeatCount="indefinite"/></rect>')
        if clear or partly:
            moon = ["..####.", ".###...", "###....", "###....", "###....", ".###...", "..####."]
            s.append(bitmap(moon, 4, 152, 70, {"#": "#f4ead5"}))
    # clouds
    drift = lambda dur, dx: f'<animateTransform attributeName="transform" type="translate" values="0 0;{dx} 0;0 0" dur="{dur}s" repeatCount="indefinite"/>'
    if partly:
        s.append(f'<g>{cloud(60, 100, cloud_c, cloud_s)}{drift(16, 22)}</g>')
        s.append(f'<g>{cloud(140, 150, cloud_c, cloud_s)}{drift(22, -26)}</g>')
    if overcast or wet or fog or snow:
        for (cx, cy, dur, dx) in [(52, 56, 18, 20), (118, 62, 24, -22), (70, 108, 20, 18), (140, 100, 26, -20)]:
            s.append(f'<g>{cloud(cx, cy, cloud_c, cloud_s)}{drift(dur, dx)}</g>')
    if fog:
        for y in (130, 150, 170, 188):
            s.append(R(48, y, 154, 6, "#d5dbe6", 'opacity="0.35"'))
    if rain or storm:
        for n in range(12):
            x = 54 + n * 13
            d = 0.7 + (n % 4) * 0.12
            s.append(f'<rect x="{x}" y="40" width="2" height="8" fill="#9ec9ff"><animate attributeName="y" values="60;210" dur="{d:.2f}s" begin="-{(n % 5) * 0.17:.2f}s" repeatCount="indefinite"/></rect>')
    if storm:
        s.append('<polygon points="118,104 106,128 116,128 110,152 130,120 120,120 126,104" fill="#f5d033"><animate attributeName="opacity" values="0;0;1;0;0;1;0;0" dur="4s" repeatCount="indefinite"/></polygon>')
    if snow:
        for n in range(12):
            x = 56 + n * 12
            s.append(f'<rect x="{x}" y="40" width="3" height="3" fill="#ffffff"><animate attributeName="y" values="52;205" dur="{3 + (n % 4) * 0.6:.1f}s" begin="-{n * 0.4:.1f}s" repeatCount="indefinite"/></rect>')
    s.append("</g>")
    # frame, crossbars, sill
    s.append(R(40, 40, 170, 8, "#0e1320") + R(40, 202, 170, 8, "#0e1320") + R(40, 40, 8, 170, "#0e1320") + R(202, 40, 8, 170, "#0e1320"))
    s.append(R(121, 48, 8, 154, "#0e1320") + R(48, 121, 154, 8, "#0e1320"))
    s.append(R(30, 210, 190, 12, "#6b4423") + R(30, 210, 190, 3, "#8a5a2e") + R(30, 222, 190, 3, "#523218"))
    return "".join(s)

def plant():
    pot = R(66, 336, 48, 8, "#b45a38") + R(70, 344, 40, 32, "#9c4a2d") + R(70, 344, 40, 4, "#7d3a22") + R(70, 372, 40, 4, "#7d3a22")
    stem = R(88, 286, 4, 50, "#2ea043")
    leaves = ""
    cols = ["#2ea043", "#3fb950"]
    for n, y in enumerate((296, 308, 320, 330)):
        if n % 2 == 0:
            leaves += R(74, y, 14, 6, cols[n % 2]) + R(68, y - 4, 8, 6, cols[(n + 1) % 2])
        else:
            leaves += R(92, y, 14, 6, cols[n % 2]) + R(104, y - 4, 8, 6, cols[(n + 1) % 2])
    leaves += R(84, 278, 12, 10, "#3fb950") + R(88, 272, 4, 8, "#3fb950")
    sway = '<animateTransform attributeName="transform" type="rotate" values="-1.2 90 336;1.2 90 336;-1.2 90 336" dur="6s" repeatCount="indefinite"/>'
    return pot + f"<g>{stem}{leaves}{sway}</g>"

def clock(now):
    cx, cy, r = 742, 70, 32
    h = (now.hour % 12) + now.minute / 60.0
    m = now.minute + now.second / 60.0
    ha, ma = math.radians(h * 30), math.radians(m * 6)
    hx, hy = cx + 15 * math.sin(ha), cy - 15 * math.cos(ha)
    mx, my = cx + 23 * math.sin(ma), cy - 23 * math.cos(ma)
    s = [f'<circle cx="{cx}" cy="{cy}" r="{r + 4}" fill="#0d1117"/>', f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#f4ead5"/>']
    for (tx, ty) in ((cx - 2, cy - r + 3), (cx - 2, cy + r - 9), (cx - r + 3, cy - 2), (cx + r - 9, cy - 2)):
        w, hh = (4, 6) if ty != cy - 2 else (6, 4)
        s.append(R(tx, ty, w, hh, "#1b1f23"))
    s.append(f'<line x1="{cx}" y1="{cy}" x2="{hx:.1f}" y2="{hy:.1f}" stroke="#1b1f23" stroke-width="4"/>')
    s.append(f'<line x1="{cx}" y1="{cy}" x2="{mx:.1f}" y2="{my:.1f}" stroke="#1b1f23" stroke-width="3"/>')
    s.append(R(cx - 3, cy - 3, 6, 6, "#c0392b"))
    return "".join(s)

def shelves(langs, stars):
    x0, x1 = 636, 812
    s = []
    # top shelf (books)
    top_y = 196
    s.append(R(x0, top_y, x1 - x0, 8, "#6b4423") + R(x0, top_y, x1 - x0, 2, "#8a5a2e") + R(x0 + 6, top_y + 8, 6, 8, "#523218") + R(x1 - 12, top_y + 8, 6, 8, "#523218"))
    books = langs[:8]
    if books:
        mx = max(b[1] for b in books)
        n = len(books)
        gap = 3
        bw = min(20, int((x1 - x0 - 16 - gap * (n - 1)) / n))
        bx = x0 + 8
        for i, (name, val, pct) in enumerate(books):
            col = LANG_COLORS.get(name) or "#%06x" % (abs(hash(name)) % 0xFFFFFF)
            hgt = int(40 + 32 * (val / mx) ** 0.5)
            hgt -= hgt % 2
            w = bw - (3 if i % 3 == 1 else 0)
            y = top_y - hgt
            s.append(f"<g><title>{escape(name)} {pct:.1f}%</title>" + R(bx, y, w, hgt, col) + R(bx, y, 3, hgt, "#ffffff", 'opacity="0.18"') +
                     R(bx + w - 3, y, 3, hgt, "#000000", 'opacity="0.22"') + R(bx, y + 6, w, 3, "#ffffff", 'opacity="0.35"') +
                     R(bx, y + hgt - 9, w, 3, "#ffffff", 'opacity="0.35"') + "</g>")
            bx += w + gap
    # bottom shelf (trophies)
    by = 292
    s.append(R(x0, by, x1 - x0, 8, "#6b4423") + R(x0, by, x1 - x0, 2, "#8a5a2e") + R(x0 + 6, by + 8, 6, 8, "#523218") + R(x1 - 12, by + 8, 6, 8, "#523218"))
    gold, goldd = "#d4a72c", "#a9821a"
    trophy = ["XXXXXXX", "XXXXXXX", ".XXXXX.", "..XXX..", "...X...", "...X...", "..XXX.."]
    x = x0 + 10
    count = max(1, min(stars, 4))
    for i in range(count):
        s.append(bitmap(trophy, 4, x, by - 28, {"X": gold}) + R(x + 8, by - 28, 4, 4, "#f2d46a") + R(x - 4, by - 24, 4, 8, goldd) + R(x + 28, by - 24, 4, 8, goldd))
        x += 38
    # collectibles: gold cube + coin stack, only if they stay inside the shelf
    inset_r = x1 - 8
    cube_x = x + 2
    coin_x = cube_x + 20
    if coin_x + 18 <= inset_r:
        s.append(R(cube_x, by - 16, 16, 16, gold) + R(cube_x, by - 16, 16, 4, "#f2d46a") + R(cube_x + 12, by - 16, 4, 16, goldd))
        s.append(R(coin_x, by - 6, 18, 6, gold) + R(coin_x, by - 12, 18, 6, "#f2d46a") + R(coin_x, by - 4, 18, 2, goldd))
    elif cube_x + 16 <= inset_r:
        s.append(R(cube_x, by - 16, 16, 16, gold) + R(cube_x, by - 16, 16, 4, "#f2d46a") + R(cube_x + 12, by - 16, 4, 16, goldd))
    return "".join(s)

def desk_and_monitor(commits):
    s = []
    # desk legs, chair, top, apron
    s.append(R(188, 374, 14, 96, "#3b2512") + R(668, 374, 14, 96, "#3b2512"))
    # lamp light cone (behind monitor)
    s.append('<polygon points="214,260 252,260 276,336 170,336" fill="#fff0b4" fill-opacity="0.12"/>')
    # monitor
    s.append(R(400, 304, 40, 26, "#3a4056") + R(380, 326, 80, 8, "#4a5168"))
    s.append(R(266, 106, 308, 202, "#4a5168") + R(266, 106, 308, 4, "#5f6785") + R(266, 304, 308, 4, "#383e52"))
    s.append(R(276, 116, 288, 170, "#101828"))
    s.append(R(276, 116, 288, 170, "none", 'stroke="#05080f" stroke-width="2"'))
    s.append(R(412, 292, 16, 4, "#6a728f"))  # power led strip
    s.append(R(418, 294, 4, 2, "#4ade80"))
    # terminal
    lines = [("$ git log --oneline", "#56d364")]
    for c in commits[:7]:
        msg = c["msg"]
        maxm = 44 - 8
        if len(msg) > maxm:
            msg = msg[:maxm - 1].rstrip() + "…"
        lines.append((f'{c["sha"][:7]} {msg}', "#4ade80"))
    lines = lines[:8]
    ty = 134
    t = ['<g font-family="DejaVu Sans Mono, Menlo, Consolas, Courier New, monospace" font-size="10" xml:space="preserve">']
    for i, (txt, col) in enumerate(lines):
        if i == 0:
            t.append(f'<text x="288" y="{ty}" fill="{col}" font-weight="bold">{escape(txt)}</text>')
        else:
            sha, rest = txt[:7], txt[8:]
            t.append(f'<text x="288" y="{ty + i * 18}" fill="#f2cc60">{sha}</text><text x="{288 + 8 * 6.02:.1f}" y="{ty + i * 18}" fill="{col}">{escape(rest)}</text>')
    cy = ty + len(lines) * 18
    t.append(f'<text x="288" y="{cy}" fill="#56d364" font-weight="bold">$</text>')
    t.append(f'<rect x="300" y="{cy - 9}" width="6" height="11" fill="#4ade80"><animate attributeName="opacity" values="1;1;0;0" keyTimes="0;0.5;0.5;1" dur="1.1s" repeatCount="indefinite"/></rect>')
    t.append("</g>")
    s.append("".join(t))
    s.append(R(276, 116, 288, 170, "#ffffff", 'opacity="0.03"'))
    s.append(R(276, 200, 288, 2, "#000000", 'opacity="0.12"'))
    # desk top / apron
    s.append(R(150, 334, 560, 10, "#6b4423") + R(150, 334, 560, 3, "#8a5a2e") + R(160, 344, 540, 32, "#523218") + R(160, 344, 540, 3, "#3b2512"))
    s.append(R(170, 356, 120, 3, "#3b2512", 'opacity="0.5"') + R(560, 356, 120, 3, "#3b2512", 'opacity="0.5"'))
    # chair in front
    s.append(R(388, 346, 64, 70, "#2d3345") + R(384, 350, 4, 60, "#2d3345") + R(452, 350, 4, 60, "#2d3345") + R(392, 340, 56, 6, "#2d3345"))
    s.append(R(392, 354, 56, 4, "#3a4160") + R(417, 416, 6, 34, "#2d3345") + R(390, 450, 60, 6, "#2d3345") + R(384, 456, 8, 6, "#2d3345") + R(448, 456, 8, 6, "#2d3345"))
    # lamp
    s.append(R(214, 326, 36, 8, "#1b1f23") + R(230, 262, 4, 66, "#1b1f23") + R(224, 244, 24, 4, "#1b1f23"))
    s.append(R(210, 240, 44, 20, "#e5c158") + R(210, 240, 44, 4, "#f2d986") + R(210, 256, 44, 4, "#b8993f"))
    s.append(R(214, 260, 36, 3, "#fff0b4", 'opacity="0.7"'))
    # mug
    s.append(R(598, 308, 30, 26, "#d8d2c5") + R(598, 308, 30, 4, "#ece7da") + R(598, 330, 30, 4, "#b9b3a5") + R(602, 312, 22, 4, "#4a2c17"))
    s.append(R(628, 314, 8, 4, "#d8d2c5") + R(634, 314, 4, 14, "#d8d2c5") + R(628, 326, 8, 4, "#d8d2c5"))
    for i, (sx, d) in enumerate(((604, 2.4), (612, 3.0), (620, 2.7))):
        s.append(f'<rect x="{sx}" y="300" width="3" height="8" fill="#ffffff" opacity="0"><animate attributeName="y" values="304;284" dur="{d}s" begin="-{i * 0.8:.1f}s" repeatCount="indefinite"/><animate attributeName="opacity" values="0;0.5;0" dur="{d}s" begin="-{i * 0.8:.1f}s" repeatCount="indefinite"/></rect>')
    return "".join(s)

def cat():
    rows = [
        "O..........O....",
        "OO........OO....",
        "OPOOOOOOOOPOO...",
        "OOOOOOOOOOOOO...",
        "OOEEOOOOEEOOO...",
        "OOEEOOOOEEOOO...",
        "OOOOOONOOOOOO...",
        ".OOOOOOOOOOO....",
        ".OOODOOOODOOO.OO",
        "OOOODOOOODOOOOOO",
        "OOOOOOOOOOOOOOO.",
        "OOLOOOOOOOLOOO..",
    ]
    cell = 4
    x0, y0 = 726, 432
    cols = {"O": "#d9822b", "P": "#f2a6a0", "E": "#1b1f23", "N": "#f2a6a0", "D": "#b36a1f", "L": "#f4ead5"}
    body = bitmap(rows, cell, x0, y0, cols)
    # eye blink overlay (closed eyes)
    blink = f'<rect x="{x0 + 8}" y="{y0 + 16}" width="8" height="8" fill="#d9822b" opacity="0"><animate attributeName="opacity" values="0;0;1;0" keyTimes="0;0.92;0.95;1" dur="5s" repeatCount="indefinite"/></rect>' \
            f'<rect x="{x0 + 32}" y="{y0 + 16}" width="8" height="8" fill="#d9822b" opacity="0"><animate attributeName="opacity" values="0;0;1;0" keyTimes="0;0.92;0.95;1" dur="5s" repeatCount="indefinite"/></rect>' \
            f'<rect x="{x0 + 8}" y="{y0 + 20}" width="8" height="2" fill="#1b1f23" opacity="0"><animate attributeName="opacity" values="0;0;1;0" keyTimes="0;0.92;0.95;1" dur="5s" repeatCount="indefinite"/></rect>' \
            f'<rect x="{x0 + 32}" y="{y0 + 20}" width="8" height="2" fill="#1b1f23" opacity="0"><animate attributeName="opacity" values="0;0;1;0" keyTimes="0;0.92;0.95;1" dur="5s" repeatCount="indefinite"/></rect>'
    tail = f'<g>{R(x0 + 56, y0 + 20, 8, 4, "#d9822b")}<animateTransform attributeName="transform" type="rotate" values="0 {x0 + 56} {y0 + 32};-8 {x0 + 56} {y0 + 32};0 {x0 + 56} {y0 + 32}" dur="2.4s" repeatCount="indefinite"/></g>'
    return body + blink + tail

def build_svg(data, weather, now):
    prof = data["profile"]
    name = (prof.get("name") or USER).upper()
    day = weather["day"] if weather["day"] is not None else (6 <= now.hour < 18)
    # wall
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" shape-rendering="crispEdges" role="img" aria-label="Pixel Studio — {escape(name)}\'s pixel developer room">',
             f'<title>Pixel Studio — {escape(name)}</title>',
             f'<clipPath id="card"><rect x="0" y="0" width="{W}" height="{H}" rx="18"/></clipPath><g clip-path="url(#card)">',
             R(0, 0, W, H, "#161c30")]
    for x in range(0, W, 28):
        parts.append(R(x, 0, 14, 376, "#1c233a"))
    # floor & baseboard
    parts.append(R(0, 376, W, H - 376, "#10152a") + R(0, 376, W, 8, "#0e1320") + R(0, 384, W, 2, "#2a3150"))
    for x in range(0, W, 60):
        parts.append(R(x, 386, 2, H - 386, "#171d36"))
    parts.append(R(0, 420, W, 2, "#171d36") + R(0, 456, W, 2, "#171d36"))
    parts.append(window(weather, day, now.hour))
    # weather caption
    if weather["ok"]:
        cap = f"Karachi · {weather['temp']:.0f}°C · {WMO.get(weather['code'], 'Clear')}"
    else:
        cap = "Karachi · weather offline"
    parts.append(f'<text x="125" y="242" font-family="DejaVu Sans Mono, Menlo, Consolas, monospace" font-size="9" fill="#8a93ad" text-anchor="middle">{escape(cap)}</text>')
    parts.append(f'<text x="125" y="254" font-family="DejaVu Sans Mono, Menlo, Consolas, monospace" font-size="9" fill="#5d6685" text-anchor="middle">{now.strftime("%H:%M")} PKT</text>')
    parts.append(plant())
    # plaque
    for px in (3, 2):
        txt, tw = pixel_text(name, 420, 0, px, "#1b1f23")
        if tw <= 276:
            break
    ph = 7 * px + 24
    pw = max(tw + 36, 200)
    pxl = int(420 - pw / 2)
    py = 22
    plaque = R(pxl - 3, py - 3, pw + 6, ph + 6, "#0d1117") + R(pxl, py, pw, ph, "#f4ead5") + R(pxl + 4, py + 4, pw - 8, ph - 8, "none", 'stroke="#d9cdb0" stroke-width="2"')
    plaque += R(pxl + 8, py + ph + 3, 4, 8, "#0d1117") + R(pxl + pw - 12, py + ph + 3, 4, 8, "#0d1117")
    txt, tw = pixel_text(name, 420, py + 12, px, "#1b1f23", shadow="#c9bd9f")
    parts.append(plaque + txt)
    parts.append(clock(now))
    parts.append(shelves(data["langs"], data["stars"]))
    parts.append(desk_and_monitor(data["commits"]))
    parts.append(cat())
    parts.append("</g>")
    parts.append(f'<rect x="1.5" y="1.5" width="{W - 3}" height="{H - 3}" rx="17" fill="none" stroke="#0d1117" stroke-width="3"/>'
                 f'<rect x="4" y="4" width="{W - 8}" height="{H - 8}" rx="15" fill="none" stroke="#2d3345" stroke-width="1"/>')
    parts.append("</svg>")
    return "\n".join(parts)

# ---------------------------------------------------------------- README sections
def fmt_date(iso):
    return iso[:10]

def update_readme(data, now, weather):
    path = os.path.join(ROOT, "README.md")
    if not os.path.exists(path):
        return
    txt = open(path, encoding="utf-8").read()
    prof = data["profile"]
    # language legend
    legend = ["| Book | Language | Share |", "| :-: | :-- | --: |"]
    for name, val, pct in data["langs"][:8]:
        col = LANG_COLORS.get(name, "#8b949e")
        legend.append(f"| <img src=\"https://img.shields.io/badge/-%20-{col[1:]}?style=flat-square\" height=\"14\" alt=\"{name}\"/> | {name} | {pct:.1f}% |")
    unit = "of public code (bytes)" if data["lang_mode"] == "bytes" else "of public repos (primary language)"
    legend.append(f"\n<sub>Shelf = share {unit} across my public, non-fork repositories.</sub>")
    # commits
    cl = []
    for c in data["commits"][:5]:
        m = c["msg"].replace("|", "\\|")
        if len(m) > 110:
            m = m[:109].rstrip() + "…"
        cl.append(f"- [`{c['sha'][:7]}`](https://github.com/{USER}/{c['repo']}/commit/{c['sha']}) **{c['repo']}** — {m} <sub>({fmt_date(c['date'])})</sub>")
    # repos
    rows = ["| Repository | Language | ★ | Last push |", "| :-- | :-- | --: | :-- |"]
    for r in data["repos"][:6]:
        desc = f"<br/><sub>{escape(r['description'])}</sub>" if r.get("description") else ""
        rows.append(f"| [{r['name']}]({r['html_url']}){desc} | {r.get('language') or '—'} | {r['stargazers_count']} | {fmt_date(r['pushed_at'])} |")
    stamp = f"<sub>Updated {now.strftime('%Y-%m-%d %H:%M')} PKT · {len(data['repos'])} public repositories · {data['stars']} ★</sub>"
    def sub(marker, body):
        nonlocal txt
        pat = re.compile(rf"(<!--PS:{marker}:START-->).*?(<!--PS:{marker}:END-->)", re.S)
        txt = pat.sub(lambda m: m.group(1) + "\n" + body + "\n" + m.group(2), txt)
    sub("LANGS", "\n".join(legend))
    sub("COMMITS", "\n".join(cl))
    sub("REPOS", "\n".join(rows))
    sub("STAMP", stamp)
    open(path, "w", encoding="utf-8").write(txt)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "assets", "pixel-studio.svg"))
    ap.add_argument("--now", help="override Karachi time HH:MM (preview only)")
    ap.add_argument("--weather", type=int, help="override WMO weather code (preview only)")
    ap.add_argument("--day", type=int, choices=(0, 1), help="override is_day (preview only)")
    ap.add_argument("--no-readme", action="store_true")
    a = ap.parse_args()
    data = load_github()
    weather = load_weather()
    now = karachi_now()
    if a.now:
        hh, mm = map(int, a.now.split(":"))
        now = now.replace(hour=hh, minute=mm, second=0)
    if a.weather is not None:
        weather["code"] = a.weather
    if a.day is not None:
        weather["day"] = bool(a.day)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    svg = build_svg(data, weather, now)
    open(a.out, "w", encoding="utf-8").write(svg)
    if not a.no_readme:
        update_readme(data, now, weather)
    print(f"wrote {a.out} ({len(svg)} bytes) · {now:%Y-%m-%d %H:%M} PKT · weather {weather}")
    print("langs:", [(n, round(p, 1)) for n, _, p in data["langs"][:8]])
    print("commits:", [(c["sha"][:7], c["msg"][:50]) for c in data["commits"][:5]])

if __name__ == "__main__":
    main()
