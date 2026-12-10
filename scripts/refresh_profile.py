"""Generate the profile's SVGs from public GitHub data using only the standard library."""

import json
import os
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from html import escape
from math import hypot
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree


LOGIN = "HariPrasath003"
API = "https://api.github.com"
WIDTH = 672
COLORS = ("#122831", "#195159", "#217876", "#38B1A0", "#69EFD9")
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


def text(x, y, value, size=22, color="#EDF7FF", extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}"{extra}>{escape(str(value))}</text>'


def surface(height, title, description, content, css=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-labelledby="title description">
  <title id="title">{escape(title)}</title>
  <desc id="description">{escape(description)}</desc>
  <defs><linearGradient id="surface" x2="1" y2="1"><stop stop-color="#10242D"/><stop offset="1" stop-color="#080F17"/></linearGradient></defs>
  <style>
    text {{ font-family:Consolas,'Liberation Mono',monospace; }}
    {css}
  </style>
  <rect x="1" y="1" width="{WIDTH - 2}" height="{height - 2}" rx="16" fill="url(#surface)" stroke="#28464F" stroke-width="2"/>
  <path d="M17 1h86l15 9h36m475 {height - 11}h25q16 0 16-16v-18" stroke="#69EFD9" stroke-width="2" fill="none" opacity=".6"/>
  {content}
</svg>
'''


def statistics_svg(stats, days, updated):
    repos, stars, followers, languages = stats
    total = sum(count for _, (count, _) in days)
    current, longest = streaks(days)
    metrics = (
        ("Public repos", repos), ("Stars received", stars), ("Followers", followers),
        ("Contributions", total), ("Current streak", f"{current}d"), ("Longest streak", f"{longest}d"),
    )
    panels = []
    for index, (label, value) in enumerate(metrics):
        x = 19 + (index % 3) * 213
        y = 58 + (index // 3) * 85
        panels.extend([
            f'<rect x="{x}" y="{y}" width="207" height="75" rx="8" fill="#10272F" stroke="#29505A"/>',
            text(x + 12, y + 24, label, 20, "#91AABD"),
            text(x + 12, y + 60, value, 32, "#69EFD9" if index < 3 else "#FFBA75", ' font-weight="bold"'),
        ])
    names = ", ".join(languages)
    language_lines = []
    for language in languages:
        line = f"{language_lines[-1]}  /  {language}" if language_lines else language
        if language_lines and len(line) <= 48:
            language_lines[-1] = line
        else:
            language_lines.append(language)
    if languages:
        panels.append(text(20, 291, "Top languages by detected code bytes", 21, "#69EFD9"))
        panels.extend(text(20, 319 + index * 25, line, 21) for index, line in enumerate(language_lines))
    period = f"{days[0][0]} to {days[-1][0]}"
    desc = ", ".join(f"{label}: {value}" for label, value in metrics)
    desc += f". Contribution period: {period} (UTC). Updated {updated} UTC."
    if names:
        desc += f" Top languages by detected code bytes: {names}."
    return surface(
        280 + (len(language_lines) + 1) * 25 if languages else 274,
        "Public GitHub statistics", desc,
        "\n  ".join([
            text(20, 37, "PUBLIC GITHUB ACTIVITY", 25, extra=' font-weight="bold"'),
            text(651, 35, f"UPDATED {updated}", 17, "#91AABD", ' text-anchor="end"'),
            *panels[:18],
            text(20, 242, f"Contributions · {period} UTC", 21, "#EDF7FF"),
            text(20, 265, "Stars and languages exclude forks.", 19, "#91AABD"),
            *panels[18:],
        ]),
    )


def snake_svg(days):
    # Plot the year in two rows of weeks. Use the same path and distance for the animal and tile timing.
    first = days[0][0]
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    weeks = {}
    for when, (count, level) in days:
        week, weekday = divmod((when - sunday).days, 7)
        row, col = divmod(week, 27)
        weeks.setdefault(week, []).append((65 + col * 21, 88 + row * 190 + weekday * 20, when, level))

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
        row, col = divmod(week, 27)
        x = column[0][0]
        month = column[0][2].month
        if col == 0 or (month != displayed_month and x - month_x >= 42):
            months.append(text(x - 8, 69 + row * 190, MONTHS[month - 1], 19, "#91AABD"))
            displayed_month, month_x = month, x
        if col == 0:
            day_labels.extend(
                text(46, 93 + row * 190 + offset, label, 16, "#91AABD", ' text-anchor="end"')
                for offset, label in [(20, "Mon"), (60, "Wed"), (100, "Fri")]
            )
        if week == 27:
            y = route[-1][1]
            for point in [(637, y), (637, 236), (65, 236)]:
                add_point(*point)
        if week % 2:
            column.reverse()
        for x, y, _, level in column:
            add_point(x, y)
            tiles.append(f'<rect x="{x - 8}" y="{y - 8}" width="16" height="16" rx="3" fill="{COLORS[0]}"/>')
            if level:
                dots.append((traveled, f'<rect x="{x - 8}" y="{y - 8}" width="16" height="16" rx="3" fill="{COLORS[level]}"'))

    path = "M" + " L".join(f"{x} {y}" for x, y in route)
    duration = 34
    still = [tag + "/>" for _, tag in dots]
    active = []
    for distance, tag in dots:
        eaten = max(0.001, distance / traveled * .88 - .18 / duration)
        active.append(f'{tag}><animate attributeName="opacity" values="1;1;0;0;1" keyTimes="0;{eaten:.6f};{eaten + .002:.6f};.94;1" dur="{duration}s" repeatCount="indefinite"/></rect>')
    snake = [
        f'<circle r="{2.7 + index * .35:.2f}" fill="{color}" opacity="0">'
        f'<animate attributeName="opacity" values="0;1;1;0;0" keyTimes="0;.015;.87;.92;1" '
        f'begin="-{index * .025:.3f}s" dur="{duration}s" repeatCount="indefinite"/>'
        f'<animateMotion calcMode="linear" keyPoints="0;1;1" keyTimes="0;.88;1" '
        f'begin="-{index * .025:.3f}s" dur="{duration}s" repeatCount="indefinite"><mpath href="#route"/></animateMotion></circle>'
        for index, color in enumerate(("#396F69", "#437E75", "#519489", "#5AAFA0", "#69C7B1", "#69EFD9", "#B0F2CF", "#FFBA75"))
    ]
    period = f"{first} to {days[-1][0]}"
    legend = [text(486, 438, "Less", 16, "#91AABD"), text(609, 438, "More", 16, "#91AABD")]
    legend.extend(
        f'<rect x="{532 + index * 14}" y="426" width="11" height="11" rx="2" fill="{color}"/>'
        for index, color in enumerate(COLORS)
    )
    return surface(
        452, "GitHub contribution snake",
        f"Public GitHub contribution calendar for {LOGIN}, {period} UTC. A snake eats highlighted contribution squares. The static view shows the entire calendar.",
        "\n  ".join([
            f'<defs><path id="route" d="{path}"/></defs>',
            text(20, 36, "CONTRIBUTION SNAKE", 25, extra=' font-weight="bold"'),
            text(20, 439, f"{period} UTC", 20, "#91AABD"),
            '<path d="M65 236H637" stroke="#23444C" stroke-dasharray="3 5"/>',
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
    files = {
        "statistics.svg": statistics_svg(stats, days, today),
        "contribution-snake.svg": snake_svg(days),
    }
    for contents in files.values():
        ElementTree.fromstring(contents)
    destination.mkdir(parents=True, exist_ok=True)
    for filename, contents in files.items():
        temporary = destination / f".{filename}.tmp"
        temporary.write_text(contents, encoding="utf-8", newline="\n")
        temporary.replace(destination / filename)
    print(f"Validated both graphics for {days[0][0]} through {days[-1][0]} UTC.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/refresh_profile.py OUTPUT_DIRECTORY")
    try:
        main(Path(sys.argv[1]))
    except (URLError, ValueError, KeyError, TypeError, ElementTree.ParseError) as error:
        sys.exit(f"Profile graphics were not published: {error}")
