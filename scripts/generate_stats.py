#!/usr/bin/env python3
"""
Generate a custom animated Cyber Neural Neon SVG dashboard combining
live GitHub Telemetry and Codeforces Arena stats.

Uses only the Python standard library so it runs cleanly and reliably
inside GitHub Actions with zero third-party dependencies.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

GITHUB_USER = os.environ.get("GITHUB_USER", "Thanh25082005")
CF_HANDLE = os.environ.get("CF_HANDLE", "ThanhABC")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_PATH = Path(os.environ.get("OUTPUT_PATH", "dist/live-stats.svg"))

LANG_COLORS: dict[str, str] = {
    "Python": "#38BDF8",
    "TypeScript": "#818CF8",
    "JavaScript": "#FBBF24",
    "C++": "#F472B6",
    "C": "#A78BFA",
    "Jupyter Notebook": "#FB923C",
    "HTML": "#34D399",
    "CSS": "#22D3EE",
    "Shell": "#4ADE80",
    "Dockerfile": "#0EA5E9",
}


def http_json(url: str, data: dict[str, Any] | None = None, headers: dict[str, str] | None = None, timeout: int = 15) -> Any:
    req_headers = {"User-Agent": "Thanh25082005-Profile-Telemetry/1.0"}
    if headers:
        req_headers.update(headers)
    payload = None
    if data is not None:
        payload = json.dumps(data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=payload, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_stats(username: str, token: str) -> dict[str, Any]:
    fallback = {
        "total_contributions": 1491,
        "total_commits": 1380,
        "public_repos": 20,
        "current_streak": 1,
        "best_streak": 30,
        "weekly_bars": [18, 25, 42, 31, 56, 48, 39, 64, 52, 71, 60, 44],
        "languages": [
            ("Python", 62.0),
            ("TypeScript", 18.0),
            ("Jupyter Notebook", 9.0),
            ("JavaScript", 6.0),
            ("HTML", 5.0),
        ],
    }

    if not token:
        return fallback

    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
          totalCount
          nodes {
            isPrivate
            stargazerCount
            languages(first: 6, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name }
              }
            }
          }
        }
        publicRepos: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) {
          totalCount
        }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    try:
        res = http_json(
            "https://api.github.com/graphql",
            data={"query": query, "variables": {"login": username}},
            headers={"Authorization": f"Bearer {token}"},
        )
        user = res["data"]["user"]
        cc = user["contributionsCollection"]
        cal = cc["contributionCalendar"]
        weeks = cal["weeks"]

        # Flatten days to compute streaks
        days = [d for w in weeks for d in w["contributionDays"]]
        best_streak = 0
        run = 0
        for d in days:
            if d["contributionCount"] > 0:
                run += 1
                best_streak = max(best_streak, run)
            else:
                run = 0

        # Current streak (allow today to be 0 if day just started)
        cur_streak = 0
        idx = len(days) - 1
        if idx >= 0 and days[idx]["contributionCount"] == 0:
            idx -= 1
        while idx >= 0 and days[idx]["contributionCount"] > 0:
            cur_streak += 1
            idx -= 1

        # Last 14 weeks bar totals
        weekly_bars = [
            sum(d["contributionCount"] for d in w["contributionDays"])
            for w in weeks[-14:]
        ]
        if not any(weekly_bars):
            weekly_bars = fallback["weekly_bars"]

        # Aggregate languages across owned non-fork public repos
        # Exclude Jupyter Notebook JSON (embedded image outputs skew byte totals)
        lang_bytes: dict[str, int] = {}
        for repo in user["repositories"]["nodes"]:
            if repo.get("isPrivate"):
                continue
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                if name == "Jupyter Notebook":
                    continue
                lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])

        total_bytes = sum(lang_bytes.values())
        if total_bytes > 0:
            sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5]
            top_total = sum(v for _, v in sorted_langs)
            languages = [(k, round(v * 100.0 / top_total, 1)) for k, v in sorted_langs]
        else:
            languages = fallback["languages"]

        return {
            "total_contributions": int(cal["totalContributions"]),
            "total_commits": int(cc["totalCommitContributions"]) + int(cc.get("restrictedContributionsCount", 0)),
            "public_repos": int(user["publicRepos"]["totalCount"]),
            "current_streak": cur_streak,
            "best_streak": best_streak,
            "weekly_bars": weekly_bars,
            "languages": languages,
        }
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] GitHub GraphQL fetch failed, using fallback: {exc}", file=sys.stderr)
        return fallback


def fetch_codeforces_stats(handle: str) -> dict[str, Any]:
    fallback = {
        "handle": handle,
        "max_rating": 1623,
        "max_rank": "Expert",
        "rating": 1360,
        "rank": "Pupil",
        "solved": 223,
    }
    try:
        info = http_json(f"https://codeforces.com/api/user.info?handles={handle}", timeout=12)
        user = info["result"][0]
        solved_count = fallback["solved"]
        try:
            status = http_json(f"https://codeforces.com/api/user.status?handle={handle}", timeout=15)
            solved = {
                (s["problem"].get("contestId"), s["problem"].get("index"), s["problem"].get("name"))
                for s in status.get("result", [])
                if s.get("verdict") == "OK"
            }
            if solved:
                solved_count = len(solved)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] Codeforces status fetch failed: {exc}", file=sys.stderr)

        return {
            "handle": user.get("handle", handle),
            "max_rating": int(user.get("maxRating", fallback["max_rating"])),
            "max_rank": str(user.get("maxRank", fallback["max_rank"])).title(),
            "rating": int(user.get("rating", fallback["rating"])),
            "rank": str(user.get("rank", fallback["rank"])).title(),
            "solved": solved_count,
        }
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] Codeforces info fetch failed, using fallback: {exc}", file=sys.stderr)
        return fallback


def fmt_int(n: int) -> str:
    return f"{n:,}"


def render_svg(gh: dict[str, Any], cf: dict[str, Any]) -> str:
    now_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    # Build 14-week neon bar chart inside left panel (x: 24..534, y: 120..176)
    bars = gh["weekly_bars"]
    max_bar = max(max(bars), 1)
    bar_count = len(bars)
    chart_w = 508.0
    slot_w = chart_w / max(bar_count, 1)
    bar_w = min(22.0, slot_w * 0.62)
    bar_elems: list[str] = []
    for i, val in enumerate(bars):
        ratio = math.sqrt(val / max_bar) if val > 0 else 0.0
        h = max(5.0, round(ratio * 46.0, 1))
        x = round(24.0 + i * slot_w + (slot_w - bar_w) / 2.0, 1)
        y = round(170.0 - h, 1)
        delay = round(i * 0.12, 2)
        grad = "barCyan" if i >= bar_count - 4 else "barIndigo"
        bar_elems.append(
            f'      <rect x="{x}" y="{y}" width="{bar_w:.1f}" height="{h}" rx="3.5" fill="url(#{grad})" '
            f'class="spark-bar" style="animation-delay:{delay}s"/>'
        )
    bars_svg = "\n".join(bar_elems)

    # Build top languages stacked bar & legend (x: 24..532, y: 200)
    langs = gh["languages"]
    seg_x = 24.0
    total_bar_w = 508.0
    seg_elems: list[str] = []
    legend_elems: list[str] = []
    leg_x = 24.0
    for idx, (lang_name, pct) in enumerate(langs):
        color = LANG_COLORS.get(lang_name, "#38BDF8")
        seg_w = max(8.0, round(total_bar_w * (pct / 100.0) - 2.0, 1))
        if idx == len(langs) - 1:
            seg_w = max(6.0, round(24.0 + total_bar_w - seg_x, 1))
        seg_elems.append(
            f'      <rect x="{seg_x:.1f}" y="198" width="{seg_w:.1f}" height="7" rx="3.5" fill="{color}"/>'
        )
        seg_x += seg_w + 2.5

        short_name = "Jupyter" if lang_name == "Jupyter Notebook" else lang_name
        label = f"{short_name} {pct:.0f}%"
        legend_elems.append(
            f'      <circle cx="{leg_x + 4:.1f}" cy="221" r="3.5" fill="{color}"/>'
            f'<text x="{leg_x + 12:.1f}" y="225" class="mono" font-size="10.5" fill="#CBD5E1">{html.escape(label)}</text>'
        )
        leg_x += max(88.0, len(label) * 7.2 + 22.0)

    segs_svg = "\n".join(seg_elems)
    legend_svg = "\n".join(legend_elems)

    # Codeforces circular gauge (Expert 1623 / 2400 scale for nice cyber arc)
    radius = 48.0
    circumference = 2.0 * math.pi * radius
    cf_ratio = min(0.92, max(0.25, cf["max_rating"] / 2100.0))
    dash_len = round(circumference * cf_ratio, 1)
    dash_gap = round(circumference - dash_len, 1)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 250" width="960" height="250" role="img" aria-label="Live GitHub and Codeforces Telemetry">
  <defs>
    <linearGradient id="panelBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#070B14"/>
      <stop offset="100%" stop-color="#0C1426"/>
    </linearGradient>
    <linearGradient id="panelStroke" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22D3EE" stop-opacity="0.55"/>
      <stop offset="50%" stop-color="#1E293B" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="#6366F1" stop-opacity="0.6"/>
    </linearGradient>
    <linearGradient id="barCyan" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#22D3EE"/>
      <stop offset="100%" stop-color="#0284C7"/>
    </linearGradient>
    <linearGradient id="barIndigo" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#4F46E5"/>
    </linearGradient>
    <linearGradient id="gaugeGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22D3EE"/>
      <stop offset="50%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#818CF8"/>
    </linearGradient>
    <filter id="glow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="2.8" result="b"/>
      <feMerge>
        <feMergeNode in="b"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>

  <style>
    .mono {{ font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, Consolas, Menlo, monospace; }}
    .sans {{ font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif; }}
    @keyframes barPulse {{
      0%, 100% {{ opacity: 0.72; }}
      50% {{ opacity: 1; }}
    }}
    @keyframes dotBlink {{
      0%, 100% {{ opacity: 1; }}
      50% {{ opacity: 0.3; }}
    }}
    @keyframes ringPulse {{
      0%, 100% {{ opacity: 0.85; }}
      50% {{ opacity: 1; }}
    }}
    .spark-bar {{ animation: barPulse 2.8s ease-in-out infinite; }}
    .live-dot {{ animation: dotBlink 1.8s ease-in-out infinite; }}
    .gauge-arc {{ animation: ringPulse 3.2s ease-in-out infinite; }}
  </style>

  <!-- LEFT PANEL: GitHub Telemetry -->
  <g>
    <rect x="2" y="2" width="556" height="246" rx="14" fill="url(#panelBg)" stroke="url(#panelStroke)" stroke-width="1.4"/>
    <circle cx="24" cy="26" r="4" fill="#10B981" class="live-dot" filter="url(#glow)"/>
    <text x="36" y="30" class="mono" font-size="11" font-weight="600" fill="#38BDF8" letter-spacing="1.4">GITHUB TELEMETRY // @{html.escape(GITHUB_USER)}</text>
    <text x="534" y="30" text-anchor="end" class="mono" font-size="10" fill="#64748B">SYNCED {now_str}</text>

    <!-- KPI Row -->
    <g transform="translate(24, 48)">
      <rect x="0" y="0" width="160" height="56" rx="10" fill="#0B1324" stroke="#1E293B" stroke-width="1"/>
      <text x="14" y="20" class="mono" font-size="9.5" fill="#94A3B8" letter-spacing="1">CONTRIBUTIONS (12M)</text>
      <text x="14" y="44" class="sans" font-size="22" font-weight="800" fill="#F8FAFC">{fmt_int(gh["total_contributions"])}</text>

      <rect x="174" y="0" width="160" height="56" rx="10" fill="#0B1324" stroke="#1E293B" stroke-width="1"/>
      <text x="188" y="20" class="mono" font-size="9.5" fill="#94A3B8" letter-spacing="1">BEST STREAK</text>
      <text x="188" y="44" class="sans" font-size="22" font-weight="800" fill="#38BDF8">{gh["best_streak"]} <tspan font-size="12" font-weight="600" fill="#64748B">days</tspan></text>

      <rect x="348" y="0" width="160" height="56" rx="10" fill="#0B1324" stroke="#1E293B" stroke-width="1"/>
      <text x="362" y="20" class="mono" font-size="9.5" fill="#94A3B8" letter-spacing="1">PUBLIC REPOS</text>
      <text x="362" y="44" class="sans" font-size="22" font-weight="800" fill="#A5B4FC">{gh["public_repos"]}</text>
    </g>

    <!-- 14-Week Activity Bars -->
    <text x="24" y="122" class="mono" font-size="9.5" fill="#64748B" letter-spacing="1.2">14-WEEK CONTRIBUTION CADENCE</text>
    <line x1="24" y1="172" x2="532" y2="172" stroke="#1E293B" stroke-width="1"/>
{bars_svg}

    <!-- Top Languages -->
    <text x="24" y="191" class="mono" font-size="9.5" fill="#64748B" letter-spacing="1.2">PRIMARY LANGUAGES (PUBLIC REPOS)</text>
{segs_svg}
{legend_svg}
  </g>

  <!-- RIGHT PANEL: Codeforces Arena -->
  <g transform="translate(574, 0)">
    <rect x="2" y="2" width="382" height="246" rx="14" fill="url(#panelBg)" stroke="url(#panelStroke)" stroke-width="1.4"/>
    <circle cx="24" cy="26" r="4" fill="#38BDF8" class="live-dot" filter="url(#glow)"/>
    <text x="36" y="30" class="mono" font-size="11" font-weight="600" fill="#A5B4FC" letter-spacing="1.4">CODEFORCES // @{html.escape(cf["handle"])}</text>

    <!-- Animated Rating Gauge -->
    <g transform="translate(86, 126)">
      <circle cx="0" cy="0" r="48" fill="#0B1324" stroke="#1E293B" stroke-width="8"/>
      <circle cx="0" cy="0" r="48" fill="none" stroke="url(#gaugeGrad)" stroke-width="8" stroke-linecap="round"
              stroke-dasharray="{dash_len} {dash_gap}" transform="rotate(-90)" class="gauge-arc" filter="url(#glow)"/>
      <text x="0" y="-4" text-anchor="middle" class="sans" font-size="26" font-weight="800" fill="#F8FAFC">{cf["max_rating"]}</text>
      <text x="0" y="15" text-anchor="middle" class="mono" font-size="10.5" font-weight="700" fill="#38BDF8" letter-spacing="1">{html.escape(cf["max_rank"].upper())}</text>
      <text x="0" y="30" text-anchor="middle" class="mono" font-size="8.5" fill="#64748B">PEAK RATING</text>
    </g>

    <!-- Codeforces Stats List -->
    <g transform="translate(164, 62)">
      <rect x="0" y="0" width="198" height="44" rx="9" fill="#0B1324" stroke="#1E293B" stroke-width="1"/>
      <text x="12" y="17" class="mono" font-size="9" fill="#64748B" letter-spacing="1">PROBLEMS SOLVED</text>
      <text x="12" y="36" class="sans" font-size="17" font-weight="700" fill="#34D399">{cf["solved"]}+ <tspan font-size="11" font-weight="500" fill="#94A3B8">AC</tspan></text>

      <rect x="0" y="54" width="198" height="44" rx="9" fill="#0B1324" stroke="#1E293B" stroke-width="1"/>
      <text x="12" y="71" class="mono" font-size="9" fill="#64748B" letter-spacing="1">PEAK TIER</text>
      <text x="12" y="90" class="sans" font-size="16" font-weight="700" fill="#38BDF8">{html.escape(cf["max_rank"])} <tspan font-size="11" font-weight="500" fill="#94A3B8">(Max {cf["max_rating"]})</tspan></text>

      <rect x="0" y="108" width="198" height="44" rx="9" fill="#0B1324" stroke="#1E293B" stroke-width="1"/>
      <text x="12" y="125" class="mono" font-size="9" fill="#64748B" letter-spacing="1">CONTEST HIGHLIGHTS</text>
      <text x="12" y="144" class="sans" font-size="12.5" font-weight="600" fill="#E2E8F0">2nd ICPC HaUI · 3rd Nat. OLP</text>
    </g>

    <text x="24" y="226" class="mono" font-size="9.5" fill="#64748B">ALGORITHMS · C++ · DATA STRUCTURES · COMPLEXITY</text>
  </g>
</svg>
"""


def main() -> None:
    gh = fetch_github_stats(GITHUB_USER, GITHUB_TOKEN)
    cf = fetch_codeforces_stats(CF_HANDLE)
    svg = render_svg(gh, cf)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(f"Generated {OUTPUT_PATH} ({len(svg)} bytes)")


if __name__ == "__main__":
    main()
