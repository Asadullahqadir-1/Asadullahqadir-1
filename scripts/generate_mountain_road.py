#!/usr/bin/env python3
"""Draw "The road through my year": one mountain per week of GitHub contributions.

A jeep drives past the last 12 months. The height of each mountain is the number of
contributions in that week. The sky follows the real time and weather in Islamabad.
Python standard library only, free data only (GitHub API and Open-Meteo, no paid key).

  python3 scripts/generate_mountain_road.py
Preview without the network:
  python3 scripts/generate_mountain_road.py --weeks weeks.json --now 21:00 --weather 71 --out /tmp/road.svg
"""
import argparse, datetime as dt, hashlib, json, math, os, random, re, sys, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generate_pixel_studio import (LAT, LON, ROOT, USER, WMO, R, bitmap, cloud, http_json,
                                   karachi_now, pixel_text)

W, H = 840, 420
STEP = 60          # road length of one week
CAR_X = 300        # where the jeep stays in the picture
GROUND = 296       # foot of the mountains
SPEED = 36         # pixels per second
FONT = 'font-family="DejaVu Sans Mono, Menlo, Consolas, monospace"'

PROJECTS = [("FIND THE", "HUMAN"), ("WEB RESEARCH", "AGENT"), ("PII", "SHIELD"),
            ("AI PDF", "CHATBOT"), ("ASK YOUR", "DATABASE"), ("EVOLVING", "CODE")]

# sky bands from top to bottom, far ridge, lit rock, dark rock, snow, snow shade, grass, dark grass, road
PALETTES = {
    "day":   (["#4f9fe8", "#6bb2f2", "#8cc6f8", "#b0daf9"], "#8fb3d1", "#8a8794", "#676474", "#ffffff", "#cfdcec", "#6fa04b", "#527d38", "#4a4d57"),
    "dawn":  (["#4b4a86", "#8a5f9b", "#d9828b", "#f7b98b"], "#7d6a97", "#7d6b82", "#574c69", "#ffe9dc", "#d9b3bd", "#5f7f49", "#456238", "#41424f"),
    "dusk":  (["#2f2f66", "#6d467f", "#c9626a", "#f39a5f"], "#64527f", "#74586f", "#4d3f5b", "#ffd9c2", "#c99aa6", "#506c43", "#3a5133", "#383946"),
    "night": (["#0a1030", "#0e1640", "#15204f", "#1d2b5f"], "#1c2850", "#3d4565", "#2a304c", "#c9d4ee", "#8f9cc0", "#26412f", "#1b3024", "#262a38"),
    "grey":  (["#77879c", "#8797ab", "#9ba9ba", "#b1bcc9"], "#8d9bad", "#787a85", "#5a5c69", "#f2f5f9", "#c0cad6", "#5f7f4e", "#48633c", "#43464f"),
}


def load_weeks():
    """[[first day, contributions], ...] for the last year, and the total."""
    query = ("query($login:String!){user(login:$login){contributionsCollection{contributionCalendar{"
             "totalContributions weeks{firstDay contributionDays{contributionCount}}}}}}")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": {"login": USER}}).encode(),
        headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "User-Agent": "mountain-road"})
    with urllib.request.urlopen(req, timeout=20) as r:
        cal = json.load(r)["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    weeks = [[w["firstDay"], sum(d["contributionCount"] for d in w["contributionDays"])] for w in cal["weeks"]]
    return weeks, cal["totalContributions"]


def read_days(html):
    """{day: contributions} from the public contribution graph, which needs no token."""
    days = {}
    for tag in re.findall(r"<td[^>]*data-date=[^>]*>", html):
        days[re.search(r'\bid="([^"]+)"', tag)[1]] = re.search(r'data-date="([^"]+)"', tag)[1]
    counts = {}
    for name, text in re.findall(r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>\s*([^<]+)', html):
        number = re.match(r"([\d,]+) contribution", text)
        if name in days:
            counts[days[name]] = int(number[1].replace(",", "")) if number else 0
    if len(counts) < 300 or len(counts) != len(days):
        raise ValueError(f"only {len(counts)} of {len(days)} days could be read")
    return counts


def by_week(counts):
    weeks = []
    for day in sorted(counts):
        if not weeks or dt.date.fromisoformat(day).weekday() == 6:      # a week starts on Sunday
            weeks.append([day, 0])
        weeks[-1][1] += counts[day]
    return weeks, sum(counts.values())


def add_today(counts, year, today):
    """GitHub ends the graph at today in UTC. In Pakistan the new day starts 5 hours earlier, so take it from the year page."""
    last = max(counts)
    return {**counts, **{day: n for day, n in year.items() if last < day <= today}}


def load_page():
    def page(query=""):
        req = urllib.request.Request(f"https://github.com/users/{USER}/contributions{query}", headers={"User-Agent": "mountain-road"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return read_days(r.read().decode("utf-8"))
    counts, today = page(), karachi_now().date().isoformat()
    if today not in counts:
        try:
            counts = add_today(counts, page(f"?from={today[:4]}-01-01&to={today}"), today)
        except Exception as e:      # the rest of the year is still right
            print("today unavailable:", e, file=sys.stderr)
    return by_week(counts)


def load_sky():
    try:
        d = http_json(f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
                      "&current=temperature_2m,weather_code&daily=sunrise,sunset&forecast_days=1&timezone=Asia%2FKarachi")
        hour = lambda s: int(s[11:13]) + int(s[14:16]) / 60
        return dict(code=int(d["current"]["weather_code"]), temp=float(d["current"]["temperature_2m"]),
                    rise=hour(d["daily"]["sunrise"][0]), set=hour(d["daily"]["sunset"][0]))
    except Exception as e:
        print("weather unavailable:", e, file=sys.stderr)
        return dict(code=None, temp=None, rise=6.5, set=17.5)


def merge(svg):
    """Join plain rectangles of one colour into one path, so the picture stays light."""
    groups = {}
    for x, y, w, h, fill in re.findall(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([-\d.]+)" height="([-\d.]+)" fill="([^"]+)" />', svg):
        if float(w) > 0:
            groups.setdefault(fill, []).append(f"M{x} {y}h{w}v{h}h-{w}z")
    return "".join(f'<path fill="{f}" d="{"".join(d)}"/>' for f, d in groups.items())


def height(count, top):
    return 0 if count == 0 else int(20 + 178 * math.sqrt(count / top))


def mountain(cx, h, pal, rng):
    """One stepped pixel mountain, lit from the left, with snow on the high ones."""
    _, _, lit, dark, snow, snow2, *_ = pal
    half = 30 + h * 0.42
    left, right = [], []
    jl = jr = 0
    for y in range(0, h, 4):
        w = half * (y + 4) / h
        jl = max(-6, min(6, jl + rng.choice((-3, 0, 3))))
        jr = max(-6, min(6, jr + rng.choice((-3, 0, 3))))
        left.append(max(3, w + jl if y > 8 else w))
        right.append(max(3, w + jr if y > 8 else w))
    top = GROUND - h
    out = []
    ridge = 0
    snow_to = max(0, h - 78) * 0.55
    for i, y in enumerate(range(0, h, 4)):
        ridge = max(-8, min(12, ridge + rng.choice((-2, 0, 2))))
        ridge_i = ridge if y > 8 else 0
        xl, xm, xr = cx - left[i], cx + min(ridge_i, right[i] - 2), cx + right[i]
        s = lambda v: round(v / 2) * 2
        out.append(R(s(xl), top + y, s(xm) - s(xl), 4, lit) + R(s(xm), top + y, s(xr) - s(xm), 4, dark))
        if y < snow_to:
            out.append(R(s(xl), top + y, s(xm) - s(xl), 4, snow) + R(s(xm), top + y, s(xr) - s(xm), 4, snow2))
        elif y < snow_to + 16 and snow_to:
            part = 1 - (y - snow_to) / 16
            out.append(R(s(xl), top + y, max(0, s((xm - xl) * part * .5)), 4, snow)
                       + R(s(xm - 6 * part), top + y, max(0, s(8 * part)), 4, snow))
    return merge("".join(out))


def poplar(x, y, h, pal, autumn):
    g1, g2 = (("#d9a72e", "#b07f1f") if autumn else (pal[6], pal[7]))
    return (R(x + 4, y - 8, 4, 8, "#5a4030") + R(x + 2, y - h, 8, h - 6, g2) + R(x, y - h + 8, 12, h - 18, g2)
            + R(x + 2, y - h + 4, 4, h - 14, g1))


def pine(x, y, pal):
    return (R(x + 8, y - 6, 4, 6, "#4b3527") + R(x, y - 14, 20, 8, pal[7]) + R(x + 3, y - 22, 14, 8, pal[7])
            + R(x + 6, y - 30, 8, 8, pal[7]) + R(x + 3, y - 14, 5, 4, pal[6]) + R(x + 6, y - 22, 4, 4, pal[6]))


def signboard(cx, lines, night):
    texts = [pixel_text(t, cx, 246 + 18 * i, 2, "#ffffff") for i, t in enumerate(lines)]
    w = max(t[1] for t in texts) + 24
    x = int(cx - w / 2)
    face = "#0f6b43" if not night else "#0b5535"
    return (R(x + 14, 284, 5, 30, "#8b8f98") + R(x + w - 19, 284, 5, 30, "#8b8f98")
            + R(x - 3, 235, w + 6, 52, "#e9edf2") + R(x, 238, w, 46, face) + "".join(t[0] for t in texts))


def month_stone(cx, name):
    txt, _ = pixel_text(name, cx, 303, 2, "#1b1f23")
    return R(cx - 22, 292, 44, 6, "#e8b72c") + R(cx - 24, 298, 48, 24, "#f1eee4") + R(cx - 24, 319, 48, 3, "#b9b4a4") + txt


def flag(cx, y, count, pole):
    _, w = pixel_text(str(count), cx, y, 2, "#ffffff")
    fw = w + 10
    txt, _ = pixel_text(str(count), cx + 2 + fw / 2, y - 29, 2, "#ffffff")
    return R(cx - 1, y - 36, 3, 38, pole) + R(cx + 2, y - 34, fw, 23, "#d43d3d") + txt


def gate(x):
    """The place where the year ends and starts again."""
    s = R(x - 60, 214, 6, 104, "#3a3f4b") + R(x + 54, 214, 6, 104, "#3a3f4b") + R(x - 66, 196, 132, 30, "#1b1f23")
    for i in range(22):
        s += R(x - 66 + i * 6, 190 if i % 2 else 184, 6, 6, "#ffffff") + R(x - 66 + i * 6, 184 if i % 2 else 190, 6, 6, "#1b1f23")
    return s + pixel_text("TODAY", x, 204, 2, "#ffd84d")[0]


def world(weeks, pal, night):
    """Everything that scrolls past, one year long."""
    n = len(weeks)
    length = n * STEP
    top = max(1, max(c for _, c in weeks))
    order = sorted(range(n), key=lambda i: -weeks[i][1])
    s = []
    wrap = lambda x, draw, reach: "".join(draw(x + d) for d in (-length, 0, length) if -reach < x + d < length + reach)
    for i in order:
        h = height(weeks[i][1], top)
        if h:
            seed = weeks[i][0]
            s.append(wrap(i * STEP + 30, lambda x: mountain(x, h, pal, random.Random(seed)), 125))
    tagged, flags = [], []
    for i in order:
        if weeks[i][1] >= 40 and len(tagged) < 10 and i not in tagged:
            tagged.append(i)
            flags.append(flag(i * STEP + 30, GROUND - height(weeks[i][1], top), weeks[i][1], "#8f9cc0" if night else "#1b1f23"))
    # lakes in the longest quiet part of the year
    run = []
    for i in range(n + 1):
        if i < n and weeks[i][1] <= 1:
            run.append(i)
        else:
            if len(run) >= 3:
                a, b = run[0] * STEP + 20, (run[-1] + 1) * STEP - 20
                blue, light = ("#4d9fd6", "#a9d8f2") if not night else ("#1f3f70", "#5d80b8")
                s.append(R(a, 280, b - a, 16, blue) + R(a + 14, 276, b - a - 28, 4, blue))
                s.append("".join(R(x, 284 + (x // 40 % 2) * 6, 18, 2, light) for x in range(a + 12, b - 24, 40)))
            run = []
    rng = random.Random(7)
    s.append(R(-2, GROUND, length + 4, 26, pal[6]) + R(-2, GROUND + 14, length + 4, 12, pal[7]))
    for x in range(0, length, 12):
        s.append(R(x, GROUND - rng.choice((0, 2, 4)), 12, 5, pal[6]))
    months, signs = [], []
    for i in range(n):
        first = dt.date.fromisoformat(weeks[i][0])
        for d in range(7):
            day = first + dt.timedelta(d)
            if day.day == 1 and i < n - 1:
                x = i * STEP + int(d * STEP / 7)
                if 95 < x < length - 95:        # keep the gate free
                    months.append((x, day))
    for k in range(len(PROJECTS)):
        a, b = int(k * n / len(PROJECTS)), int((k + 1) * n / len(PROJECTS))
        inside = [i for i in range(a + 1, b - 1)
                  if 190 < i * STEP + 30 < length - 190 and all(abs(i * STEP + 30 - m[0]) > 88 for m in months)] or list(range(a + 1, b - 1))
        signs.append(min(inside, key=lambda i: sum(weeks[j % n][1] for j in (i - 1, i, i + 1))) * STEP + 30)
    busy = [(x, 100) for x in signs] + [(m[0], 34) for m in months] + [(0, 76), (length, 76)]
    for x in range(8, length - 24, 34):
        x += rng.randrange(0, 14)
        if any(abs(x + 8 - c) < r for c, r in busy) or rng.random() < .3:
            continue
        month = dt.date.fromisoformat(weeks[min(n - 1, x // STEP)][0]).month
        s.append(pine(x, 308, pal) if rng.random() < .45 else poplar(x, 310, rng.randrange(34, 54, 4), pal, month in (10, 11)))
    s += [month_stone(x, f"{d:%b}") for x, d in months]
    s += [signboard(x, t, night) for x, t in zip(signs, PROJECTS)]
    s.append(gate(0) + gate(length))
    # road
    s.append(R(-2, 322, length + 4, 44, pal[8]) + R(-2, 322, length + 4, 3, "#d8d4c4") + R(-2, 363, length + 4, 3, "#d8d4c4"))
    s += [R(x, 342, 30, 4, "#e8c33c") for x in range(0, length, 60)]
    return f'<clipPath id="year"><rect x="-2" y="0" width="{length + 4}" height="{H}"/></clipPath>' \
           f'<g id="world"><g clip-path="url(#year)">{"".join(s)}</g>{"".join(flags)}</g>', length


def jeep(night):
    """A pixel 4x4. (0, 0) is the road under the rear bumper."""
    body, shade, glass = "#e6dcc3", "#b8ab8b", "#7fc4e8" if not night else "#35507a"
    s = R(-2, -3, 116, 6, "#000000", 'opacity="0.25"')
    s += '<g class="bounce">'
    s += R(20, -66, 52, 3, "#2b2f38") + R(24, -76, 18, 10, "#8a4b2a") + R(44, -73, 22, 7, "#3c7a4f") + R(24, -72, 18, 2, "#5e3019")
    s += R(14, -63, 62, 5, body) + R(10, -58, 70, 22, body) + R(80, -50, 4, 14, body)
    s += R(16, -56, 22, 17, glass) + R(43, -56, 26, 17, glass) + R(72, -54, 7, 15, glass) + R(47, -54, 4, 9, "#d9f0fb" if not night else "#5674a5")
    s += R(52, -50, 9, 11, "#c98f66") + R(51, -53, 11, 4, "#1b1f23")                    # driver
    s += R(4, -36, 106, 22, body) + R(4, -22, 106, 8, shade) + R(2, -18, 112, 5, "#2b2f38")
    s += R(40, -36, 2, 20, shade) + R(72, -36, 2, 20, shade) + R(46, -31, 7, 2, "#2b2f38")
    s += R(105, -33, 6, 7, "#fff3b0") + R(3, -32, 4, 7, "#d43d3d") + R(-3, -38, 6, 18, "#23262e")
    s += R(8, -92, 2, 56, "#2b2f38") + R(-14, -92, 22, 14, "#0f6b43") + R(3, -92, 5, 14, "#ffffff")
    s += R(-7, -88, 4, 6, "#ffffff") + R(-6, -87, 4, 3, "#0f6b43")
    if night:
        s += '<polygon points="111,-33 250,-54 250,4 111,-24" fill="#fff3b0" opacity="0.28"/>'
    s += "</g>"
    for x in (26, 90):
        s += R(x - 15, -23, 30, 10, "#23262e")
        s += (f'<g transform="translate({x} -11)"><g class="wheel"><circle r="13" fill="#17191f"/><circle r="7" fill="#c9cdd6"/>'
              + R(-1, -7, 2, 14, "#4a4d57") + R(-7, -1, 14, 2, "#4a4d57") + "</g></g>")
    for k in range(3):
        s += f'<rect class="dust" style="animation-delay:-{k * .4:.1f}s" x="-10" y="-8" width="7" height="7" fill="#cbbfa3"/>'
    return s


def sky(pal, mode, code, hour, sun):
    s = [R(0, i * 66, W, 68 if i < 3 else 110, c) for i, c in enumerate(pal[0])]
    clear = code in (None, 0, 1, 2)
    rise, sets = sun["rise"], sun["set"]
    if clear and mode == "night":
        rng = random.Random(3)
        for k in range(46):
            s.append(f'<rect class="star" style="animation-delay:-{k * .37 % 4:.2f}s" x="{rng.randrange(8, 830)}" y="{rng.randrange(44, 190)}" width="3" height="3" fill="#f4ead5"/>')
        part = ((hour - sets) % 24) / ((rise - sets) % 24)
        moon = ["..####.", ".###...", "###....", "###....", "###....", ".###...", "..####."]
        s.append(bitmap(moon, 5, int(90 + 640 * part), int(120 - 62 * math.sin(math.pi * part)), {"#": "#f4ead5"}))
    elif clear:
        part = min(1, max(0, (hour - rise) / (sets - rise)))
        x, y = int(90 + 640 * part), int(190 - 126 * math.sin(math.pi * part))
        s.append(f'<g class="sun">{R(x - 26, y - 14, 52, 28, "#ffe48a", "opacity=\'0.45\'")}{R(x - 14, y - 26, 28, 52, "#ffe48a", "opacity=\'0.45\'")}</g>'
                 + R(x - 18, y - 10, 36, 20, "#ffd84d") + R(x - 10, y - 18, 20, 36, "#ffd84d") + R(x - 8, y - 12, 8, 6, "#fff4bd"))
    heavy = not clear
    col = {"night": ("#3a4466", "#2a3350"), "grey": ("#d3dae3", "#aeb9c7")}.get(mode, ("#ffffff", "#d5e2ef"))
    spots = [(40, 70), (260, 104), (470, 62), (690, 112)] + ([(140, 52), (360, 78), (570, 98), (760, 58)] if heavy else [])
    row = "".join(cloud(x, y, *col) for x, y in spots)
    s.append(f'<g class="clouds"><g id="cl">{row}</g><use href="#cl" x="{W}"/></g>')
    # far ridge
    rng = random.Random(11)
    pts, h = [], 60
    for x in range(0, W, 12):
        h = max(34, min(104, h + rng.choice((-12, -8, 8, 12))))
        near = min(x, W - x) / 120
        pts.append(R(x, GROUND - int(h if near > 1 else 50 + (h - 50) * near), 12, int(h if near > 1 else 50 + (h - 50) * near), pal[1]))
    s.append(f'<g class="far"><g id="fr">{merge("".join(pts))}</g><use href="#fr" x="{W}"/></g>')
    return "".join(s)


def falling(code):
    if code in (71, 73, 75, 77, 85, 86):
        return "".join(f'<rect class="snow" style="animation-delay:-{k * .31 % 6:.2f}s" x="{k * 53 % W}" y="-6" width="4" height="4" fill="#ffffff"/>' for k in range(60))
    if code in (45, 48):
        return "".join(R(0, y, W, 14, "#e3e8ef", 'opacity="0.3"') for y in (170, 206, 240, 272))
    if code is not None and code >= 51:
        s = "".join(f'<rect class="rain" style="animation-delay:-{k * .13 % .8:.2f}s" x="{k * 47 % W}" y="-14" width="2" height="12" fill="#bfe0ff" opacity="0.7"/>' for k in range(60))
        if code >= 95:
            s += f'<rect class="flash" width="{W}" height="366" fill="#ffffff"/>'
        return s
    return ""


def strip(weeks, total):
    """The whole year at a glance, with a pointer that follows the jeep."""
    n = len(weeks)
    top = max(1, max(c for _, c in weeks))
    x0, bw = 22, (W - 44) / n
    s = [R(0, 366, W, H - 366, "#0d1117")]
    for i, (_, c) in enumerate(weeks):
        h = 3 if c == 0 else max(5, round(30 * math.sqrt(c / top)))
        s.append(R(round(x0 + i * bw, 1), 410 - h, round(bw - 3, 1), h, "#30363d" if c == 0 else "#39d353" if c > top * .4 else "#26a641" if c > top * .12 else "#0e6a34"))
    s.append(f'<g class="pointer">{R(x0 - 1, 372, 3, 40, "#ffd84d")}{R(x0 - 4, 370, 9, 5, "#ffd84d")}</g>')
    return "".join(s)


def key(weeks, total):
    return hashlib.sha256(json.dumps([weeks, total]).encode()).hexdigest()[:12]


def needs_update(path, weeks, total, now, hours=3):
    """True after new contributions, or when the sky in the picture is a few hours old."""
    try:
        old, when = re.search(r"<!-- data (\w+) drawn (\S+) -->", open(path, encoding="utf-8").read()).groups()
        return old != key(weeks, total) or now - dt.datetime.fromisoformat(when) > dt.timedelta(hours=hours, minutes=-10)
    except (OSError, AttributeError, ValueError):
        return True


def build(weeks, total, sun, now):
    hour = now.hour + now.minute / 60
    code = sun["code"]
    if hour < sun["rise"] - .6 or hour > sun["set"] + .7:
        mode = "night"
    elif code is not None and code >= 3:
        mode = "grey"
    else:
        mode = "dawn" if hour < sun["rise"] + .9 else "dusk" if hour > sun["set"] - 1.1 else "day"
    pal, night = PALETTES[mode], mode == "night"
    land, length = world(weeks, pal, night)
    secs = length / SPEED
    start = -secs * (len(weeks) - 6.6) / len(weeks)      # begin a few weeks before today
    place = f"Islamabad {now:%H:%M}"
    if sun["temp"] is not None:
        place += f", {sun['temp']:.0f}°C, {WMO.get(code, 'Clear').lower()}"
    label = f"A jeep drives past the last 12 months. Each mountain is one week, {total:,} contributions in total."
    css = (
        f".road{{animation:go {secs:.1f}s linear {start:.1f}s infinite}}"
        f"@keyframes go{{from{{transform:translateX({CAR_X}px)}}to{{transform:translateX({CAR_X - length}px)}}}}"
        f".pointer{{animation:pt {secs:.1f}s linear {start:.1f}s infinite}}@keyframes pt{{to{{transform:translateX({W - 44}px)}}}}"
        f".far{{animation:sl 150s linear infinite}}.clouds{{animation:sl 210s linear infinite}}@keyframes sl{{to{{transform:translateX(-{W}px)}}}}"
        ".wheel{animation:sp .9s linear infinite}@keyframes sp{to{transform:rotate(360deg)}}"
        ".bounce{animation:bo .56s steps(2) infinite}@keyframes bo{50%{transform:translateY(-2px)}}"
        ".dust{animation:du 1.2s linear infinite}@keyframes du{from{opacity:.8}to{opacity:0;transform:translate(-46px,-12px)}}"
        ".star{animation:tw 4s ease-in-out infinite}@keyframes tw{50%{opacity:.2}}"
        ".sun{animation:tw 5s ease-in-out infinite}"
        f".snow{{animation:sn 6s linear infinite}}@keyframes sn{{to{{transform:translate(-60px,376px)}}}}"
        f".rain{{animation:ra .8s linear infinite}}@keyframes ra{{to{{transform:translate(-30px,376px)}}}}"
        ".flash{opacity:0;animation:fl 7s steps(1) infinite}@keyframes fl{0%{opacity:.55}2%{opacity:0}4%{opacity:.4}6%{opacity:0}}"
        "@media (prefers-reduced-motion:reduce){*{animation-play-state:paused!important}}")
    panel = lambda x, w: R(x, 12, w, 24, "#0d1117", 'opacity="0.78"')
    right = f"{total:,} contributions in 12 months"
    lw, rw = int(len(place) * 7.25 + 20), int(len(right) * 7.25 + 20)
    txt = lambda x, t: f'<text x="{x}" y="28" {FONT} font-size="12" fill="#f0f3f8">{t}</text>'
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" shape-rendering="crispEdges" role="img" aria-label="{label}">',
        f"<title>{label}</title><!-- data {key(weeks, total)} drawn {now.isoformat(timespec='minutes')} --><style>{css}</style>",
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="18"/></clipPath><g clip-path="url(#card)">',
        sky(pal, mode, code, hour, sun),
        f'<g class="road">{land}<use href="#world" x="{-length}"/><use href="#world" x="{length}"/></g>',
        f'<g transform="translate({CAR_X - 56} 358)">{jeep(night)}</g>',
        falling(code),
        strip(weeks, total),
        panel(14, lw) + txt(24, place) + panel(W - 14 - rw, rw) + txt(W - 4 - rw, right),
        "</g></svg>"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "assets", "mountain-road.svg"))
    ap.add_argument("--weeks", help="JSON file with [[first day, count], ...] (preview only)")
    ap.add_argument("--now", help="HH:MM (preview only)")
    ap.add_argument("--weather", type=int, help="WMO weather code (preview only)")
    ap.add_argument("--check", action="store_true", help="only say if a new picture is needed")
    a = ap.parse_args()
    if a.weeks:
        weeks = json.load(open(a.weeks))
        total = sum(c for _, c in weeks)
    else:
        try:
            weeks, total = load_weeks()
        except Exception as e:      # keep the last good picture instead of drawing wrong numbers
            print("contributions unavailable, picture not changed:", e, file=sys.stderr)
            return
    if a.check:
        print("update=" + str(needs_update(a.out, weeks, total, karachi_now())).lower())
        return
    sun, now = load_sky(), karachi_now()
    if a.now:
        now = now.replace(hour=int(a.now[:2]), minute=int(a.now[3:]))
    if a.weather is not None:
        sun.update(code=a.weather, temp=sun["temp"] if sun["temp"] is not None else 12)
    svg = build(weeks, total, sun, now)
    open(a.out, "w", encoding="utf-8").write(svg)
    print(f"wrote {a.out} ({len(svg)} bytes), {len(weeks)} weeks, {total} contributions")


if __name__ == "__main__":
    main()
