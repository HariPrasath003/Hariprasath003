"""Generate the profile's SVGs from public GitHub data using only the standard library."""

import json
import os
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from html import escape
from math import hypot
from pathlib import Path
from textwrap import wrap
from urllib.error import URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree


LOGIN = "HariPrasath003"
API = "https://api.github.com"
BACKGROUND = "#08090B"
CARD = "#101216"
BORDER = "#25282E"
PRIMARY = "#D4D7DC"
SECONDARY = "#999FA9"
ACCENT = "#71958E"
ACTIVITY_OPACITY = (0, .38, .58, .78, 1)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
CALENDAR_QUERY = """
query ProfileCalendar($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount contributionLevel } }
      }
    }
  }
}
"""


def request_json(url, *, token=None, payload=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "GitHub profile graphics"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
    else:
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    body = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(url, data=body, headers=headers), timeout=25) as response:
        return json.load(response), response.headers


def public_repository_stats():
    # These requests are deliberately anonymous, including the per-repository requests.
    account, _ = request_json(f"{API}/users/{LOGIN}")
    page = f"{API}/users/{LOGIN}/repos?type=owner&per_page=100"
    repos = []
    seen = set()
    while page:
        if page in seen:
            raise ValueError("GitHub returned a repeated repository page.")
        seen.add(page)
        batch, headers = request_json(page)
        repos.extend(batch)
        page = next(
            (part.split(">")[0].strip().removeprefix("<")
             for part in headers.get("Link", "").split(",") if 'rel="next"' in part),
            None,
        )
        if page and not page.startswith(f"{API}/users/{LOGIN}/repos?"):
            # GitHub may switch to the canonical numeric user URL when paginating.
            if not page.startswith(f"{API}/user/{account['id']}/repos?"):
                raise ValueError("GitHub returned an unexpected repository pagination URL.")

    if any(repo["private"] or repo["owner"]["login"].casefold() != LOGIN.casefold() for repo in repos):
        raise ValueError("GitHub returned an unexpected repository in the public listing.")
    if len({repo["id"] for repo in repos}) != len(repos):
        raise ValueError("GitHub returned duplicate repositories across pages.")

    originals = [repo for repo in repos if not repo["fork"]]
    languages = Counter()
    for repo in originals:
        name = repo["name"]
        counts, _ = request_json(f"{API}/repos/{LOGIN}/{name}/languages")
        languages.update(counts)
    ranked = sorted(languages, key=lambda language: (-languages[language], language.casefold()))
    return len(repos), sum(repo["stargazers_count"] for repo in originals), account["followers"], ranked[:5]


def public_calendar(today, token):
    start = today - timedelta(days=365)
    end = today - timedelta(days=1)
    variables = {"login": LOGIN, "from": f"{start}T00:00:00Z", "to": f"{end}T23:59:59Z"}
    result, _ = request_json(f"{API}/graphql", token=token, payload={"query": CALENDAR_QUERY, "variables": variables})
    if result.get("errors"):
        raise ValueError("GitHub GraphQL calendar: " + "; ".join(error["message"] for error in result["errors"]))
    collection = result["data"]["user"]["contributionsCollection"]
    if collection["restrictedContributionsCount"]:
        raise ValueError("GitHub reported restricted contributions in the calendar. Public-only counts could not be verified.")

    calendar = collection["contributionCalendar"]
    levels = ("NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE")
    rows = {}
    for week in calendar["weeks"]:
        for day in week["contributionDays"]:
            when = date.fromisoformat(day["date"])
            if start <= when <= end:
                if when in rows:
                    raise ValueError("GitHub returned a duplicate contribution day.")
                rows[when] = (day["contributionCount"], levels.index(day["contributionLevel"]))
    days = sorted(rows.items())
    if len(days) != 365 or any(count < 0 or bool(count) != bool(level) for _, (count, level) in days):
        raise ValueError("GitHub returned an incomplete or invalid contribution calendar.")
    if sum(count for _, (count, _) in days) != calendar["totalContributions"]:
        raise ValueError("The daily contributions did not match GitHub's calendar total.")
    return days


def streaks(days):
    current = longest = 0
    for _, (count, _) in days:
        current = current + 1 if count else 0
        longest = max(longest, current)
    return current, longest


def text(x, y, value, size=13, color=PRIMARY, extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}"{extra}>{escape(str(value))}</text>'


def surface(width, height, title, description, content, css=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-labelledby="title description">
  <title id="title">{escape(title)}</title>
  <desc id="description">{escape(description)}</desc>
  <style>
    text {{ font-family:Inter,'Segoe UI',system-ui,Arial,sans-serif; }}
    .mono {{ font-family:'JetBrains Mono',Consolas,monospace; }}
    {css}
  </style>
  <rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="7.5" fill="{CARD}" stroke="{BORDER}"/>
  {content}
</svg>
'''


def statistics_svg(stats, days, updated, *, narrow=False):
    width = 312 if narrow else 768
    repos, stars, followers, languages = stats
    total = sum(count for _, (count, _) in days)
    current, longest = streaks(days)
    metrics = (
        ("Public repos", repos), ("Stars received", stars), ("Followers", followers),
        ("Contributions", total), ("Current streak", f"{current}d"), ("Longest streak", f"{longest}d"),
    )
    column_width = 96 if narrow else 124
    columns = 3 if narrow else 6
    panels = [
        text(14, 25, "Public snapshot", 15, extra=' font-weight="600"'),
        text(width - 14, 24, f"Updated {updated}", 11, SECONDARY, ' text-anchor="end"'),
        f'<path d="M14 34H{width - 14}" stroke="{BORDER}"/>',
    ]
    separator_y = 121 if narrow else 83
    for column in range(1, columns):
        x = 9 + column_width * column
        panels.append(f'<path d="M{x} 42V{separator_y - 7}" stroke="{BORDER}"/>')
    if narrow:
        panels.append(f'<path d="M14 76H{width - 14}" stroke="{BORDER}"/>')
    for index, (label, value) in enumerate(metrics):
        x = 14 + (index % columns) * column_width
        y = 51 + (index // columns) * 41
        panels.extend([
            text(x, y, label, 12, SECONDARY),
            text(x, y + 19, value, 17, extra=' font-weight="600"'),
        ])
    names = ", ".join(languages)
    period = f"{days[0][0]} to {days[-1][0]}"
    panels.append(f'<path d="M14 {separator_y}H{width - 14}" stroke="{BORDER}"/>')
    panels.append(text(14, separator_y + 19, f"Contributions · {period} UTC", 11.5, PRIMARY))
    panels.append(text(14, separator_y + 36, "Stars and languages exclude forks.", 11.5, SECONDARY))

    height = separator_y + 47
    if names:
        label = "Top languages by detected code bytes"
        lines = wrap(" / ".join(languages), width=43 if narrow else 93, break_long_words=False)
        panels.append(text(14, separator_y + 57, label, 11.5, SECONDARY))
        for index, row in enumerate(lines):
            panels.append(text(14, separator_y + 74 + index * 16, row, 12, ACCENT))
        height = separator_y + 70 + len(lines) * 16
    desc = ", ".join(f"{label}: {value}" for label, value in metrics)
    desc += f". Contribution period: {period} (UTC). Updated {updated} UTC."
    if names:
        desc += f" Top languages by detected code bytes: {names}."
    return surface(width, height, "Public GitHub statistics", desc, "\n  ".join(panels))


def snake_svg(days, *, narrow=False):
    # Use the same routed distance for the visible snake and tile timing at either width.
    width = 312 if narrow else 768
    weeks_per_row = 27 if narrow else 54
    first_x, week_step, day_step = (32, 10, 9) if narrow else (43, 13.2, 11)
    tile_size = 7 if narrow else 9
    row_height = 88
    footer_y = 207 if narrow else 139
    first = days[0][0]
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    weeks = {}
    for when, (_, level) in days:
        week, weekday = divmod((when - sunday).days, 7)
        row, col = divmod(week, weeks_per_row)
        x = first_x + col * week_step
        y = 53 + row * row_height + weekday * day_step
        weeks.setdefault(week, []).append((x, y, when, level))

    route = []
    traveled = 0.0
    tiles, dots, months = [], [], []
    day_labels = []
    displayed_month = None
    month_x = 0

    def add_point(x, y):
        nonlocal traveled
        if route:
            traveled += hypot(x - route[-1][0], y - route[-1][1])
        route.append((x, y))

    for week, column in weeks.items():
        row, col = divmod(week, weeks_per_row)
        x = column[0][0]
        month = column[0][2].month
        if col == 0 or (month != displayed_month and x - month_x >= 24):
            months.append(text(x - 4, 42 + row * row_height, MONTHS[month - 1], 10.5, SECONDARY))
            displayed_month, month_x = month, x
        if col == 0:
            day_labels.extend(
                text(first_x - 9, 56 + row * row_height + offset * day_step, label, 9, SECONDARY, ' text-anchor="end"')
                for offset, label in [(1, "Mon"), (3, "Wed"), (5, "Fri")]
            )
        if narrow and week == weeks_per_row:
            y = route[-1][1]
            edge = width - 9
            for point in [(edge, y), (edge, 114), (first_x, 114)]:
                add_point(*point)
        if week % 2:
            column.reverse()
        for x, y, _, level in column:
            add_point(x, y)
            tile = f'<rect x="{x - tile_size / 2:g}" y="{y - tile_size / 2:g}" width="{tile_size}" height="{tile_size}" rx="1.6"'
            tiles.append(f'{tile} fill="{BACKGROUND}" stroke="{BORDER}" stroke-width=".7"/>')
            if level:
                dots.append((traveled, f'{tile} fill="{ACCENT}" fill-opacity="{ACTIVITY_OPACITY[level]}"'))

    path = "M" + " L".join(f"{x:g} {y:g}" for x, y in route)
    duration = 34
    still = [tag + "/>" for _, tag in dots]
    active = []
    for distance, tag in dots:
        eaten = max(0.001, distance / traveled * .88 - .18 / duration)
        active.append(f'{tag}><animate attributeName="opacity" values="1;1;0;0;1" keyTimes="0;{eaten:.6f};{eaten + .002:.6f};.94;1" dur="{duration}s" repeatCount="indefinite"/></rect>')
    snake = [
        f'<circle r="{1.1 + index * .29:.2f}" fill="{ACCENT}" fill-opacity="{.23 + index * .11:.2f}" opacity="0">'
        f'<animate attributeName="opacity" values="0;1;1;0;0" keyTimes="0;.015;.87;.92;1" '
        f'begin="-{index * .025:.3f}s" dur="{duration}s" repeatCount="indefinite"/>'
        f'<animateMotion calcMode="linear" keyPoints="0;1;1" keyTimes="0;.88;1" '
        f'begin="-{index * .025:.3f}s" dur="{duration}s" repeatCount="indefinite"><mpath href="#route"/></animateMotion></circle>'
        for index in range(8)
    ]
    period = f"{first} to {days[-1][0]}"
    legend_x = width - 112
    legend = [text(legend_x, footer_y, "Less", 10, SECONDARY), text(width - 40, footer_y, "More", 10, SECONDARY)]
    for index, opacity in enumerate(ACTIVITY_OPACITY):
        tile = f'<rect x="{legend_x + 24 + index * 9}" y="{footer_y - 7}" width="7" height="7" rx="1"'
        legend.append(f'{tile} fill="{BACKGROUND}" stroke="{BORDER}"/>')
        if opacity:
            legend.append(f'{tile} fill="{ACCENT}" fill-opacity="{opacity}"/>')
    return surface(
        width, footer_y + 14, "GitHub contribution snake",
        f"Public GitHub contribution calendar for {LOGIN}, {period} UTC. A snake eats highlighted contribution squares. The static view shows the entire calendar.",
        "\n  ".join([
            f'<defs><path id="route" d="{path}"/></defs>',
            text(14, 25, "Contribution snake", 15, extra=' font-weight="600"'),
            text(14, footer_y, f"{period} UTC", 10.5 if narrow else 11.5, SECONDARY),
            *day_labels, *months, *tiles,
            '<g class="still">', *still, '</g>',
            '<g class="motion">', *active, *snake, '</g>', *legend,
        ]),
        """.motion { display:none; }
    @media (prefers-reduced-motion:no-preference) {
      .motion { display:inline; }
      .still { display:none; }
    }""",
    )


def main(destination):
    token = os.environ.get("PROFILE_GITHUB_TOKEN")
    if not token:
        raise ValueError("PROFILE_GITHUB_TOKEN must be the workflow's built-in GITHUB_TOKEN.")
    today = datetime.now(UTC).date()
    days = public_calendar(today, token)
    stats = public_repository_stats()
    files = {}
    for suffix, narrow in (("", False), ("-narrow", True)):
        files[f"statistics-v2{suffix}.svg"] = statistics_svg(stats, days, today, narrow=narrow)
        files[f"contribution-snake-v2{suffix}.svg"] = snake_svg(days, narrow=narrow)
    for contents in files.values():
        ElementTree.fromstring(contents)
    destination.mkdir(parents=True, exist_ok=True)
    for filename, contents in files.items():
        temporary = destination / f".{filename}.tmp"
        temporary.write_text(contents, encoding="utf-8", newline="\n")
        temporary.replace(destination / filename)
    print(f"Validated desktop and narrow graphics for {days[0][0]} through {days[-1][0]} UTC.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/refresh_profile.py OUTPUT_DIRECTORY")
    try:
        main(Path(sys.argv[1]))
    except (URLError, ValueError, KeyError, TypeError, ElementTree.ParseError) as error:
        sys.exit(f"Profile graphics were not published: {error}")
