"""Generate GitHub profile stat cards that include private and organization repositories.

Only aggregate numbers and language percentages are written to the SVGs:
no repository names, organization names or code ever leave the API.
Requires a token with read access to the repositories (env STATS_TOKEN or GH_TOKEN).
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html import escape

API = "https://api.github.com"
TOKEN = os.environ.get("STATS_TOKEN") or os.environ.get("GH_TOKEN")
OUT = os.environ.get("STATS_OUT", "profile")
EXCLUDED_LANGS = {"Jupyter Notebook", "HTML", "CSS", "SCSS", "Makefile", "Batchfile",
                  "PowerShell", "Shell", "Dockerfile", "CMake", "Procfile", "PLpgSQL", "TeX"}
TOP_N = 8

# GitHub linguist colors for the languages likely to show up
COLORS = {
    "Python": "#3572A5", "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "C": "#555555",
    "C++": "#f34b7d", "Go": "#00ADD8", "Java": "#b07219", "C#": "#178600", "Rust": "#dea584",
    "Kotlin": "#A97BFF", "Swift": "#F05138", "Dart": "#00B4AB", "PHP": "#4F5D95",
    "Vue": "#41b883", "Svelte": "#ff3e00", "Assembly": "#6E4C13", "MATLAB": "#e16737",
    "Arduino": "#bd79d1", "TSQL": "#e38c00", "Lua": "#000080", "R": "#198CE7",
}


def request(path, method="GET", body=None):
    url = path if path.startswith("http") else API + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "profile-stats",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        link = r.headers.get("Link", "")
        payload = r.read()
        return (json.loads(payload) if payload else None), link


def paged(path):
    url = API + path + ("&" if "?" in path else "?") + "per_page=100"
    while url:
        items, link = request(url)
        yield from (items or [])
        url = None
        for part in link.split(","):
            if 'rel="next"' in part:
                url = part[part.index("<") + 1:part.index(">")]


def graphql(query, variables=None):
    data, _ = request("/graphql", "POST", {"query": query, "variables": variables or {}})
    if data.get("errors"):
        raise RuntimeError(data["errors"])
    return data["data"]


def collect():
    login = request("/user")[0]["login"]
    repos = [r for r in paged("/user/repos?affiliation=owner,collaborator,organization_member")
             if not r["fork"]]

    commits = 0
    contributed = 0
    private_contributed = 0
    stars = 0
    lang_bytes = {}
    orgs = set()
    for r in repos:
        if r["owner"]["login"] == login:
            stars += r["stargazers_count"]
        try:
            people = list(paged(f"/repos/{r['full_name']}/contributors"))
        except urllib.error.HTTPError:
            continue  # empty repository or no access to statistics
        mine = sum(p["contributions"] for p in people if (p.get("login") or "").lower() == login.lower())
        if not mine:
            continue
        total = sum(p["contributions"] for p in people) or 1
        commits += mine
        contributed += 1
        private_contributed += r["private"]
        if r["owner"]["login"] != login:
            orgs.add(r["owner"]["login"])
        langs, _ = request(f"/repos/{r['full_name']}/languages")
        share = mine / total
        for name, size in (langs or {}).items():
            if name not in EXCLUDED_LANGS:
                lang_bytes[name] = lang_bytes.get(name, 0) + size * share

    now = datetime.now(timezone.utc)
    cal = graphql("""query($from: DateTime!, $to: DateTime!) { viewer {
        contributionsCollection(from: $from, to: $to) { contributionCalendar { totalContributions } }
        pullRequests { totalCount } } }""",
                  {"from": (now - timedelta(days=365)).isoformat(), "to": now.isoformat()})["viewer"]

    return {
        "commits": commits,
        "contributed": contributed,
        "private": private_contributed,
        "stars": stars,
        "orgs": len(orgs),
        "prs": cal["pullRequests"]["totalCount"],
        "last_year": cal["contributionsCollection"]["contributionCalendar"]["totalContributions"],
        "langs": lang_bytes,
    }


FONT = "font-family=\"'Segoe UI', Ubuntu, 'Helvetica Neue', Sans-Serif\""
BG, TITLE, TEXT, MUTED, ICON = "#0d1117", "#58a6ff", "#c9d1d9", "#8b949e", "#7ee787"


def stats_svg(s):
    rows = [
        ("Total commits", f"{s['commits']:,}"),
        ("Contributions in the last year", f"{s['last_year']:,}"),
        ("Repositories contributed to", f"{s['contributed']} ({s['private']} private)"),
        ("Organizations contributed to", f"{s['orgs']}"),
    ]
    h = 50 + 26 * len(rows) + 14
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="420" height="{h}" viewBox="0 0 420 {h}" {FONT}>',
           f'<rect width="420" height="{h}" rx="6" fill="{BG}"/>',
           f'<text x="25" y="35" font-size="18" font-weight="600" fill="{TITLE}">GitHub Stats (incl. private work)</text>']
    for i, (label, value) in enumerate(rows):
        y = 70 + 26 * i
        out.append(f'<circle cx="31" cy="{y - 5}" r="4" fill="{ICON}"/>')
        out.append(f'<text x="45" y="{y}" font-size="14" fill="{TEXT}">{escape(label)}:</text>')
        out.append(f'<text x="395" y="{y}" font-size="14" font-weight="700" fill="{TEXT}" text-anchor="end">{escape(value)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def langs_svg(lang_bytes):
    total = sum(lang_bytes.values()) or 1
    top = sorted(lang_bytes.items(), key=lambda kv: -kv[1])[:TOP_N]
    shown = sum(v for _, v in top) or 1
    rows = (len(top) + 1) // 2
    h = 50 + 22 + 24 * rows + 10
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="360" height="{h}" viewBox="0 0 360 {h}" {FONT}>',
           f'<rect width="360" height="{h}" rx="6" fill="{BG}"/>',
           f'<text x="25" y="35" font-size="18" font-weight="600" fill="{TITLE}">Most Used Languages</text>',
           '<clipPath id="bar"><rect x="25" y="50" width="310" height="8" rx="4"/></clipPath>',
           '<g clip-path="url(#bar)">']
    x = 25.0
    for name, size in top:
        w = 310 * size / shown
        out.append(f'<rect x="{x:.2f}" y="50" width="{w + 0.5:.2f}" height="8" fill="{COLORS.get(name, "#8b949e")}"/>')
        x += w
    out.append("</g>")
    for i, (name, size) in enumerate(top):
        col, row = i % 2, i // 2
        cx, cy = 25 + col * 160, 85 + row * 24
        out.append(f'<circle cx="{cx + 5}" cy="{cy - 4}" r="5" fill="{COLORS.get(name, "#8b949e")}"/>')
        out.append(f'<text x="{cx + 16}" y="{cy}" font-size="12" fill="{TEXT}">{escape(name)} '
                   f'<tspan fill="{MUTED}">{100 * size / total:.1f}%</tspan></text>')
    out.append("</svg>")
    return "\n".join(out)


def main():
    if not TOKEN:
        print("No STATS_TOKEN set: skipping so the existing cards are kept.")
        return 0
    s = collect()
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "stats.svg"), "w", encoding="utf-8") as f:
        f.write(stats_svg(s))
    with open(os.path.join(OUT, "languages.svg"), "w", encoding="utf-8") as f:
        f.write(langs_svg(s["langs"]))
    print({k: v for k, v in s.items() if k != "langs"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
