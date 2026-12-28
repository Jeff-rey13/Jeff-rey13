#!/usr/bin/env python3
"""Draws the profile page from profile.txt.

python render.py            fetch fresh numbers from GitHub, then draw
python render.py --cached   redraw with the saved numbers

Standard library only. Fetching needs GITHUB_TOKEN in the environment.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
OUT = HERE / "panels"
FONT = json.loads((HERE / "glyphs.json").read_text())

W = 1200
BG, PANEL, LINE = "#0a0e14", "#111822", "#223041"
GREEN, CYAN, GOLD, PINK = "#00ff41", "#4fe3ff", "#ffd23f", "#ff4fd8"
TEXT, DIM, WHITE = "#c9d5e1", "#8595a6", "#ffffff"

QUERY = """query($login:String!){user(login:$login){
  pullRequests{totalCount}
  repositories(first:100,ownerAffiliations:OWNER,privacy:PUBLIC,isFork:false){
    totalCount nodes{name languages(first:20){edges{size node{name}}}}}
  contributionsCollection{contributionCalendar{totalContributions
    weeks{contributionDays{date contributionCount}}}}}}"""


# ---------------------------------------------------------------- profile.txt

PLAIN = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                       "\u2026": "...", "\u00a0": " "})  # not in the bundled fonts


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "item"


def read_profile(path):
    """Read profile.txt: [sections], "key: value" lines, blank lines between blocks, # for notes."""
    sections, current = {}, None
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").translate(PLAIN).splitlines(), 1):
        line = raw.strip()
        if line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1].strip().lower(), [])
        elif current is not None:
            current.append((number, line))
        elif line:
            raise SystemExit(f"profile.txt line {number}: put this line under a [section].")

    def pairs(name):
        out = []
        for number, line in sections.get(name, []):
            if line:
                key, colon, value = line.partition(":")
                if not colon:
                    raise SystemExit(f'profile.txt line {number}: expected "name: text" but found "{line}".')
                out.append((key.strip(), value.strip()))
        return out

    def blocks(name):
        out, block = [], {}
        for number, line in sections.get(name, []) + [(0, "")]:
            if not line:
                if block:
                    out.append(block)
                block = {}
                continue
            key, colon, value = line.partition(":")
            if not colon:
                raise SystemExit(f'profile.txt line {number}: expected "name: text" but found "{line}".')
            block[key.strip().lower()] = value.strip()
        for block in out:
            if not block.get("name"):
                raise SystemExit(f"profile.txt: every entry in [{name}] needs a name line.")
            block["file"] = slug(block["name"])
        return out

    def listed(text):
        return [part.strip() for part in text.split(",") if part.strip()]

    header, stats = dict(pairs("header")), dict(pairs("stats"))
    about = [" ".join(text.split()) for text in
             "\n".join(line for _, line in sections.get("about", [])).split("\n\n") if text.strip()]
    contact = []
    for label, link in pairs("contact"):
        link = f"mailto:{link}" if "@" in link and "/" not in link and not link.startswith("mailto:") else link
        contact.append({"label": label, "link": link, "file": slug(label)})
    return {
        "name": header.get("name", ""), "title": header.get("title", ""), "tagline": header.get("tagline", ""),
        "about": about, "contact": contact,
        "skills": [(name, listed(items)) for name, items in pairs("skills")],
        "projects": blocks("projects"), "side_quests": blocks("more projects"),
        "quests": [(state.upper(), goal) for state, goal in pairs("quests")],
        "footer": dict(pairs("footer")).get("text", ""),
        "username": stats.get("username", ""), "project_repos": listed(stats.get("repos", "")),
    }


# ---------------------------------------------------------------- data

def call(url, token, body=None):
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body else None)
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("User-Agent", "profile-readme")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


PAPERWORK = re.compile(r"readme|licen[cs]e|^(docs|chore)\b", re.I)  # kept out of the commit log


def fetch(login, token, shown):
    reply = call("https://api.github.com/graphql", token, {"query": QUERY, "variables": {"login": login}})
    if reply.get("errors") or not (reply.get("data") or {}).get("user"):
        raise SystemExit(f"GitHub did not return the profile: {reply.get('errors')}")
    user = reply["data"]["user"]
    search = urllib.parse.urlencode(
        {"q": f"author:{login}", "sort": "author-date", "order": "desc", "per_page": 100})
    commits = call(f"https://api.github.com/search/commits?{search}", token)
    shown = {name.lower() for name in shown}  # only these projects appear by name or language
    log, seen = [], set()
    for item in commits["items"]:  # newest code commit of each project
        repo = item["repository"]
        if repo["name"].lower() not in shown - seen or repo.get("private") or len(item.get("parents", [])) > 1:
            continue
        if PAPERWORK.search(item["commit"]["message"].split("\n")[0]):
            continue
        seen.add(repo["name"].lower())
        log.append([item["commit"]["author"]["date"][:10], repo["name"], item["commit"]["message"].split("\n")[0]])
    calendar = user["contributionsCollection"]["contributionCalendar"]
    languages = Counter()
    for repo in user["repositories"]["nodes"]:
        if repo["name"].lower() in shown:
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                languages["Python" if name == "Jupyter Notebook" else name] += edge["size"]
    return {
        "commits": commits["total_count"],
        "pull_requests": user["pullRequests"]["totalCount"],
        "repositories": user["repositories"]["totalCount"],
        "contributions": calendar["totalContributions"],
        "languages": dict(languages.most_common()),
        "days": {d["date"]: d["contributionCount"] for w in calendar["weeks"] for d in w["contributionDays"]},
        "log": log[:4],
    }


# ---------------------------------------------------------------- pixel art

COLORS = {"g": GREEN, "c": CYAN, "y": GOLD, "p": PINK, "w": WHITE, "d": "#46586b", "k": "#05080c",
          "s": "#f0b88a", "h": "#3a2418", "b": "#2d6cdf", "r": "#ff5a4f", "n": "#1f9d4d"}

RUN_TOP = """
....hhhhh.....
...hhhhhhh....
..chhsssss....
..chsskssk....
..ccssssss....
...cssssss....
....nnnnn.....
...ngggggn....
..nngggggnn...
..sngggggns...
....ggggg....."""
RUN_A = RUN_TOP + """
....bbbbbb....
...bbb..bbb...
..bbb....bb...
.ww......www.."""
RUN_B = RUN_TOP + """
....bbbbb.....
.....bbbb.....
.....bbb......
.....wwww....."""
BUG = """
.........p..p
..ppppp...pp.
.pprpppp.pppp
pppppprpppkpp
pprpppppppppp
.ppppprppppp.
..d..d..d....
.d..d..d....."""
COIN = """
..yyyy..
.yywwyy.
yywyyyyy
yywyyyyy
yywyyyyy
yywyyyyy
.yyyyyy.
..yyyy.."""
ICONS = {
    "book": """
............
.wwwww.wwww.
.wdddw.wddw.
.wwwwwwwwww.
.wdddwwdddw.
.wwwwwwwwww.
.wdggwwdddw.
.wwwwwwwwww.
.wdddwwdggw.
.wwwwwwwwww.
.cccccccccc.
............""",
    "shield": """
............
.cccccccccc.
.cbbbbbbbbc.
.cbbbbbbgbc.
.cbbbbbggbc.
.cbgbbggbbc.
.cbggggbbbc.
.ccbggbbbcc.
..cbbbbbbc..
..ccbbbbcc..
....cccc....
............""",
    "plane": """
.....ww.....
.....ww.....
....wccw....
....wwww....
..wwwwwwww..
.wwwwwwwwww.
wwdwwwwwwdww
....wwww....
.....ww.....
....wwww....
...wwrrww...
............""",
    "ship": """
......r.....
......rr....
......w.....
...wwwwww...
...wcwcww...
...wwwwww...
rrrrrrrrrrrr
.rrrrrrrrrr.
..rrrrrrrr..
bcbbcbbcbbcb
cbbcbbcbbcbb
............""",
    "eye": """
............
............
...wwwwww...
.wwwccccwww.
wwwcckkccwww
wwwckkwkcwww
wwwckkkkcwww
wwwcckkccwww
.wwwccccwww.
...wwwwww...
............
............""",
    "clock": """
...yyyyyy...
..ywwwwwwy..
.ywwwkwwwwy.
ywwwwkwwwwwy
ywwwwkwwwwwy
ywwwwkwwwwwy
ywwwwkkkkwwy
ywwwwwwwwwwy
ywwwwwwwwwwy
.ywwwwwwwwy.
..ywwwwwwy..
...yyyyyy...""",
    "pin": """
...rrrrrr...
..rrrrrrrr..
.rrrwwwwrrr.
.rrwwwwwwrr.
.rrwwwwwwrr.
.rrrwwwwrrr.
..rrrrrrrr..
...rrrrrr...
....rrrr....
.....rr.....
..dddrrddd..
............""",
}


def sprite(art, x, y, size, extra=""):
    """Turn rows of letters into rectangles, joining neighbours of one colour."""
    out = [f'<g transform="translate({x} {y})" shape-rendering="crispEdges" {extra}>']
    for row, line in enumerate(art.strip("\n").split("\n")):
        col = 0
        while col < len(line):
            run = 1
            while col + run < len(line) and line[col + run] == line[col]:
                run += 1
            if line[col] != ".":
                out.append(f'<rect x="{col * size}" y="{row * size}" width="{run * size}" height="{size}" '
                           f'fill="{COLORS[line[col]]}"/>')
            col += run
    return "".join(out) + "</g>"


# ---------------------------------------------------------------- canvas

PAGE = []  # panels in page order: file, description, link, width


class Panel:
    """One slice of the terminal. Slices stack with no gap, so all share one background."""

    def __init__(self, height, width=W, left=True, right=True):
        self.width, self.height, self.used, self.css = width, height, {}, ""
        self.body = [f'<rect width="{width}" height="{height}" fill="{BG}"/>',
                     f'<rect width="{width}" height="{height}" fill="url(#dots)"/>']
        self.edges = (f'<rect width="4" height="{height}" fill="{LINE}"/>' if left else "") + (
            f'<rect x="{width - 4}" width="4" height="{height}" fill="{LINE}"/>' if right else "")

    def add(self, markup):
        self.body.append(markup)

    def rect(self, x, y, w, h, fill, radius=0, extra=""):
        self.add(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{radius}" fill="{fill}" {extra}/>')

    def measure(self, text, font, size):
        glyphs = FONT[font]["g"]
        return sum(glyphs.get(c, glyphs["?"])[0] for c in str(text)) * size / FONT[font]["upm"]

    def text(self, value, x, y, size, fill=TEXT, font="r", anchor="start", limit=None, extra=""):
        value = str(value)
        while limit and size > 12 and self.measure(value, font, size) > limit:
            size -= 1
        width = self.measure(value, font, size)
        x -= {"start": 0, "middle": width / 2, "end": width}[anchor]
        scale, glyphs = size / FONT[font]["upm"], FONT[font]["g"]
        out = [f'<g fill="{fill}" {extra}>']
        for char in value:
            advance, path = glyphs.get(char, glyphs["?"])
            if path:
                key = f"{font}{ord(char)}"
                self.used[key] = path
                out.append(f'<use href="#{key}" transform="translate({x:.1f} {y:g}) scale({scale:.4f} {-scale:.4f})"/>')
            x += advance * scale
        self.add("".join(out) + "</g>")
        return x

    def wrap(self, value, size, width, font="r"):
        lines = [""]
        for word in value.split():
            trial = (lines[-1] + " " + word).strip()
            if self.measure(trial, font, size) <= width:
                lines[-1] = trial
            else:
                lines.append(word)
        return lines

    def prompt(self, command, y=62):
        x = self.text("jeffrey@github", 48, y, 34, GREEN, "b")
        x = self.text(":", x, y, 34, DIM, "b")
        x = self.text("~", x, y, 34, CYAN, "b")
        x = self.text("$ ", x, y, 34, DIM, "b")
        self.text(command, x, y, 34, WHITE, "b", limit=W - 48 - x)

    def card(self, x, y, w, h, edge=LINE):
        self.rect(x, y, w, h, PANEL, 6, f'stroke="{edge}" stroke-width="2"')

    def save(self, name, label, link=None, width="100%"):
        PAGE.append((name, label, link, width))
        glyphs = "".join(f'<path id="{k}" d="{d}"/>' for k, d in sorted(self.used.items()))
        still = "@media(prefers-reduced-motion:reduce){*{animation:none!important}}" if self.css else ""
        (OUT / f"{name}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" role="img" '
            f'aria-label="{escape(label, {chr(34): "&quot;"})}"><title>{escape(label)}</title>'
            f'<style>{self.css}{still}</style><defs><pattern id="dots" width="20" height="20" '
            f'patternUnits="userSpaceOnUse"><rect x="9" y="9" width="2" height="2" fill="#16202c"/></pattern>'
            f'{glyphs}</defs>{"".join(self.body)}{self.edges}</svg>\n')


# ---------------------------------------------------------------- sections

def draw_header(me, stats):
    p = Panel(700)
    p.css = (
        ".sky{animation:sky 60s linear infinite}@keyframes sky{to{transform:translateX(-1200px)}}"
        ".ground{animation:ground 3.6s linear infinite}@keyframes ground{to{transform:translateX(-1200px)}}"
        ".bug{animation:bug 3.6s linear infinite}@keyframes bug{from{transform:translateX(1240px)}to{transform:translateX(-160px)}}"
        ".jump{animation:jump 3.6s infinite}"
        "@keyframes jump{0%,56%,88%,100%{transform:translateY(0);animation-timing-function:cubic-bezier(.2,.7,.4,1)}"
        "72%{transform:translateY(-62px);animation-timing-function:cubic-bezier(.6,0,.8,.3)}}"
        ".a{animation:step .3s steps(1) infinite}.b{animation:step .3s steps(1) -.15s infinite}"
        "@keyframes step{0%{opacity:1}50%,100%{opacity:0}}"
        ".coin{transform-box:fill-box;transform-origin:center;animation:coin 1.2s ease-in-out infinite}"
        "@keyframes coin{50%{transform:scaleX(.15)}}"
        ".cur{animation:cur 1.1s steps(1) infinite}@keyframes cur{50%{opacity:0}}"
        ".star{animation:star 4s ease-in-out infinite}@keyframes star{50%{opacity:.15}}")
    # title bar and scores
    p.rect(0, 0, W, 56, PANEL)
    p.rect(0, 54, W, 2, LINE)
    p.text(f"{me['username'].lower()}@github: ~", W / 2, 37, 24, DIM, "r", "middle")
    for x, anchor, name, value in ((48, "start", "SCORE", f"{stats['contributions']:06}"),
                                   (W / 2, "middle", "COMMITS", stats["commits"]),
                                   (W - 48, "end", "PROJECTS", len(me["projects"]) + len(me["side_quests"]))):
        p.text(name, x, 98, 18, DIM, "p", anchor)
        p.text(value, x, 130, 24, GOLD, "p", anchor)
    seed = 13
    for i in range(46):  # small repeatable star field
        seed = (seed * 1103515245 + 12345) % 2147483648
        x, y = seed % 1160 + 20, (seed >> 9) % 300 + 150
        p.rect(x, y, 4, 4, "#33475c", 0, f'class="star" style="animation-delay:-{i % 9 * .45:.2f}s"')
    # name
    size = min(132, int(1080 / max(1, len(me["name"]))))
    top = 318
    p.text(me["name"], W / 2 + 8, top + 8, size, "#0b5e24", "p", "middle")
    p.text(me["name"], W / 2, top, size, GREEN, "p", "middle")
    end = p.text(me["title"], W / 2, 390, 38, WHITE, "b", "middle", limit=1080)
    p.rect(end + 10, 360, 18, 36, GREEN, 0, 'class="cur"')
    p.text(me["tagline"], W / 2, 438, 29, TEXT, "r", "middle", limit=1080)
    # skyline
    towers = [(0, 90, 70), (90, 60, 110), (150, 110, 50), (280, 80, 130), (360, 60, 80), (450, 120, 60),
              (590, 70, 120), (660, 90, 90), (780, 60, 140), (850, 120, 70), (990, 70, 110), (1070, 100, 60)]
    p.add('<g class="sky">')
    for shift in (0, 1200):
        for x, w, h in towers:
            p.rect(x + shift, 624 - h, w, h, "#121c28")
            for row in range(h // 26):
                for col in range(w // 26):
                    if (row * 3 + col * 5 + x) % 4 == 0:
                        p.rect(x + shift + 10 + col * 24, 634 - h + row * 24, 8, 8, "#2a3d52")
    p.add("</g>")
    # ground
    p.rect(0, 624, W, 76, "#0f1721")
    p.rect(0, 624, W, 6, GREEN)
    p.add('<g class="ground">')
    for i in range(40):
        p.rect(i * 60, 640, 54, 22, "#1a2634")
        p.rect(i * 60 - 30, 668, 54, 22, "#1a2634")
    p.add("</g>")
    for x in (520, 640, 760):
        coin = sprite(COIN, 0, 0, 5, f'class="coin" style="animation-delay:-{x % 7 * .15:.2f}s"').replace(
            'transform="translate(0 0)" ', "")  # the spin needs a wrapper of its own
        p.add(f'<g transform="translate({x} 520)">{coin}</g>')
    p.add(f'<g class="bug">{sprite(BUG, 0, 576, 6)}</g>')
    p.add(f'<g class="jump"><g class="a">{sprite(RUN_A, 210, 519, 7)}</g><g class="b">{sprite(RUN_B, 210, 519, 7)}</g></g>')
    p.save("01-header", f"{me['name'].title()}. {me['title']}. {me['tagline']} A pixel developer runs and jumps over bugs.")


def draw_about(me):
    probe = Panel(10)
    lines = []
    for paragraph in me["about"]:
        lines += probe.wrap(paragraph, 31, 1090) + [None]
    p = Panel(118 + sum(20 if line is None else 46 for line in lines))
    p.prompt("cat about.txt")
    y = 124
    for line in lines:
        if line:
            p.text(line, 48, y, 31)
        y += 46 if line else 20
    p.save("02-about", " ".join(me["about"]))


def draw_contact(me):
    count = len(me["contact"])
    width = W // count
    for i, item in enumerate(me["contact"]):
        p = Panel(130, width, i == 0, i == count - 1)
        x0 = 48 if i == 0 else 12
        x1 = width - (48 if i == count - 1 else 12)
        p.card(x0, 20, x1 - x0, 84, CYAN)
        p.text(item["label"], (x0 + x1) / 2, 74, 32, CYAN, "b", "middle")
        p.save(f"03-{item['file']}", f"Contact: {item['label']}", item["link"], f"{int(10000 / count) / 100:g}%")


def draw_skills(me):
    size, gap, left, right = 28, 14, 236, W - 48
    probe, rows = Panel(10), []
    for name, items in me["skills"]:
        lines, x = [[]], left
        for item in items:
            w = probe.measure(item, "r", size) + 32
            if x + w > right:
                lines.append([])
                x = left
            lines[-1].append((item, x, w))
            x += w + gap
        rows.append((name, lines))
    p = Panel(124 + sum(len(lines) * 62 + 14 for _, lines in rows))
    p.prompt("cat inventory.txt")
    y = 100
    for name, lines in rows:
        p.text(name, 48, y + 36, 29, GREEN, "b")
        for line in lines:
            for item, x, w in line:
                p.card(x, y, w, 50)
                p.text(item, x + 16, y + 35, size)
            y += 62
        y += 14
    p.save("04-skills", "Skills. " + " ".join(f"{name}: {', '.join(items)}." for name, items in me["skills"]))


def draw_stats(me, stats):
    p = Panel(1070)
    p.prompt(f"./stats --player={me['username'].lower()}")
    months = Counter()
    for day, count in stats["days"].items():
        months[day[:7]] += count
    tiles = [("COMMITS", stats["commits"]), ("PULL REQUESTS", stats["pull_requests"]),
             ("PUBLIC REPOS", stats["repositories"]), ("CONTRIBUTIONS", stats["contributions"]),
             ("BEST MONTH", max(months.values())), ("BEST DAY", max(stats["days"].values()))]
    for i, (name, value) in enumerate(tiles):
        x, y = 48 + i % 3 * 374, 100 + i // 3 * 148
        p.card(x, y, 356, 130)
        p.text(value, x + 24, y + 68, 44, GOLD, "p", limit=308)
        p.text(name.capitalize(), x + 24, y + 108, 27, DIM)

    # the last 26 weeks, with a snake that eats them
    last = dt.date.fromisoformat(max(stats["days"]))
    sunday = last - dt.timedelta(days=(last.weekday() + 1) % 7 + 25 * 7)
    days = [day for day in sorted(stats["days"]) if day >= sunday.isoformat()]
    busiest = max(stats["days"].values()) or 1
    shades = ["#0b6b2b", "#0fa53e", "#1fdc58", "#9dff6b"]
    wide, tall, x0, y0, loop, weeks = 41.6, 20.4, 60, 478, 16.0, 26
    p.card(48, 412, 1104, 256)
    p.text(f"{sum(stats['days'][day] for day in days)} contributions in the past 6 months", 60, 452, 27)
    points, reached, travelled = [], {}, 0
    for week in range(weeks):
        for weekday in (range(7) if week % 2 == 0 else range(6, -1, -1)):
            x, y = x0 + week * wide + 18.5, y0 + weekday * tall + 8
            if points:
                travelled += abs(x - points[-1][0]) + abs(y - points[-1][1])
            points.append((x, y))
            reached[(week, weekday)] = travelled
    p.css = (f".c{{animation:eat {loop}s linear infinite}}"
             "@keyframes eat{0%{opacity:1}.4%,6%{opacity:0}9%,100%{opacity:1}}"
             f".s{{offset-rotate:0deg;animation:go {loop}s linear infinite;offset-path:path('"
             + "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points) + f"H{points[-1][0] + 170:.1f}')}}"
             "@keyframes go{from{offset-distance:0%}90%,to{offset-distance:100%}}")
    p.add('<clipPath id="grid"><rect x="50" y="414" width="1100" height="252"/></clipPath>')
    for day in days:
        date = dt.date.fromisoformat(day)
        week, weekday = divmod((date - sunday).days, 7)
        x, y, count = x0 + week * wide, y0 + weekday * tall, stats["days"][day]
        p.rect(x, y, 37, 16, "#1a2533", 3)
        if count:
            shade = shades[min(3, int(4 * (count / busiest) ** 0.5))]
            eaten = reached[(week, weekday)] / (travelled + 170) * .9 * loop
            p.rect(x, y, 37, 16, shade, 3, f'class="c" style="animation-delay:{eaten - loop:.2f}s"')
        if weekday == 0 and date.day <= 7:
            p.text(date.strftime("%b"), x, 650, 24, DIM)
    p.add('<g clip-path="url(#grid)">')
    for i in range(6):
        size = 18 - i
        p.add(f'<rect class="s" x="{-size / 2}" y="{-size / 2}" width="{size}" height="{size}" rx="4" '
              f'fill="{PINK}" fill-opacity="{1 - i * .12:.2f}" style="animation-delay:{i * .065 - loop:.3f}s"/>')
    p.add("</g>")

    # languages
    p.card(48, 688, 542, 336)
    p.text("Most used languages", 72, 734, 28, WHITE, "b")
    total = sum(stats["languages"].values()) or 1
    rows = [(name, 100 * size / total) for name, size in Counter(stats["languages"]).most_common(5)]
    for i, (name, share) in enumerate(rows):
        y = 784 + i * 47
        p.text(name, 72, y, 28, limit=190)
        for block in range(max(1, round(share / rows[0][1] * 7))):
            p.rect(276 + block * 30, y - 21, 24, 24, GREEN)
        p.text(f"{share:.0f}%" if share >= 1 else "<1%", 566, y, 28, GOLD, "b", "end")

    # recent months
    p.card(610, 688, 542, 336)
    p.text("Contributions by month", 634, 734, 28, WHITE, "b")
    index = last.year * 12 + last.month - 1
    recent = [f"{(index - back) // 12}-{(index - back) % 12 + 1:02}" for back in range(5, -1, -1)]
    while len(recent) > 3 and not months[recent[0]]:  # start at the first active month
        recent.pop(0)
    peak, slot = max(months[m] for m in recent) or 1, 498 / len(recent)
    for i, month in enumerate(recent):
        x, blocks = 638 + i * slot, -(-months[month] * 9 // peak)
        middle = x + (slot - 17) / 2
        for block in range(blocks):
            p.rect(x, 962 - block * 18, slot - 17, 14, GOLD if months[month] == peak else GREEN)
        if not blocks:
            p.rect(x, 972, slot - 17, 4, LINE)
        p.text(months[month], middle, 952 - blocks * 18 + (8 if blocks else 14), 24, WHITE, "b", "middle")
        p.text(dt.date.fromisoformat(month + "-01").strftime("%b"), middle, 1006, 24, DIM, "r", "middle")
    updated = dt.date.fromisoformat(stats["updated"]).strftime("%d %b %Y").lstrip("0")
    p.text(f"Updated {updated} from GitHub", W - 48, 1052, 23, DIM, "r", "end")
    label = ", ".join(f"{name.lower()}: {value}" for name, value in tiles)
    p.save("05-stats", f"GitHub stats. {label}. A snake eats the contribution graph.",
           f"https://github.com/{me['username']}?tab=overview")


def draw_heading(name, command, label):
    p = Panel(90)
    p.prompt(command)
    p.save(name, label)


def draw_projects(me):
    draw_heading("06-projects", "ls ./projects", "Projects")
    for i, item in enumerate(me["projects"]):
        right = i % 2
        p = Panel(400, 600, not right, bool(right))
        x = 12 if right else 48
        score, result, about, tech = (item.get(key, "") for key in ("score", "result", "about", "tech"))
        p.card(x, 8, 540, 376)
        p.rect(x + 24, 32, 100, 100, BG, 6)
        p.add(sprite(ICONS.get(item.get("icon", "").lower(), ICONS["book"]), x + 26, 34, 8))
        p.text(f"LEVEL {i + 1:02}", x + 146, 58, 17, DIM, "p")
        p.text(item["name"].upper(), x + 146, 94, 28, WHITE, "p", limit=372)
        p.text(score, x + 146, 130, 27, GREEN, "b", limit=372)
        p.text(result, x + 24, 176, 26, GREEN, limit=492)
        size = 27
        while size > 16 and len(p.wrap(about, size, 496)) * size > 81:
            size -= 1
        for row, line in enumerate(p.wrap(about, size, 496)):
            p.text(line, x + 24, 222 + row * (37 if size > 23 else round(size * 1.37)), size)
        p.text(tech, x + 24, 364, 25, CYAN, limit=492)
        p.save(f"07-{i + 1}-{item['file']}", f"{item['name'].title()}: {score} {result}. {about} {tech}.",
               item.get("link"), "50%")
    if len(me["projects"]) % 2:  # keep the terminal frame whole beside a lone last card
        Panel(400, 600, False, True).save("07-end", "", None, "50%")


def draw_side_quests(me):
    for item in me["side_quests"]:
        p = Panel(84)
        p.card(48, 4, 1104, 70)
        x = p.text(item["name"], 72, 49, 29, CYAN, "b")
        p.text(item.get("about", ""), max(x + 24, 370), 49, 27, limit=1128 - max(x + 24, 370))
        p.save(f"08-{item['file']}", f"{item['name']}: {item.get('about', '')}.", item.get("link"))


def draw_log(me, stats):
    if not stats["log"]:
        return
    p = Panel(110 + 50 * len(stats["log"]) + 20)
    p.prompt("tail commits.log | grep -v docs")
    spoken = []
    for i, (date, repo, message) in enumerate(stats["log"]):
        y = 122 + i * 50
        name = next((item["name"].title() for item in me["projects"] + me["side_quests"]
                     if f"/{repo.lower()}/" in item.get("link", "").lower() + "/"), repo.strip("-"))
        message = re.sub(r"^(feat|fix|perf|refactor|test|build|ci|style)(\([^)]*\))?!?: *", "", message)
        message = message[:1].upper() + message[1:]
        lines = p.wrap(message, 27, 740)
        short = lines[0] if len(lines) == 1 else lines[0].rstrip(" ,.:;") + "..."
        p.text(dt.date.fromisoformat(date).strftime("%d %b"), 48, y, 27, DIM)
        p.text(name, 166, y, 27, GREEN, "b", limit=190)
        p.text(short, 372, y, 27, limit=780)
        spoken.append(f"{name}: {short}")
    p.save("09-log", "Latest commits. " + ". ".join(spoken) + ".")


def draw_quests(me):
    p = Panel(110 + 58 * len(me["quests"]) + 20)
    p.prompt("cat quests.log")
    colors = {"ACTIVE": GREEN, "NEXT": GOLD, "LOCKED": PINK, "DONE": CYAN}
    for i, (state, goal) in enumerate(me["quests"]):
        y = 126 + i * 58
        color = colors.get(state, TEXT)
        p.rect(48, y - 34, 146, 46, "none", 4, f'stroke="{color}" stroke-width="2"')
        p.text(state, 121, y - 1, 26, color, "b", "middle")
        p.text(goal, 220, y, 30, limit=930)
    p.save("10-quests", "Current goals. " + " ".join(f"{state.title()}: {goal}." for state, goal in me["quests"]))


def draw_footer(me):
    p = Panel(170)
    p.css = ".i{animation:i 1.4s steps(1) infinite}@keyframes i{75%{opacity:.35}}"
    p.rect(0, 24, W, 2, LINE)
    p.text(me["footer"], W / 2, 114, 34, GOLD, "p", "middle", limit=1080, extra='class="i"')
    p.rect(0, 166, W, 4, LINE)
    p.save("11-footer", me["footer"].capitalize() + ".")


def write_readme():
    """Put the panels on the page in order, and remove panels that are no longer used."""
    out = []
    for name, label, link, width in PAGE:
        quoted = escape(label, {'"': "&quot;"})
        image = f'<img align="top" width="{width}" src="panels/{name}.svg" alt="{quoted}">'
        out.append(f'<a href="{escape(link)}">{image}</a>' if link else image)
    (HERE / "README.md").write_text(
        "<!-- Built from profile.txt by render.py -->\n\n<p>\n" + "".join(out) + "\n</p>\n")
    keep = {f"{name}.svg" for name, *_ in PAGE}
    for old in OUT.glob("*.svg"):
        if old.name not in keep:
            old.unlink()


def main():
    me = read_profile(HERE / "profile.txt")
    store = HERE / "stats.json"
    stats = json.loads(store.read_text())
    if "--cached" not in sys.argv:
        try:
            fresh = fetch(me["username"], os.environ["GITHUB_TOKEN"], me["project_repos"])
            fresh["updated"] = dt.datetime.now(dt.timezone.utc).date().isoformat()
            stats = fresh
            store.write_text(json.dumps(stats, indent=1) + "\n")
        except (Exception, SystemExit) as problem:  # still redraw the text if the API is down
            print(f"::warning::Kept the saved GitHub numbers. Reason: {problem!r}")
    OUT.mkdir(exist_ok=True)
    draw_header(me, stats)
    draw_about(me)
    draw_contact(me)
    draw_skills(me)
    draw_stats(me, stats)
    draw_projects(me)
    draw_side_quests(me)
    draw_log(me, stats)
    draw_quests(me)
    draw_footer(me)
    write_readme()


if __name__ == "__main__":
    main()
