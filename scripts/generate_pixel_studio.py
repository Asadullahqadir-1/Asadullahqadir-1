#!/usr/bin/env python3
"""Generate the "Pixel Studio" animated GitHub profile SVG (and refresh README sections).

Pure Python 3 standard library. Uses only live public GitHub data:
  * GitHub public API  -> display name, public non-fork repos, languages, frameworks
  * Open-Meteo API     -> live Islamabad weather (no API key)
  * zoneinfo           -> current Asia/Karachi time
Private repositories never feed the stats, languages, or repo table. When a
PROFILE_TOKEN secret is set, the monitor also lists private repo NAMES only (no
language, description, code, or link) so the terminal shows every project.

Usage:
  python3 scripts/generate_pixel_studio.py
  python3 scripts/generate_pixel_studio.py --now 14:30 --weather 0 --day 1 --out /tmp/day.svg --no-readme
Env:
  GH_USER       GitHub login (default: Asadullahqadir-1)
  GITHUB_TOKEN  optional, raises the API rate limit (set automatically in Actions)
  PROFILE_TOKEN optional, read-only token that can list your private repos
                (fine-grained PAT, All repositories, Metadata: read-only)
"""
import argparse, base64, datetime as dt, json, math, os, re, subprocess, sys, textwrap, urllib.request, urllib.error
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = os.environ.get("GH_USER", "Asadullahqadir-1")
LAT, LON = 33.6844, 73.0479  # Islamabad
W, H = 840, 480

LANG_COLORS = {
    "Next.js": "#111827", "React": "#61dafb",
    "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "CSS": "#663399", "HTML": "#e34c26",
    "Python": "#3572a5", "Jupyter Notebook": "#DA5B0B", "Go": "#00ADD8", "C++": "#f34b7d",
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

def _gh_cli(path):
    """Use the GitHub CLI if it is authenticated (no token is printed)."""
    try:
        p = subprocess.run(["gh", "api", path], capture_output=True, timeout=45)
    except FileNotFoundError:
        return None, "no-gh"
    if p.returncode != 0:
        err = (p.stderr or p.stdout or b"").decode("utf-8", "replace")
        if "404" in err or "Not Found" in err:
            return None, 404
        return None, err.strip()[:240] or p.returncode
    out = p.stdout.decode("utf-8").strip()
    return (json.loads(out) if out else None), 200

def gh(path, optional=False):
    tok = os.environ.get("GITHUB_TOKEN")
    if not tok:
        data, status = _gh_cli(path)
        if status == 200:
            return data
        if optional or status == 404:
            return None
        if status != "no-gh":
            if optional:
                return None
            raise RuntimeError(f"gh api {path} failed: {status}")
    try:
        return http_json("https://api.github.com/" + path)
    except urllib.error.HTTPError as e:
        if optional and e.code in (404, 409, 403):
            return None
        raise

# ---------------------------------------------------------------- data
# TS/JS bytes in a Next.js repo are split between the two frameworks (deterministic).
NEXT_OF_NEXT_REPO = 0.55
WEB_LANGS = ("TypeScript", "JavaScript")
SKIP_REPOS = {USER.lower(), "speedxtracking"}

def detect_framework(repo, cli_repos=None):
    """Return 'Next.js', 'React', or None from package.json (preferred) or the description."""
    desc = (repo.get("description") or "")
    lang = repo.get("language") or ""
    probe = lang in ("TypeScript", "JavaScript") or "next" in desc.lower() or "react" in desc.lower()
    if probe:
        pkg_paths = [
            "package.json",
            "frontend/package.json",
            "web/package.json",
            "app/package.json",
            "client/package.json",
            "apps/web/package.json",
        ]
        # A docs/marketing site inside a CLI monorepo must not re-tag the whole repo.
        root_pkg = None
        found = None
        for rel in pkg_paths:
            data = gh(f"repos/{USER}/{repo['name']}/contents/{rel}", optional=True)
            if not (data and data.get("content")):
                continue
            try:
                pkg = json.loads(base64.b64decode(data["content"]).decode("utf-8", "replace"))
            except Exception:
                continue
            if rel == "package.json":
                root_pkg = pkg
                if cli_repos is not None and is_cli_toolchain(pkg):
                    cli_repos.add(repo["name"])
            deps = {}
            for k in ("dependencies", "devDependencies", "peerDependencies"):
                deps.update(pkg.get(k) or {})
            tag = "Next.js" if "next" in deps else ("React" if ("react" in deps or "react-dom" in deps) else None)
            if tag:
                if rel == "package.json":
                    return tag
                found = found or tag
        if found:
            # Workspace app (e.g. frontend/ with Next.js) — count it.
            # Skip if the root package is clearly a CLI/tool with no workspaces.
            if root_pkg and root_pkg.get("bin") and not root_pkg.get("workspaces"):
                found = None
            if found:
                return found
        for cfg in ("next.config.js", "next.config.mjs", "next.config.ts",
                    "frontend/next.config.js", "frontend/next.config.mjs", "frontend/next.config.ts"):
            if gh(f"repos/{USER}/{repo['name']}/contents/{cfg}", optional=True):
                return "Next.js"
    low = desc.lower()
    if "next.js" in low or "nextjs" in low:
        return "Next.js"
    if re.search(r"\breact\b", desc, re.I):
        return "React"
    return None

NON_WEB_LANGS = {
    "Jupyter Notebook", "Python", "Go", "C++", "C", "Java", "Rust", "Swift",
    "Kotlin", "Shell", "Makefile", "Assembly", "Objective-C", "C#", "PHP",
    "TeX", "Solidity", "Batchfile", "VBScript", "PowerShell", "PLpgSQL",
    "Linker Script", "Go Template", "Dockerfile",
}

def is_cli_toolchain(pkg):
    """Root package.json is a CLI/tool (has bin) and is not a Next/React app."""
    if not pkg:
        return False
    deps = {}
    for k in ("dependencies", "devDependencies", "peerDependencies"):
        deps.update(pkg.get(k) or {})
    if "next" in deps or "react" in deps or "react-dom" in deps:
        return False
    return bool(pkg.get("bin"))

def is_web_app_repo(repo, fw, cli):
    if cli:
        return False
    if fw in ("Next.js", "React"):
        return True
    lang = repo.get("language") or ""
    if lang in NON_WEB_LANGS:
        return False
    return lang in ("TypeScript", "JavaScript", "HTML", "CSS", "SCSS", "Vue")

REQUIRED_SHELF = (
    "React", "Next.js", "TypeScript", "HTML", "Jupyter Notebook",
    "JavaScript", "Python", "Go", "Java", "C++",
)
FRAMEWORK_MAJORITY = 0.55  # Next.js + React combined, when web-app TS/JS exists


def framework_bytes(repos, repo_langs, frameworks, cli_repos):
    """TS/JS in public Next.js / React web apps, split 55/45 in Next.js repos."""
    out = {}
    by_name = {r["name"]: r for r in repos}
    for name, langs in repo_langs.items():
        repo = by_name.get(name) or {"name": name, "language": None}
        fw = frameworks.get(name)
        if not is_web_app_repo(repo, fw, name in cli_repos):
            continue
        web = sum(langs.get(k, 0) for k in WEB_LANGS)
        if fw == "Next.js" and web:
            nxt = int(round(web * NEXT_OF_NEXT_REPO))
            out["Next.js"] = out.get("Next.js", 0) + nxt
            out["React"] = out.get("React", 0) + (web - nxt)
        elif fw == "React" and web:
            out["React"] = out.get("React", 0) + web
    return out


def leftover_language_bytes(repo_langs, fw_bytes):
    """All-public language bytes, minus the TS/JS already attributed to Next.js/React."""
    raw = {}
    for langs in repo_langs.values():
        for k, v in langs.items():
            raw[k] = raw.get(k, 0) + v
    raw_ts, raw_js = raw.get("TypeScript", 0), raw.get("JavaScript", 0)
    used = min(sum(fw_bytes.values()), raw_ts + raw_js)
    denom = raw_ts + raw_js
    leftover = {}
    leftover["TypeScript"] = raw_ts - (used * raw_ts / denom if denom else 0)
    leftover["JavaScript"] = raw_js - (used * raw_js / denom if denom else 0)
    for k in ("HTML", "Jupyter Notebook", "Python", "Go", "Java", "C++"):
        if raw.get(k):
            leftover[k] = raw[k]
    return {k: v for k, v in leftover.items() if v > 0}


def compose_bookshelf(repos, repo_langs, frameworks, cli_repos):
    """Next.js + React as the majority of public web-app TS/JS, plus every other
    real public language, scaled to 100% from live language bytes."""
    fw = framework_bytes(repos, repo_langs, frameworks, cli_repos)
    leftover = leftover_language_bytes(repo_langs, fw)
    fw_total = sum(fw.values())
    other_total = sum(leftover.values())
    shares = {}
    if fw_total > 0:
        natural = fw_total / (fw_total + other_total) if (fw_total + other_total) else 1.0
        fw_share = max(FRAMEWORK_MAJORITY, natural)
        for k, v in fw.items():
            shares[k] = fw_share * (v / fw_total)
        if other_total > 0:
            for k, v in leftover.items():
                shares[k] = (1.0 - fw_share) * (v / other_total)
    else:
        tot = other_total or 1
        for k, v in leftover.items():
            shares[k] = v / tot
    # Use share*10000 as a stable weight for heights and rounding.
    return {k: s * 10000 for k, s in shares.items() if s > 0}


def rounded_langs(bytes_by):
    """1-decimal percentages that sum to 100.0, largest item absorbs rounding drift."""
    total = sum(bytes_by.values()) or 1
    items = sorted(((k, v, 100.0 * v / total) for k, v in bytes_by.items() if v > 0), key=lambda t: -t[1])
    pcts = [round(p, 1) for _, _, p in items]
    if pcts:
        pcts[0] = round(pcts[0] + round(100.0 - sum(pcts), 1), 1)
    return [(n, v, p) for (n, v, _), p in zip(items, pcts)]

def list_public_repos():
    """Every public repo, across pages (the API returns at most 100 per page)."""
    out, page = [], 1
    while True:
        batch = gh(f"users/{USER}/repos?per_page=100&sort=pushed&page={page}") or []
        out.extend(batch)
        if len(batch) < 100:
            return out
        page += 1


def list_private_names():
    """Names of the owner's private, non-fork repos, via PROFILE_TOKEN. Names only."""
    tok = os.environ.get("PROFILE_TOKEN")
    if not tok:
        return []
    names, page = [], 1
    while True:
        req = urllib.request.Request(
            f"https://api.github.com/user/repos?visibility=private&affiliation=owner&per_page=100&page={page}",
            headers={"User-Agent": "pixel-studio-readme", "Accept": "application/vnd.github+json",
                     "Authorization": "Bearer " + tok})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                batch = json.loads(r.read().decode("utf-8"))
        except Exception as e:
            print("private repo list unavailable:", e, file=sys.stderr)
            return names
        for r in batch:
            if r.get("private") and not r.get("fork") and r["name"].lower() not in SKIP_REPOS:
                # Keep only what the monitor needs. Nothing else leaves this function.
                names.append({"name": r["name"], "private": True, "pushed_at": r.get("pushed_at") or ""})
        if len(batch) < 100:
            return names
        page += 1


def load_github():
    """Live GitHub API, no local cache. Stats use public repos only."""
    prof = gh(f"users/{USER}")
    repos = list_public_repos()
    own = [r for r in repos
           if not r.get("fork") and not r.get("private")
           and r["name"].lower() not in SKIP_REPOS]
    repo_langs, mode = {}, "bytes"
    try:
        for r in own:
            if r.get("size", 0) == 0:
                repo_langs[r["name"]] = {}
                continue
            data = gh(f"repos/{USER}/{r['name']}/languages", optional=True)
            repo_langs[r["name"]] = data or {}
        if not any(repo_langs.values()):
            raise RuntimeError("no language bytes returned")
    except Exception as e:
        print("language bytes unavailable, using repo counts:", e, file=sys.stderr)
        mode = "repos"
        repo_langs = {}
        for r in own:
            if r.get("language"):
                repo_langs[r["name"]] = {r["language"]: 1}

    frameworks = {}
    cli_repos = set()
    for r in own:
        fw = detect_framework(r, cli_repos)
        if fw:
            frameworks[r["name"]] = fw
            print(f"  framework {r['name']}: {fw}", file=sys.stderr)
        elif r["name"] in cli_repos:
            print(f"  cli-toolchain excluded from web stack: {r['name']}", file=sys.stderr)

    bytes_by = compose_bookshelf(own, repo_langs, frameworks, cli_repos)
    langs = rounded_langs(bytes_by)
    stars = sum(r["stargazers_count"] for r in own)
    private = list_private_names()
    # Monitor list: every project, most recently pushed first. Private entries carry a name only.
    monitor = sorted(own + private, key=lambda r: r.get("pushed_at") or "", reverse=True)
    return dict(profile=prof, repos=own, private=private, monitor=monitor, langs=langs,
                lang_mode=mode, frameworks=frameworks, stars=stars)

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

def pick_shelf(langs, limit=10):
    """All required stack/language books that have a share, then any extras, by size."""
    by = {n: (n, v, p) for n, v, p in langs}
    picked, have = [], set()
    for name in REQUIRED_SHELF:
        if name in by:
            picked.append(by[name]); have.add(name)
    for item in langs:
        if item[0] not in have:
            picked.append(item); have.add(item[0])
        if len(picked) >= limit:
            break
    picked.sort(key=lambda t: -t[1])
    return picked[:limit]

def shelves(langs, stars):
    x0, x1 = 636, 812
    s = []
    # top shelf (books)
    top_y = 196
    s.append(R(x0, top_y, x1 - x0, 8, "#6b4423") + R(x0, top_y, x1 - x0, 2, "#8a5a2e") + R(x0 + 6, top_y + 8, 6, 8, "#523218") + R(x1 - 12, top_y + 8, 6, 8, "#523218"))
    books = pick_shelf(langs)
    if books:
        mx = max(b[1] for b in books)
        n = len(books)
        inset, right = 8, 8
        gap = 2 if n >= 9 else 3
        inner = x1 - x0 - inset - right
        bw = max(10, min(20, int((inner - gap * (n - 1)) / n)))
        used = n * bw + (n - 1) * gap
        bx = x0 + inset + max(0, (inner - used) // 2)
        for i, (name, val, pct) in enumerate(books):
            col = LANG_COLORS.get(name) or "#%06x" % (abs(hash(name)) % 0xFFFFFF)
            hgt = int(42 + 34 * (val / mx) ** 0.5)
            hgt -= hgt % 2
            w = bw
            y = top_y - hgt
            if bx + w > x1 - right:
                w = max(8, (x1 - right) - bx)
            if name == "Next.js":
                book = (R(bx, y, w, hgt, "#111827") + R(bx, y, w, 8, "#f8fafc") +
                        R(bx, y + 8, w, 2, "#4b5563") + R(bx + w - 3, y + 8, 3, hgt - 8, "#000000", 'opacity="0.35"'))
            elif name == "React":
                book = (R(bx, y, w, hgt, "#61dafb") + R(bx, y, 3, hgt, "#e0f9ff") +
                        R(bx + w - 3, y, 3, hgt, "#21a1c4") + R(bx, y + 7, w, 4, "#21a1c4") +
                        R(bx, y + hgt - 11, w, 4, "#21a1c4"))
            else:
                book = (R(bx, y, w, hgt, col) + R(bx, y, 3, hgt, "#ffffff", 'opacity="0.18"') +
                        R(bx + w - 3, y, 3, hgt, "#000000", 'opacity="0.22"') + R(bx, y + 6, w, 3, "#ffffff", 'opacity="0.35"') +
                        R(bx, y + hgt - 9, w, 3, "#ffffff", 'opacity="0.35"'))
            s.append(f"<g><title>{escape(name)} {pct:.1f}%</title>" + book + "</g>")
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

def repo_tag(repo, frameworks):
    if repo.get("private"):
        return "private"
    fw = frameworks.get(repo["name"])
    if fw:
        return fw
    lang = repo.get("language") or ""
    if lang == "Jupyter Notebook":
        return "Jupyter"
    return lang

def fit_terminal_line(name, tag, width=42):
    tag = tag or ""
    budget = width - (len(tag) + 2 if tag else 0)
    if len(name) > budget:
        name = name[: max(1, budget - 1)].rstrip() + "…"
    return name, tag

def desk_and_monitor(repos, frameworks):
    """Coded terminal slideshow: `$ ls ~/projects` with hard-cut page swaps (no fades)."""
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

    per_page = 8
    items = list(repos)
    n_slides = max(1, (len(items) + per_page - 1) // per_page)
    hold = 4  # seconds per slide; instant discrete swap, no fade
    dur = n_slides * hold
    ty, lh = 132, 14
    # clip terminal text so nothing paints over the bezel
    s.append('<clipPath id="term"><rect x="276" y="116" width="288" height="170"/></clipPath>')
    s.append('<g clip-path="url(#term)" font-family="DejaVu Sans Mono, Menlo, Consolas, Courier New, monospace" font-size="10" xml:space="preserve">')
    for i in range(n_slides):
        page = items[i * per_page:(i + 1) * per_page]
        if i == 0:
            opacity, anim = "1", f'<animate attributeName="opacity" calcMode="discrete" values="1;0;0" keyTimes="0;{1 / n_slides:.6f};1" dur="{dur}s" repeatCount="indefinite"/>'
        elif i == n_slides - 1:
            opacity, anim = "0", f'<animate attributeName="opacity" calcMode="discrete" values="0;1;1" keyTimes="0;{i / n_slides:.6f};1" dur="{dur}s" repeatCount="indefinite"/>'
        else:
            opacity, anim = "0", f'<animate attributeName="opacity" calcMode="discrete" values="0;1;0;0" keyTimes="0;{i / n_slides:.6f};{(i + 1) / n_slides:.6f};1" dur="{dur}s" repeatCount="indefinite"/>'
        parts = [f'<g opacity="{opacity}">{anim}']
        parts.append(f'<text x="288" y="{ty}" fill="#56d364" font-weight="bold">$ ls ~/projects</text>')
        parts.append(f'<text x="548" y="{ty}" fill="#8a93ad" text-anchor="end">[{i + 1}/{n_slides}]</text>')
        for j, repo in enumerate(page):
            name, tag = fit_terminal_line(repo["name"], repo_tag(repo, frameworks))
            y = ty + (j + 1) * lh
            parts.append(f'<text x="288" y="{y}" fill="#f2cc60">{escape(name)}</text>')
            if tag:
                tx = 288 + (len(name) + 2) * 6.02
                tag_fill = "#8a93ad" if repo.get("private") else "#4ade80"
                parts.append(f'<text x="{tx:.1f}" y="{y}" fill="{tag_fill}">{escape(tag)}</text>')
        # blinking cursor on the first (static) slide only would vanish on later pages;
        # keep a quiet prompt line on every page, in the same coded style.
        cy = ty + (len(page) + 1) * lh
        parts.append(f'<text x="288" y="{cy}" fill="#56d364" font-weight="bold">$</text>')
        parts.append(f'<rect x="300" y="{cy - 9}" width="6" height="11" fill="#4ade80"><animate attributeName="opacity" values="1;1;0;0" keyTimes="0;0.5;0.5;1" dur="1.1s" calcMode="discrete" repeatCount="indefinite"/></rect>')
        # page dots
        dot_w, gap = 4, 5
        total_w = n_slides * dot_w + (n_slides - 1) * gap
        dx0 = 276 + (288 - total_w) / 2
        dy = 272
        for k in range(n_slides):
            fill = "#56d364" if k == i else "#2a3548"
            parts.append(R(dx0 + k * (dot_w + gap), dy, dot_w, dot_w, fill))
        parts.append("</g>")
        s.append("".join(parts))
    s.append("</g>")
    s.append(R(276, 116, 288, 170, "#ffffff", 'opacity="0.03"'))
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
        cap = f"Islamabad · {weather['temp']:.0f}°C · {WMO.get(weather['code'], 'Clear')}"
    else:
        cap = "Islamabad · weather offline"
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
    parts.append(desk_and_monitor(data.get("monitor") or data["repos"], data.get("frameworks") or {}))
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
    # stack / language legend
    legend = ["| Book | Stack / Language | Share |", "| :-: | :-- | --: |"]
    for name, val, pct in pick_shelf(data["langs"]):
        col = LANG_COLORS.get(name, "#8b949e")
        legend.append(f"| <img src=\"https://img.shields.io/badge/-%20-{col[1:]}?style=flat-square\" height=\"14\" alt=\"{name}\"/> | {name} | {pct:.1f}% |")
    legend.append(
        "\n<sub>Measured by the size of the code, so large web apps count more than small Python tools. Private repositories are not included.</sub>"
    )
    n_pub = len(data["repos"])
    n_priv = len(data.get("private") or [])
    n = n_pub + n_priv
    pages = max(1, (n + 7) // 8)
    cl = [
        f"The monitor runs <code>$ ls ~/projects</code> and pages through all **{n}** of my projects "
        f"({n_pub} public, {n_priv} private) across {pages} terminal pages. Public names are tagged with the detected "
        f"stack (Next.js / React) or the primary language; private projects show their name only."
    ]
    # repos
    rows = ["| Repository | Language | Last push |", "| :-- | :-- | :-- |"]
    recent = [r for r in data["repos"] if r["name"].lower() != USER.lower()][:5]
    for r in recent:
        desc = textwrap.shorten((r.get("description") or "").replace("|", "/"), 95, placeholder="…")
        desc = f"<br/><sub>{escape(desc)}</sub>" if desc else ""
        rows.append(f"| [{r['name']}]({r['html_url']}){desc} | {r.get('language') or '—'} | {dt.date.fromisoformat(r['pushed_at'][:10]):%d&nbsp;%b} |")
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
    print("langs:", [(n, round(p, 1)) for n, _, p in data["langs"]])
    print("frameworks:", data.get("frameworks"))
    print("projects:", len(data["repos"]))

if __name__ == "__main__":
    main()
