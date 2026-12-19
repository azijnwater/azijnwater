"""Generate the profile README in the style of alicevh.systems.

Writes, next to this file:
  assets/banner-left.svg     name, pronunciation, LED plate
  assets/banner-eclipse.svg  the eclipse half, linked to the site
  assets/btn-site.svg        the alicevh.systems LED button
  assets/stats.svg           totals, contribution grid, stars timeline, top languages
  README.md

The contribution calendar is read from the public profile, which already counts
private contributions. Set GH_TOKEN (a classic token with `repo` and `read:org`)
so commits, pull requests and languages include private and organisation repos too.
"""
import datetime as dt
import json
import os
import random
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from glyphs import G, IPA_DOTS, dots

OUT = Path(__file__).parent
USER = "azijnwater"
SITE = "https://alicevh.systems"


# Scene size and the split between the name half and the eclipse half.
W, H, SPLIT = 1200, 420, 840

# Colours taken from the site.
LIT = "#f4f1f7"
OFF = "#1f1f23"
PLATE = "#0d0d0f"


# ---------------------------------------------------------------- data

# GH_TOKEN: your personal token, which unlocks private and org repos.
# GITHUB_TOKEN: the workflow's own token; only used to avoid anonymous rate limits.
TOKEN = os.environ.get("GH_TOKEN") or None
AUTH = TOKEN or os.environ.get("GITHUB_TOKEN") or None
NOW = dt.datetime.now(dt.timezone.utc)
YEAR_AGO = (NOW - dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url, data=None, headers=None, raw=False, auth=True):
    hdrs = {"User-Agent": "profile-readme", **(headers or {})}
    if auth and AUTH and url.startswith("https://api.github.com"):
        hdrs["Authorization"] = f"bearer {AUTH}"
    req = urllib.request.Request(url, data=data, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read().decode()
            return (body, r.headers) if raw else body
    except urllib.error.HTTPError as e:
        # The workflow's built-in token is refused on some public endpoints
        # (stargazers, for one); those work anonymously.
        if e.code == 403 and auth and AUTH and not TOKEN:
            return fetch(url, data, headers, raw, auth=False)
        raise


def api(path, headers=None):
    return json.loads(fetch(f"https://api.github.com/{path}", headers=headers))


def api_all(path, headers=None):
    """Follow `Link: rel=next` pagination."""
    out, url = [], f"https://api.github.com/{path}"
    while url:
        body, hdrs = fetch(url, headers=headers, raw=True)
        out += json.loads(body)
        m = re.search(r'<([^>]+)>; rel="next"', hdrs.get("Link", ""))
        url = m.group(1) if m else None
    return out


def contributions():
    """[(date, count, level)] for the last year, oldest first.

    The public calendar already includes private contributions when the profile
    setting "Private contributions" is on, so no token is needed here.
    """
    h = fetch(f"https://github.com/users/{USER}/contributions")
    cells = re.findall(r'data-date="([0-9-]+)" id="(contribution-day-component-[0-9-]+)" data-level="(\d)"', h)
    tips = dict(re.findall(r'for="(contribution-day-component-[0-9-]+)"[^>]*>([^<]*)</tool-tip>', h))
    days = []
    for date, cid, level in cells:
        m = re.match(r"(\d+) contribution", tips.get(cid, ""))
        days.append((dt.date.fromisoformat(date), int(m.group(1)) if m else 0, int(level)))
    return sorted(days)


def repos():
    """Repos to count. With a token this includes private and organisation repos."""
    if TOKEN:
        return api_all("user/repos?affiliation=owner,collaborator,organization_member&per_page=100")
    return api_all(f"users/{USER}/repos?per_page=100")


def commit_count(full_name):
    """Commits by USER in the last year, read from the last page number at one commit per page."""
    try:
        body, hdrs = fetch(
            f"https://api.github.com/repos/{full_name}/commits?author={USER}&since={YEAR_AGO}&per_page=1", raw=True
        )
    except urllib.error.HTTPError as e:
        if e.code == 409:  # empty repository
            return 0
        raise
    m = re.search(r'[?&]page=(\d+)>; rel="last"', hdrs.get("Link", ""))
    return int(m.group(1)) if m else len(json.loads(body))


def pull_requests():
    q = urllib.parse.quote(f"author:{USER} type:pr created:>={YEAR_AGO[:10]}")
    return api(f"search/issues?q={q}&per_page=1")["total_count"]


STAR_CACHE = OUT / "assets" / "stars.json"


def star_dates(repo_list):
    """Star dates across repos. Listing stargazers needs a personal token, so dates
    are cached in assets/stars.json; without a token, cached dates are reused and
    any new stars are dated today."""
    try:
        cache = json.loads(STAR_CACHE.read_text())
    except (OSError, ValueError):
        cache = {}
    today = NOW.date().isoformat()
    for r in repo_list:
        if r["fork"]:
            continue
        name, count = r["full_name"], r["stargazers_count"]
        if not count:
            cache.pop(name, None)
            continue
        try:
            stars = api_all(f"repos/{name}/stargazers?per_page=100",
                            headers={"Accept": "application/vnd.github.star+json"})
            cache[name] = sorted(s["starred_at"][:10] for s in stars)
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403):
                raise
            known = sorted(cache.get(name, []))[:count]
            cache[name] = known + [today] * (count - len(known))
    STAR_CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n")
    return sorted(dt.date.fromisoformat(d) for dates in cache.values() for d in dates)


def gather():
    days = contributions()
    repo_list = [r for r in repos() if not r["fork"]]
    commits, weighted = 0, {}
    for r in repo_list:
        n = commit_count(r["full_name"])
        if not n:
            continue
        commits += n
        # Spread this repo's commits over its languages by byte share, so a repo
        # full of vendored or generated files can't dominate on size alone.
        langs = api(f"repos/{r['full_name']}/languages")
        size = sum(langs.values())
        for lang, b in langs.items():
            weighted[lang] = weighted.get(lang, 0) + n * b / size
    # Stars: repos you own plus the projects listed in the README.
    projects = [api(f"repos/{name}") for name in PROJECTS]
    owned = [r for r in repo_list if r["owner"]["login"] == USER]
    star_repos = owned + [p for p in projects if p["full_name"] not in {r["full_name"] for r in owned}]
    return {
        "days": days,
        "commits": commits,
        "prs": pull_requests(),
        "langs": top_languages(weighted),
        "stars": star_dates(star_repos),
        "projects": projects,
    }


def streaks(days):
    longest = run = 0
    for _, c, _ in days:
        run = run + 1 if c else 0
        longest = max(longest, run)
    # Today may not have activity yet; a streak still counts if yesterday did.
    tail = days[:-1] if days and days[-1][1] == 0 else days
    current = 0
    for _, c, _ in reversed(tail):
        if not c:
            break
        current += 1
    return current, longest


def top_languages(totals, n=5):
    total = sum(totals.values()) or 1
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])[:n]
    return [(name, size / total) for name, size in ranked]


# ---------------------------------------------------------------- shared bits

def grid_dots(rows, x0, y0, pitch, r, row_offset=0):
    return "".join(
        f'<circle cx="{x0 + (x + 0.5) * pitch:.1f}" cy="{y0 + (y + row_offset + 0.5) * pitch:.1f}" r="{r}"/>'
        for y, row in enumerate(rows)
        for x, c in enumerate(row)
        if c == "#"
    )


def text_w(text, pitch):
    return (len(text) * 6 - 1) * pitch


def led_name(lang):
    return "".join(ch for ch in lang.upper() if ch in G)


# ---------------------------------------------------------------- banner

def scene(led_lines):
    rnd = random.Random(7)
    # Eclipse placed as on the site: disc centre at ~83% across, vertically centred.
    ex, ey, er = 991, 205, 96

    stars = "".join(
        f'<circle class="tw" style="animation-delay:-{rnd.uniform(0, 6):.1f}s" '
        f'cx="{rnd.uniform(0, W):.0f}" cy="{rnd.uniform(0, H * 0.62):.0f}" r="{rnd.choice([0.6, 0.8, 1.1])}"/>'
        for _ in range(70)
    )

    # Dust drifts 260px left; keep every speck on one side of the split so none vanish at the seam.
    def speck():
        x = rnd.choice([rnd.uniform(300, SPLIT - 10), rnd.uniform(SPLIT + 270, W + 120)])
        return (
            f'<circle class="dust" style="animation-duration:{rnd.uniform(14, 26):.0f}s;animation-delay:-{rnd.uniform(0, 26):.0f}s" '
            f'cx="{x:.0f}" cy="{rnd.uniform(150, H + 60):.0f}" r="{rnd.uniform(0.7, 1.6):.1f}"/>'
        )

    specks = "".join(speck() for _ in range(26))

    np_ = 6.4
    nx = 64
    ny = ey - 7 * np_ / 2 - 40
    name_svg = dots("Alice Vanderhoeven", nx, ny, np_, 2.3, "name")

    ip = 3.05
    iy = ny + 7 * np_ + 16
    ipa = "".join(
        f'<circle cx="{nx + (x + 0.5) * ip:.1f}" cy="{iy + (y + 0.5) * ip:.1f}" r="1.05"/>' for x, y in IPA_DOTS
    )

    lp, pad = 3.6, 6
    cols = max(len(s) for s in led_lines) * 6 + 1
    lx, ly = nx, iy + 7 * ip + 22
    pw, ph = cols * lp + pad * 2, 9 * lp + pad * 2
    n, T = len(led_lines), 3.2 * len(led_lines)
    msgs = "".join(
        dots(s, lx + pad + lp, ly + pad + lp, lp, 1.25, "msg first" if k == 0 else "msg").replace(
            "<g ", f'<g style="animation-delay:-{((n - k) % n) * T / n:.2f}s" ', 1
        )
        for k, s in enumerate(led_lines)
    )


    style = f'''<style>
  .name circle, .ipa circle {{ fill:#f1eff4 }}
  .ipa circle {{ opacity:.5 }}
  .msg circle {{ fill:{LIT}; opacity:.92 }}
  .msg {{ opacity:0; animation: led {T}s step-end infinite }}
  .tw {{ fill:#cfcfd4; animation: tw 6s ease-in-out infinite alternate }}
  .dust {{ fill:#8a8a8a; opacity:0; animation: dust linear infinite }}
  .glow {{ transform-origin:{ex + 8}px {ey + 8}px; animation: breathe 9s ease-in-out infinite }}
  .ping {{ transform-origin:{ex}px {ey}px; opacity:0; animation: ping 7s ease-out 2s infinite }}
  @keyframes led {{ 0% {{ opacity:1 }} {100 / n:.2f}% {{ opacity:0 }} }}
  @keyframes tw {{ from {{ opacity:.15 }} to {{ opacity:.7 }} }}
  @keyframes dust {{ 0% {{ opacity:0; transform:translate(0,0) }} 15% {{ opacity:.55 }} 85% {{ opacity:.55 }} 100% {{ opacity:0; transform:translate(-260px,-140px) }} }}
  @keyframes breathe {{ 0%,100% {{ opacity:1; transform:scale(1) }} 50% {{ opacity:.84; transform:scale(1.025) }} }}
  @keyframes ping {{ 0% {{ opacity:.45; transform:scale(1) }} 22% {{ opacity:0; transform:scale(1.32) }} 100% {{ opacity:0 }} }}
  @media (prefers-reduced-motion: reduce) {{ * {{ animation:none !important }} .first {{ opacity:1 }} }}
</style>'''
    defs = f'''<linearGradient id="skyg" x1="0.42" y1="0" x2="0.58" y2="1">
    <stop offset="0.598" stop-color="#000"/><stop offset="0.882" stop-color="#555"/><stop offset="1" stop-color="#666"/>
  </linearGradient>
  <radialGradient id="lightg"><stop offset="0" stop-color="#fff" stop-opacity=".07"/><stop offset=".62" stop-color="#fff" stop-opacity="0"/></radialGradient>
  <filter id="blur" x="-60%" y="-60%" width="220%" height="220%"><feGaussianBlur stdDeviation="17"/></filter>
  <pattern id="off" width="{lp}" height="{lp}" patternUnits="userSpaceOnUse"><circle cx="{lp / 2}" cy="{lp / 2}" r="1.1" fill="{OFF}"/></pattern>'''
    body = f'''<rect width="{W}" height="{H}" fill="#000"/>
  <rect width="{W}" height="{H}" fill="url(#skyg)"/>
  <circle cx="{ex - 220}" cy="{ey + 20}" r="330" fill="url(#lightg)"/>
  {stars}
  {specks}
  <circle class="glow" cx="{ex + 8}" cy="{ey + 8}" r="{er - 2}" fill="#fef7ff" filter="url(#blur)"/>
  <circle class="ping" cx="{ex}" cy="{ey}" r="{er + 4}" fill="none" stroke="#fef7ff" stroke-width="1.5"/>
  <circle cx="{ex}" cy="{ey}" r="{er}" fill="#000"/>
  {name_svg}
  <g class="ipa">{ipa}</g>
  <rect x="{lx}" y="{ly}" width="{pw}" height="{ph}" rx="3" fill="{PLATE}" stroke="#ffffff0d"/>
  <rect x="{lx + pad}" y="{ly + pad}" width="{cols * lp}" height="{9 * lp}" fill="url(#off)"/>
  {msgs}'''
    return style, defs, body


def slice_svg(led_lines, x0, x1, label, rounded_left):
    style, defs, body = scene(led_lines)
    w, r = x1 - x0, 14
    if rounded_left:
        clip = f"M{x0 + r},0 H{x1} V{H} H{x0 + r} Q{x0},{H} {x0},{H - r} V{r} Q{x0},0 {x0 + r},0 Z"
    else:
        clip = f"M{x0},0 H{x1 - r} Q{x1},0 {x1},{r} V{H - r} Q{x1},{H} {x1 - r},{H} H{x0} Z"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} 0 {w} {H}" width="{w}" height="{H}" role="img" aria-label="{label}">
{style}
<defs>
  {defs}
  <clipPath id="frame"><path d="{clip}"/></clipPath>
</defs>
<g clip-path="url(#frame)">
  {body}
</g>
</svg>
'''


def button(label):
    p, pad = 3.2, 5
    cols = len(label) * 6 + 1
    w, h = cols * p + pad * 2, 9 * p + pad * 2
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.1f} {h:.1f}" width="{w:.1f}" height="{h:.1f}" role="img" aria-label="{label.lower()}">
<defs><pattern id="off" width="{p}" height="{p}" patternUnits="userSpaceOnUse" x="{pad}" y="{pad}"><circle cx="{p / 2}" cy="{p / 2}" r="1" fill="{OFF}"/></pattern></defs>
<rect width="{w:.1f}" height="{h:.1f}" rx="3" fill="{PLATE}"/>
<rect x="{pad}" y="{pad}" width="{cols * p:.1f}" height="{9 * p:.1f}" fill="url(#off)"/>
<g fill="{LIT}" opacity=".92">{dots(label, pad + p, pad + p, p, 1.15)[3:-4]}</g>
</svg>
'''


# ---------------------------------------------------------------- stats panel

def tile_row(out, tiles, y, SW, M):
    gap = 16
    tw = (SW - 2 * M - 3 * gap) / 4
    for i, (num, label) in enumerate(tiles):
        x = M + i * (tw + gap)
        out.append(f'<rect x="{x:.1f}" y="{y}" width="{tw:.1f}" height="96" rx="4" fill="{PLATE}" stroke="#ffffff0d"/>')
        out.append(dots(num, x + 20, y + 18, 5.4, 2.05, "big"))
        out.append(dots(label, x + 20, y + 66, 2.6, 0.95, "label"))


def stats_svg(s):
    days, langs, stars = s["days"], s["langs"], s["stars"]
    SW, M = 1200, 48
    total = sum(c for _, c, _ in days)
    current, longest = streaks(days)
    best = max(c for _, c, _ in days)
    out = []

    tile_row(out, [(f"{total}", "CONTRIBUTIONS"), (f"{s['commits']}", "COMMITS"),
                   (f"{s['prs']}", "PULL REQUESTS"), (f"{len(stars)}", "STARS")], 36, SW, M)
    tile_row(out, [(f"{current}", "CURRENT STREAK"), (f"{longest}", "LONGEST STREAK"),
                   (f"{best}", "BUSIEST DAY"), (f"{sum(1 for _, c, _ in days if c)}", "ACTIVE DAYS")], 148, SW, M)

    # Contribution calendar: one dot per day, weeks as columns, Sunday on top.
    p, r = 19.8, 6.3
    first = days[0][0]
    lead = (first.weekday() + 1) % 7  # GitHub weeks start on Sunday
    weeks = (len(days) + lead + 6) // 7
    gx = (SW - weeks * p) / 2
    gy = 330
    grid, months, seen = [], [], set()
    alpha = {0: 0, 1: 0.32, 2: 0.55, 3: 0.78, 4: 1}
    for i, (d, c, lvl) in enumerate(days):
        k = i + lead
        col, row = k // 7, k % 7
        cx, cy = gx + (col + 0.5) * p, gy + (row + 0.5) * p
        grid.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{OFF}"/>')
        if lvl:
            grid.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{LIT}" opacity="{alpha[lvl]}"/>')
        if d.day <= 7 and row == 0 and (d.year, d.month) not in seen and col < weeks - 2:
            seen.add((d.year, d.month))
            months.append(dots(d.strftime("%b").upper(), gx + col * p + 4, gy - 24, 2.4, 0.88, "label"))
    tx, ty = gx + ((len(days) - 1 + lead) // 7 + 0.5) * p, gy + ((len(days) - 1 + lead) % 7 + 0.5) * p
    out.append(dots("LAST 12 MONTHS", M, gy - 58, 2.6, 0.95, "label"))
    out += months
    out.append("<g>" + "".join(grid) + "</g>")
    out.append(f'<rect class="scan" x="{gx - 120}" y="{gy - 6}" width="120" height="{7 * p + 12}" fill="url(#scang)" mask="url(#gridmask)"/>')
    out.append(f'<circle class="today" cx="{tx:.1f}" cy="{ty:.1f}" r="{r + 3}" fill="none" stroke="{LIT}" stroke-width="1.4"/>')
    mask = '<mask id="gridmask" maskUnits="userSpaceOnUse">' + "".join(
        g.replace(f'fill="{OFF}"', 'fill="#fff"') for g in grid if f'fill="{OFF}"' in g
    ) + "</mask>"

    # Stars timeline: cumulative stars per week, on the same columns as the calendar.
    sy = gy + 7 * p + 70
    rows = 12
    before = sum(1 for d in stars if d < first)
    cum, per_col = before, []
    for col in range(weeks):
        end = first + dt.timedelta(days=col * 7 - lead + 6)
        cum = before + sum(1 for d in stars if first <= d <= end)
        per_col.append(cum)
    unit = max(1, -(-max(per_col + [1]) // rows))  # stars per dot, rounded up
    out.append(dots(f"STARS · {len(stars)}" + (f" · 1 DOT = {unit}" if unit > 1 else ""), M, sy - 30, 2.6, 0.95, "label"))
    sp = 13
    for col, cum in enumerate(per_col):
        cx = gx + (col + 0.5) * p
        lit = -(-cum // unit)
        new = col > 0 and per_col[col] > per_col[col - 1]
        for k in range(rows):
            cy = sy + (rows - k - 0.5) * sp
            if k < lit:
                cls = ' class="new"' if new and k == lit - 1 else ""
                out.append(f'<circle{cls} cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="{LIT}" opacity=".9"/>')
            else:
                out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="{OFF}"/>')

    # Top languages: a single dot bar split by share, with a legend.
    ly = sy + rows * sp + 50
    out.append(dots("TOP LANGUAGES · BY COMMITS", M, ly, 2.6, 0.95, "label"))
    bp = 9.6
    nb = int((SW - 2 * M) / bp)
    shades = [1, 0.72, 0.5, 0.34, 0.22]
    counts = [max(1, round(share * nb)) for _, share in langs]
    counts[0] += nb - sum(counts)
    k = 0
    for cnt, a in zip(counts, shades):
        for _ in range(cnt):
            out.append(f'<circle cx="{M + (k + 0.5) * bp:.1f}" cy="{ly + 34:.1f}" r="3.4" fill="{LIT}" opacity="{a}"/>')
            k += 1
    lx = M
    for (name, share), a in zip(langs, shades):
        pct = f"{share * 100:.0f}%" if share >= 0.01 else f"{share * 100:.1f}%"
        label = f"{led_name(name)} {pct}"
        out.append(f'<circle cx="{lx + 5}" cy="{ly + 73:.1f}" r="4.5" fill="{LIT}" opacity="{a}"/>')
        out.append(dots(label, lx + 18, ly + 66, 2.6, 0.95, "big"))
        lx += 18 + text_w(label, 2.6) + 34
    SH = ly + 110

    summary = (f"{total} contributions in the last year, {s['commits']} commits, {s['prs']} pull requests, "
               f"{len(stars)} stars. Current streak {current} days, longest {longest}. Top languages: "
               + ", ".join(f"{n} {v * 100:.0f}%" for n, v in langs) + ".")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SW} {SH:.0f}" width="{SW}" height="{SH:.0f}" role="img" aria-label="{summary}">
<style>
  .big circle {{ fill:{LIT}; opacity:.95 }}
  .label circle {{ fill:{LIT}; opacity:.5 }}
  .scan {{ animation: scan 9s ease-in-out infinite }}
  .today {{ transform-origin:{tx:.1f}px {ty:.1f}px; animation: today 2.4s ease-in-out infinite }}
  .new {{ animation: twinkle 2.4s ease-in-out infinite }}
  @keyframes scan {{ 0% {{ transform:translateX(0) }} 45%,100% {{ transform:translateX({weeks * p + 140:.0f}px) }} }}
  @keyframes today {{ 0%,100% {{ opacity:.9; transform:scale(1) }} 50% {{ opacity:.2; transform:scale(1.18) }} }}
  @keyframes twinkle {{ 0%,100% {{ opacity:.9 }} 50% {{ opacity:.35 }} }}
  @media (prefers-reduced-motion: reduce) {{ * {{ animation:none !important }} .scan {{ display:none }} }}
</style>
<defs>
  <linearGradient id="scang"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".28"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  {mask}
</defs>
<rect width="{SW}" height="{SH:.0f}" rx="14" fill="#000"/>
<rect x=".5" y=".5" width="{SW - 1}" height="{SH - 1:.0f}" rx="14" fill="none" stroke="#ffffff14"/>
{"".join(out)}
</svg>
'''


# ---------------------------------------------------------------- readme

# Repos shown under "Things I've made". Description, language and stars are read live.
PROJECTS = [f"{USER}/Voimathor", "Nori-Oppi/Norilight", "Nori-Oppi/Norishine"]

# GitHub only plays videos uploaded through its own editor. Drag the film into the
# README editor on github.com and paste the github.com/user-attachments/... URL here.
PIETERBUREN_VIDEO = "https://github.com/user-attachments/assets/47729d8f-a83a-47ad-82c5-0e39eb6a8f97"


def project_lines(projects):
    out = []
    for r in projects:
        meta = [f"`{r['language']}`"] if r["language"] else []
        if r["stargazers_count"]:
            n = r["stargazers_count"]
            meta.append(f"{n} star{'s' if n != 1 else ''}")
        head = f"**[{r['name']}]({r['html_url']})**" + "".join(f" · {m}" for m in meta)
        out.append(f"{head}<br>\n{(r['description'] or '').strip()}")
    return "\n\n".join(out)


def readme(projects):
    left_pct = round(SPLIT / W * 100)
    # One line, no whitespace between the images, or GitHub leaves a gap at the seam.
    banner = (
        f'<img src="assets/banner-left.svg" width="{left_pct}%" alt="Alice Vanderhoeven, pronounced /aːˈlis vɑndərˈɦufən/">'
        f'<a href="{SITE}"><img src="assets/banner-eclipse.svg" width="{100 - left_pct}%" alt="The eclipse. Click to open it on alicevh.systems"></a>'
    )
    video = f"\n{PIETERBUREN_VIDEO}\n" if PIETERBUREN_VIDEO else ""
    return f'''<p>{banner}</p>

<a href="{SITE}"><img src="assets/btn-site.svg" height="28" alt="alicevh.systems"></a>

<img src="assets/stats.svg" width="100%" alt="Contribution stats">

### Things I've made

{project_lines(projects)}

Most of my work is private, so this list is short.
{video}'''


def main():
    s = gather()
    led_lines = ["I ♥ SEALS", " · ".join(led_name(n) for n, _ in s["langs"][:3])]

    assets = OUT / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "banner-left.svg").write_text(slice_svg(led_lines, 0, SPLIT, "Alice Vanderhoeven", True))
    (assets / "banner-eclipse.svg").write_text(slice_svg(led_lines, SPLIT, W, "The eclipse", False))
    (assets / "btn-site.svg").write_text(button("ALICEVH.SYSTEMS"))
    (assets / "stats.svg").write_text(stats_svg(s))
    (OUT / "README.md").write_text(readme(s["projects"]))
    days = s["days"]
    print(f"{sum(c for _, c, _ in days)} contributions, {s['commits']} commits, {s['prs']} PRs, "
          f"{len(s['stars'])} stars, streaks {streaks(days)}, token={'yes' if TOKEN else 'no'}")
    print("langs", [(n, round(v * 100, 1)) for n, v in s["langs"]], "led", led_lines)


if __name__ == "__main__":
    main()
