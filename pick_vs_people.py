#!/usr/bin/env python3
"""pick-vs-people: does your AI clipper pick the moments people pick?

Compares the moments an AI tool picked from a video with the moments real
people picked from the same video, and gives two separate answers:

  found   did the people's moments appear anywhere on the tool's long list?
  chosen  did the tool's final picks match the people's picks?

No dependencies. Tested on Python 3.11, 3.12 and 3.13.

  python pick_vs_people.py demo                       seven public models, ranked
  python pick_vs_people.py check tool.csv people.csv  your own picks
  python pick_vs_people.py rank people.csv A=a.csv B=b.csv   several tools, ranked
  python pick_vs_people.py sheet --video "Spring=7:44"  a blank sheet for people
"""

import argparse
import csv
import hashlib
import itertools
import json
import math
import operator
import random
import statistics
import sys
import urllib.parse
import urllib.request
from collections import namedtuple
from pathlib import Path

__version__ = "0.2.0"

Moment = namedtuple("Moment", "start end")

BETTER = "better than chance"
NOT_BETTER = "no better than chance"
CANNOT_TELL = "can't tell"
ENOUGH = 10  # with fewer comparisons than this, the answer is always "can't tell"
ENOUGH_TO_RANK = 20  # with fewer videos than this, no tool is called ahead of another


class InputError(Exception):
    """A problem in the user's files, worded so that they can fix it."""


# ---------------------------------------------------------------- reading files

def parse_time(text):
    """Read 95, 95.5, 1:35 or 1:02:03 as seconds."""
    parts = str(text).strip().split(":")
    try:
        numbers = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"'{text}' is not a time") from None
    if len(parts) > 3 or any(n < 0 or not math.isfinite(n) for n in numbers):
        raise ValueError(f"'{text}' is not a time")
    if any(n >= 60 for n in numbers[1:]):
        raise ValueError(f"'{text}' is not a time")
    seconds = 0.0
    for n in numbers:
        seconds = seconds * 60 + n
    return seconds


def show_time(seconds):
    minutes, rest = divmod(int(round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{rest:02d}" if hours else f"{minutes}:{rest:02d}"


def _rows(path, needed):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            names = [(n or "").strip().lower() for n in reader.fieldnames or []]
            reader.fieldnames = names
            missing = [c for c in needed if c not in names]
            if missing:
                raise InputError(f"{path}: missing column(s): {', '.join(missing)}")
            for row in reader:
                yield reader.line_num, {
                    k: (v or "").strip() for k, v in row.items() if isinstance(k, str) and not isinstance(v, list)
                }
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise InputError(f"{path}: cannot be read ({e})") from None


def _moment(path, line, row):
    try:
        m = Moment(parse_time(row["start"]), parse_time(row["end"]))
    except ValueError as e:
        raise InputError(f"{path}, line {line}: {e}") from None
    if m.end <= m.start:
        raise InputError(f"{path}, line {line}: the end is not after the start")
    return m


def read_tool(path, top=5):
    """Return {video: {"listed": [Moment], "picks": [Moment]}}.

    Every row is something the tool listed. Its final picks are the rows marked
    yes in a 'picked' column. With no such marks, they are the best `top` rows by
    'score', or the first `top` rows when there is no score.
    """
    raw = {}
    for line, row in _rows(path, ["video", "start", "end"]):
        if not row["video"] and not row["start"]:
            continue
        if not row["video"]:
            raise InputError(f"{path}, line {line}: no video name")
        picked = row.get("picked", "").lower()
        if picked not in ("", "yes", "y", "true", "1", "no", "n", "false", "0"):
            raise InputError(f"{path}, line {line}: 'picked' must be yes or no")
        score = None
        if row.get("score"):
            try:
                score = float(row["score"])
                if not math.isfinite(score):
                    raise ValueError
            except ValueError:
                raise InputError(f"{path}, line {line}: the score is not a number") from None
        raw.setdefault(row["video"], []).append((_moment(path, line, row), picked, score))
    if not raw:
        raise InputError(f"{path}: no picks in it")

    marked = any(picked for rows in raw.values() for _, picked, _ in rows)
    out = {}
    for video, rows in raw.items():
        if marked:
            picks = [m for m, picked, _ in rows if picked in ("yes", "y", "true", "1")]
        else:
            if any(s is not None for _, _, s in rows):
                rows = sorted(rows, key=lambda r: -math.inf if r[2] is None else r[2], reverse=True)
            picks = [m for m, _, _ in rows[:top]]
        out[video] = {"listed": [m for m, _, _ in rows], "picks": picks}
    return out


def read_people(path):
    """Return {video: {"seconds": float, "people": {person: [Moment]}}}."""
    out = {}
    for line, row in _rows(path, ["video", "video_seconds", "person", "start", "end"]):
        if not row["start"] and not row["end"]:
            continue  # an empty line of a blank sheet
        if not row["video"] or not row["person"]:
            raise InputError(f"{path}, line {line}: fill in both the video and the person")
        try:
            seconds = parse_time(row["video_seconds"])
        except ValueError as e:
            raise InputError(f"{path}, line {line}: video length: {e}") from None
        entry = out.setdefault(row["video"], {"seconds": seconds, "people": {}})
        if abs(entry["seconds"] - seconds) > 0.5:
            raise InputError(f"{path}, line {line}: two different lengths for '{row['video']}'")
        m = _moment(path, line, row)
        if m.end > seconds + 1:
            raise InputError(f"{path}, line {line}: the pick ends after the video does")
        entry["people"].setdefault(row["person"], []).append(m)
    if not out:
        raise InputError(f"{path}: no picks in it")
    return out


# ---------------------------------------------------------------- scoring

def is_match(a, b, seconds, share=0.5):
    """True when two moments overlap by at least `share` of the shorter one.

    `a` may run past the end of the video; it then continues at the start. Only
    the chance test, which slides picks around the video, makes such moments.
    """
    need = share * min(a.end - a.start, b.end - b.start)
    overlap = max(0.0, min(a.end, b.end) - max(a.start, b.start))
    if a.end > seconds:
        overlap += max(0.0, min(a.end - seconds, b.end) - b.start)
    return overlap >= need - 1e-9


def chosen_score(picks, people, seconds, share=0.5):
    """Share of the picks that match a person's picks, averaged over the people."""
    if not picks or not people:
        return 0.0
    hits = 0
    for moments in people:
        for p in picks:
            for m in moments:
                if is_match(p, m, seconds, share):
                    hits += 1
                    break
    return hits / (len(picks) * len(people))


def found_score(listed, people, seconds, share=0.5):
    """Share of a person's moments that are on the list, averaged over the people."""
    if not people:
        return 0.0
    total = 0.0
    for moments in people:
        hits = 0
        for m in moments:
            for c in listed:
                if is_match(c, m, seconds, share):
                    hits += 1
                    break
        total += hits / len(moments)
    return total / len(people)


def people_score(people, seconds, share=0.5):
    """How often one person's picks match another person's, over every pair."""
    if len(people) < 2:
        return None
    scores = [
        chosen_score(mine, people[:i] + people[i + 1:], seconds, share)
        for i, mine in enumerate(people)
    ]
    return sum(scores) / len(scores)


def slide(moments, by, seconds):
    """Move every moment by the same amount, going round at the end of the video."""
    out = []
    for m in moments:
        start = (m.start + by) % seconds
        out.append(Moment(start, start + m.end - m.start))
    return out


def opening_picks(picks):
    """The same number and lengths of picks, taken from the first second on."""
    out, at = [], 0.0
    for p in picks:
        out.append(Moment(at, at + p.end - p.start))
        at = out[-1].end
    return out


def even_picks(picks, seconds):
    """The same number and lengths of picks, spread evenly over the video."""
    out = []
    for i, p in enumerate(picks):
        length = p.end - p.start
        middle = (i + 0.5) * seconds / len(picks)
        start = min(max(0.0, middle - length / 2), max(0.0, seconds - length))
        out.append(Moment(start, start + length))
    return out


def judge(score, chance_scores, ceiling, comparisons):
    """Compare a score with what the same picks get in random places.

    The bar is the score that random places beat only 5 times in 100. When even
    a tool halfway between chance and the ceiling would miss the bar, a miss
    says nothing, so the answer is "can't tell". It is too when there is very
    little to compare.
    """
    n = len(chance_scores)
    chance = sum(chance_scores) / n
    bar = sorted(chance_scores)[min(n - 1, math.ceil(0.95 * n) - 1)]
    p = (1 + sum(c >= score - 1e-12 for c in chance_scores)) / (n + 1)
    if comparisons < ENOUGH:
        verdict = CANNOT_TELL
    elif p <= 0.05:
        verdict = BETTER
    elif ceiling is None or (chance + ceiling) / 2 <= bar:
        verdict = CANNOT_TELL
    else:
        verdict = NOT_BETTER
    return {"score": score, "chance": chance, "bar": bar, "p": p, "verdict": verdict}


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _likely_range(values, rng, rounds=1000):
    """A 95% range for the mean, by drawing the videos again and again."""
    if len(values) < 10:
        return None
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(rounds))
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def shared_moments(people, seconds, share):
    """Moments that more than half of the people picked, most agreed on first."""
    ranked = []
    for i, mine in enumerate(people):
        for m in mine:
            others = people[:i] + people[i + 1:]
            votes = 1 + sum(any(is_match(m, o, seconds, share) for o in other) for other in others)
            if votes >= 2 and votes > len(people) / 2:
                ranked.append((-votes, m))
    out = []
    for votes, m in sorted(ranked):
        if not any(is_match(m, other, seconds, share) for _, other in out):
            out.append((-votes, m))
    return out


def compare(tool, people, share=0.5, shifts=1000, seed=0):
    """Score a tool against people. Takes what read_tool and read_people return."""
    videos = [v for v in people if v in tool and tool[v]["picks"]]
    if not videos:
        raise InputError("No video has picks from both the tool and people. Check that the names match.")
    for v in videos:
        for m in tool[v]["listed"]:
            if m.end > people[v]["seconds"] + 1:
                raise InputError(f"The tool has a pick in '{v}' that ends after the video does.")

    rng = random.Random(seed)
    per_video, chance_chosen, chance_found = [], [0.0] * shifts, [0.0] * shifts
    for v in videos:
        seconds = people[v]["seconds"]
        crowd = [sorted(m) for m in people[v]["people"].values()]
        picks, listed = tool[v]["picks"], tool[v]["listed"]
        for i in range(shifts):
            by = rng.uniform(0, seconds)
            chance_chosen[i] += chosen_score(slide(picks, by, seconds), crowd, seconds, share)
            chance_found[i] += found_score(slide(listed, by, seconds), crowd, seconds, share)
        missed, passed = [], []
        for votes, m in shared_moments(crowd, seconds, share):
            item = {"start": m.start, "end": m.end, "votes": votes, "people": len(crowd)}
            if not any(is_match(c, m, seconds, share) for c in listed):
                missed.append(item)
            elif not any(is_match(c, m, seconds, share) for c in picks):
                passed.append(item)
        per_video.append({
            "video": v,
            "picks": len(picks),
            "people": len(crowd),
            "found": found_score(listed, crowd, seconds, share),
            "chosen": chosen_score(picks, crowd, seconds, share),
            "another_person": people_score(crowd, seconds, share),
            "opening": chosen_score(opening_picks(picks), crowd, seconds, share),
            "even": chosen_score(even_picks(picks, seconds), crowd, seconds, share),
            "never_found": missed,
            "passed_over": passed,
        })
    chance_chosen = [c / len(videos) for c in chance_chosen]
    chance_found = [c / len(videos) for c in chance_found]

    another = _mean(r["another_person"] for r in per_video)
    picks_by_people = sum(len(m) for v in videos for m in people[v]["people"].values())
    comparisons = sum(r["picks"] * r["people"] for r in per_video)
    found = judge(_mean(r["found"] for r in per_video), chance_found, 1.0, picks_by_people)
    chosen = judge(_mean(r["chosen"] for r in per_video), chance_chosen, another, comparisons)
    chosen["range"] = _likely_range([r["chosen"] for r in per_video], rng)

    def lengths(groups):
        return statistics.median(m.end - m.start for g in groups for m in g)

    return {
        "videos": len(videos),
        "picks": sum(r["picks"] for r in per_video),
        "picks_by_people": picks_by_people,
        "found": found,
        "chosen": chosen,
        "another_person": another,
        "opening": _mean(r["opening"] for r in per_video),
        "even": _mean(r["even"] for r in per_video),
        "tool_pick_seconds": lengths(tool[v]["picks"] for v in videos),
        "people_pick_seconds": lengths(m for v in videos for m in people[v]["people"].values()),
        "only_tool": sorted(v for v in tool if v not in people),
        "only_people": sorted(v for v in people if v not in videos),
        "settings": {"overlap": share, "shifts": shifts, "seed": seed},
        "per_video": per_video,
    }


# ---------------------------------------------------------------- ranking several tools

PERSON = "Another person"


def rank(tools, people, share=0.5, shifts=200, seed=0, rounds=2000, group=None):
    """Score several tools on the same videos and say which gaps are real.

    `tools` is {name: what read_tool returns}. Only videos where every tool has
    picks count, so that no tool gets an easier set than another.

    `group` maps a video to a larger unit that counts as one piece of evidence,
    for when several "videos" are cut from one. One tool is called ahead of
    another only when so large a gap would be rare between any two of these
    tools if all were equally good, so that many tools don't bring lucky wins.
    """
    if len(tools) < 2:
        raise InputError("Ranking needs at least two tools.")
    if PERSON in tools:
        raise InputError(f"'{PERSON}' is the name of a row in the table. Give that tool another name.")
    wanted = [v for v in people if any(v in t and t[v]["picks"] for t in tools.values())]
    videos = [v for v in people if all(v in t and t[v]["picks"] for t in tools.values())]
    if not videos:
        raise InputError("No video has picks from people and from every tool. Check that the names match.")
    crowds = {v: [sorted(m) for m in people[v]["people"].values()] for v in videos}
    for name, tool in tools.items():
        for v in videos:
            if any(m.end > people[v]["seconds"] + 1 for m in tool[v]["picks"]):
                raise InputError(f"{name} has a pick in '{v}' that ends after the video does.")

    another = [people_score(crowds[v], people[v]["seconds"], share) for v in videos]
    another = None if None in another else another
    ceiling = _mean(another) if another else None
    rows, scores = [], {}
    for name, tool in tools.items():
        rng = random.Random(seed)  # the same random places for every tool
        chance = [0.0] * shifts
        for v in videos:
            seconds, picks = people[v]["seconds"], tool[v]["picks"]
            for i in range(shifts):
                chance[i] += chosen_score(slide(picks, rng.uniform(0, seconds), seconds), crowds[v], seconds, share)
        chance = [c / len(videos) for c in chance]
        scores[name] = [chosen_score(tool[v]["picks"], crowds[v], people[v]["seconds"], share) for v in videos]
        comparisons = sum(len(tool[v]["picks"]) * len(crowds[v]) for v in videos)
        row = judge(_mean(scores[name]), chance, ceiling, comparisons)
        row["name"] = name
        row["picks"] = sum(len(tool[v]["picks"]) for v in videos)
        rows.append(row)
    rows.sort(key=lambda r: -r["score"])
    order = [r["name"] for r in rows]
    if another:
        scores[PERSON] = another
        order.append(PERSON)

    groups = {}
    for i, v in enumerate(videos):
        groups.setdefault(group(v) if group else v, []).append(i)
    ranges, ahead = _gaps(order, scores, list(groups.values()), random.Random(seed), rounds)
    for r in rows:
        r["range"], r["ahead_of"] = ranges[r["name"]], ahead[r["name"]]
    return {
        "videos": len(videos),
        "drawn_as": len(groups),
        "rows": rows,
        "another_person": {"score": ceiling, "range": ranges[PERSON], "ahead_of": ahead[PERSON]} if another else None,
        "left_out": sorted(set(wanted) - set(videos)),
        "settings": {"overlap": share, "shifts": shifts, "seed": seed, "rounds": rounds},
    }


def _gaps(names, scores, groups, rng, rounds):
    """A 95% range for each mean, and who is clearly ahead of whom."""
    ranges, ahead = {n: None for n in names}, {n: [] for n in names}
    if len(groups) < ENOUGH_TO_RANK:
        return ranges, ahead
    sums = [[sum(scores[n][i] for i in g) for g in groups] for n in names]
    sizes = [len(g) for g in groups]
    drawn = []
    for _ in range(rounds):
        some = rng.choices(range(len(groups)), k=len(groups))
        size = sum(sizes[g] for g in some)
        drawn.append([sum(s[g] for g in some) / size for s in sums])
    for i, n in enumerate(names):
        column = sorted(d[i] for d in drawn)
        ranges[n] = column[int(0.025 * rounds)], column[int(0.975 * rounds) - 1]

    # If two tools were equally good, it would be a coin flip which one does better
    # in each group. So flip the coins many times and note the largest gap of any
    # pair, in units of its own spread. Only 1 time in 20 is it above the bar.
    pairs = []
    for a, b in itertools.combinations(range(len(names)), 2):
        spread = math.sqrt(sum((x - y) ** 2 for x, y in zip(sums[a], sums[b])))
        if spread > 1e-9:  # without a spread the two always scored the same
            pairs.append((a, b, spread))
    if not pairs:
        return ranges, ahead
    largest = []
    for _ in range(rounds):
        coins = rng.choices((1, -1), k=len(groups))
        flipped = [sum(map(operator.mul, coins, s)) for s in sums]
        largest.append(max(abs(flipped[a] - flipped[b]) / spread for a, b, spread in pairs))
    bar = sorted(largest)[min(rounds, math.ceil(0.95 * (rounds + 1))) - 1]
    totals = [sum(s) for s in sums]
    for a, b, spread in pairs:
        gap = (totals[a] - totals[b]) / spread
        if abs(gap) > bar + 1e-9:
            first, second = (a, b) if gap > 0 else (b, a)
            ahead[names[first]].append(names[second])
    return ranges, ahead


# ---------------------------------------------------------------- the report

def _pct(x):
    return "n/a" if x is None else f"{100 * x:.0f}%"


def what_it_means(r):
    found, chosen = r["found"]["verdict"], r["chosen"]["verdict"]
    if chosen == BETTER:
        if r["another_person"] is not None and r["chosen"]["score"] >= r["another_person"]:
            return "The final picks match people about as well as another person's picks do."
        return "The final picks beat chance. The gap to another person is the room left to improve."
    if chosen == CANNOT_TELL:
        if r["another_person"] is None:
            return "Only one person picked, so there is no way to know how much people agree. Ask at least two more."
        return "There are too few picks, or people agree too little, to judge the final picks. Add videos or people."
    if found == BETTER:
        return "The tool finds the good moments and then chooses the wrong ones. Work on the choosing."
    if found == CANNOT_TELL:
        return "The final picks are no better than chance. This test can't show whether the finding is to blame."
    return "The tool misses the good moments before it gets to choose. Work on the finding first."


def report(r, name="Your tool"):
    c, f = r["chosen"], r["found"]
    lines = [
        f"**Chosen:** {c['verdict']}. **Found:** {f['verdict']}.",
        "",
        what_it_means(r),
        "",
        "| Who picked | Picks that match a person's |",
        "|---|---:|",
        f"| Random places | {_pct(c['chance'])} |",
        f"| The opening seconds | {_pct(r['opening'])} |",
        f"| Evenly spaced | {_pct(r['even'])} |",
        f"| **{name}** | **{_pct(c['score'])}** |",
        f"| Another person | {_pct(r['another_person'])} |",
        "",
        f"Found: {_pct(f['score'])} of people's moments were on the tool's long list. "
        f"The same list in random places would have had {_pct(f['chance'])}.",
        "",
        f"From {r['videos']:,} video(s), {r['picks']:,} tool picks and {r['picks_by_people']:,} picks by people. "
        f"Random places beat {_pct(c['bar'])} only 5 times in 100.",
    ]
    if c["range"]:
        lines[-1] += f" With other videos like these, the tool's score would likely be {_pct(c['range'][0])} to {_pct(c['range'][1])}."
    notes = []
    if f["verdict"] == CANNOT_TELL and f["chance"] > 0.8:
        notes.append("The long list covers so much of the video that finding the good moments proves little.")
    a, b = r["tool_pick_seconds"], r["people_pick_seconds"]
    if max(a, b) > 2 * min(a, b):
        notes.append(
            f"The tool's picks are about {a:.0f} s long and people's about {b:.0f} s. "
            "That makes the 'Another person' row a rough guide only."
        )
    if r["only_people"]:
        notes.append(f"Left out, because the tool has no picks there: {_names(r['only_people'])}.")
    if r["only_tool"]:
        notes.append(f"Left out, because no person picked there: {_names(r['only_tool'])}.")
    if notes:
        lines += [""] + [f"- {n}" for n in notes]
    if r["videos"] <= 20:
        lines += ["", "| Video | Found | Chosen | Another person |", "|---|---:|---:|---:|"]
        for v in r["per_video"]:
            title = v["video"].replace("|", "/")
            lines.append(f"| {title} | {_pct(v['found'])} | {_pct(v['chosen'])} | {_pct(v['another_person'])} |")
        for key, title in (("never_found", "Moments most people picked that the tool never found"),
                           ("passed_over", "Moments the tool found but did not choose")):
            rows = [(v["video"], m) for v in r["per_video"] for m in v[key]]
            if rows:
                lines += ["", f"{title}:", ""]
                lines += [
                    f"- {video}, {show_time(m['start'])} to {show_time(m['end'])} ({m['votes']} of {m['people']} people)"
                    for video, m in rows[:10]
                ]
                if len(rows) > 10:
                    lines.append(f"- and {len(rows) - 10} more")
    return "\n".join(lines)


def rank_report(r):
    rows, person = r["rows"], r["another_person"]
    best = rows[0]
    place = {row["name"]: i for i, row in enumerate(rows, 1)}
    if best["range"] is None:
        first = [f"**Can't tell which tool is best.** That needs at least {ENOUGH_TO_RANK} videos, and there are {r['drawn_as']}."]
    else:
        close = [row["name"] for row in rows[1:] if row["name"] not in best["ahead_of"]]
        if close:
            first = [f"**{best['name']} scored highest, but the test can't separate it from {_and(close)}.**"]
        else:
            first = [f"**{best['name']} matches people best.**"]
        if person:
            beaten = [row["name"] for row in rows if row["name"] in person["ahead_of"]]
            if len(beaten) == len(rows):
                first += ["", f"Another person still matches people better than every tool: {_pct(person['score'])} against {_pct(best['score'])} at best."]
            elif not beaten:
                first += ["", "No tool is clearly behind another person."]
            else:
                first += ["", f"Another person clearly matches people better than {_and(beaten)}, but not better than the rest."]

    def line(number, name, row):
        spread = f"{_pct(row['range'][0])} to {_pct(row['range'][1])}" if row["range"] else "can't tell"
        behind = sorted(place[n] for n in row["ahead_of"] if n in place)
        text = "can't tell" if row["range"] is None else _places(behind) if behind else "none"
        return f"| {number} | {name.replace('|', '/')} | {_pct(row['score'])} | {spread} | {text} |"

    lines = first + [
        "",
        "| Place | Who picked | Picks that match a person's | Likely range | Clearly ahead of place |",
        "|---:|---|---:|---:|---|",
    ]
    if person:
        lines.append(line("", PERSON, person))
    lines += [line(place[row["name"]], row["name"], row) for row in rows]
    chances = [row["chance"] for row in rows]
    lines.append(f"| | Random places | {_pct(_mean(chances))} | | |")
    lines += ["", f"Every tool was scored on the same {r['videos']:,} video(s), with "
                  f"{min(row['picks'] for row in rows):,} to {max(row['picks'] for row in rows):,} picks each."
              if len({row["picks"] for row in rows}) > 1 else
              f"Every tool was scored on the same {r['videos']:,} video(s), with {rows[0]['picks']:,} picks each."]
    if best["range"] and r["drawn_as"] < r["videos"]:
        lines[-1] += f" They come from {r['drawn_as']:,} longer ones, and the ranges allow for that."
    notes = []
    weak = [row["name"] for row in rows if row["verdict"] != BETTER]
    if weak:
        notes.append(f"Not shown to be better than random places: {_and(weak)}.")
    if max(chances) - min(chances) > 0.03:
        notes.append(
            f"The tools' picks differ in length or number, so chance alone gives them {_pct(min(chances))} to "
            f"{_pct(max(chances))}. Compare the tools with care, because longer picks match more by luck."
        )
    if person is None:
        notes.append("At least one video has picks from only one person, so there is no 'Another person' row.")
    if r["left_out"]:
        notes.append(f"Left out, because not every tool has picks there: {_names(r['left_out'])}.")
    if notes:
        lines += [""] + [f"- {n}" for n in notes]
    return "\n".join(lines)


def _and(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _places(numbers):
    """[5, 6, 7] as '5 to 7', and [3, 5] as '3, 5'."""
    if len(numbers) > 2 and numbers[-1] - numbers[0] == len(numbers) - 1:
        return f"{numbers[0]} to {numbers[-1]}"
    return ", ".join(map(str, numbers))


def _names(names):
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


# ---------------------------------------------------------------- the real run

RAW = "https://raw.githubusercontent.com/"
QVH_PEOPLE = (
    "jayleicn/moment_detr/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/data/highlight_val_release.jsonl",
    "f668a1eaea156ec5315e14718999cea043a8cf948d3cafbd8e8d655318c3cd02",
)
# What each model's own authors published for the same 1,550 searches. Where they
# published several versions, this is their main one that uses pictures without sound.
# docs/MODELS.md says more about each file.
QVH_MODELS = {
    "Moment-DETR": (
        "jayleicn/moment_detr/b7e553ac3b0c898ee6b85e03ee507c064eab89ca/"
        "standalone_eval/sample_val_preds.jsonl",
        "df3227ef84985db846f102e75cda43b5f9f962d12b95b990028eed88f1901b40",
    ),
    "EaTR": (
        "jinhyunj/EaTR/384f09396a32741a73106d2e147bde54cbcce48f/"
        "eatr_ckpt/best_hl_val_preds.jsonl",
        "12b47c9bd916ee30ca1fc10fc45e322d8fa5430a8c526ed1ffa8060f2e17bc6f",
    ),
    "QD-DETR": (
        "wjun0830/QD-DETR/f8628f79f7c651b586300b142dbe9b85e43857cc/"
        "results/video_checkpoint/best_hl_val_preds.jsonl",
        "0331562d7d1f00aa32c8b7afbde1e84bc64c0a347983187996c80b1627d902f0",
    ),
    "UniVTG": (
        "showlab/UniVTG/32659ac7aeba21742a63274f30eba785fc57e247/"
        "plot/qvhl/univtg.jsonl",
        "66575c9dbc57d92ca7e4148dc2178194aaefa4732d356eb3abdb642f295025f2",
    ),
    "CG-DETR": (
        "wjun0830/CGDETR/212b2e49a0893512930d63b9294a8c066347e606/"
        "results/qvhighlights/best_hl_val_preds.jsonl",
        "3db62c4889ccec4d2665998136bef70602787a79779c86b52c69575704a6ba0c",
    ),
    "TR-DETR": (
        "mingyao1120/TR-DETR/fca43a9c64f10eb6a055365081e5ff2abdbcafda/"
        "checkpoint/[V_SOTA]hl-video_tef-exp-2023_07_24_20_09_00/best_hl_val_preds.jsonl",
        "0e7d9a36eb7072bb7248292682bcc694e9a414c0f38779ae21edfbc7a3fe68c3",
    ),
    "TaskWeave": (
        "EdenGabriel/TaskWeave/2d0569b5bd1a34b939289f48e6a0cbb83f0c10aa/"
        "results/best_model_hd/best_hl_val_preds.jsonl",
        "11a84e24efe18844e3793e9b23919727556ab7edddebbfe0cd8c3e1db11f47b9",
    ),
}
CLIP = 2  # QVHighlights rates a video in clips of 2 seconds


def download(folder, models):
    """Fetch the public files once and check that they are the ones we tested."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, (where, digest) in {"people": QVH_PEOPLE, **{m: QVH_MODELS[m] for m in models}}.items():
        path, url = folder / f"{name}.jsonl", RAW + urllib.parse.quote(where)
        if not path.exists():
            print(f"Downloading {url}", file=sys.stderr)
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    data = response.read()
            except OSError as e:
                raise InputError(f"Could not download {url} ({e})") from None
            path.write_bytes(data)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise InputError(f"{path} is not the file this demo was tested with. Delete it and try again.")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def _save(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def convert_people(folder):
    """Turn the raters' file into the spreadsheet that `check` and `rank` read.

    A person's picks are the clips they rated 4, "Very Good".
    """
    rows = []
    for item in _load(folder / "people.jsonl"):
        video, seconds = f"{item['vid']} #{item['qid']}", item["duration"]
        for clip, scores in zip(item["relevant_clip_ids"], item["saliency_scores"]):
            start = clip * CLIP
            if start >= seconds:
                continue
            for i, score in enumerate(scores, 1):
                if score == 4:
                    rows.append([video, seconds, f"rater {i}", start, min(start + CLIP, seconds)])
    return _save(folder / "people.csv", ["video", "video_seconds", "person", "start", "end"], rows)


def convert_model(folder, name, top=5):
    """Turn one model's file into the spreadsheet that `check` and `rank` read.

    The model's long list is its time windows, 10 at most, and its picks are its
    5 best-rated clips.
    """
    rows, predictions = [], {p["qid"]: p for p in _load(folder / f"{name}.jsonl")}
    for item in _load(folder / "people.jsonl"):
        video, seconds = f"{item['vid']} #{item['qid']}", item["duration"]
        p = predictions[item["qid"]]
        for start, end, score in p["pred_relevant_windows"]:
            if min(end, seconds) > start:
                rows.append([video, start, min(end, seconds), score, "no"])
        clips = [(s, i) for i, s in enumerate(p["pred_saliency_scores"]) if (i + 1) * CLIP <= seconds]
        for score, i in sorted(clips, key=lambda c: (-c[0], c[1]))[:top]:
            rows.append([video, i * CLIP, (i + 1) * CLIP, score, "yes"])
    return _save(folder / f"{name}.csv", ["video", "start", "end", "score", "picked"], rows)


def source_video(name):
    """The YouTube video that a QVHighlights clip was cut from: the 11 characters of its id."""
    return name[:11]


def keep_shared_videos(people):
    """Drop the videos with picks from fewer than two people."""
    return {v: e for v, e in people.items() if len(e["people"]) >= 2}


# ---------------------------------------------------------------- commands

def cmd_check(args):
    r = compare(read_tool(args.tool, args.top), read_people(args.people), args.overlap, args.shifts, args.seed)
    _show(report(r, args.name), r, args)


def cmd_rank(args):
    tools = {}
    for name, path in args.tools:
        if name in tools:
            raise InputError(f"Two tools are called '{name}'. Write NAME=FILE to tell them apart.")
        tools[name] = read_tool(path, args.top)
    r = rank(tools, read_people(args.people), args.overlap, args.shifts, args.seed)
    _show(rank_report(r), r, args)


def cmd_demo(args):
    folder = Path(args.data)
    models = [args.only] if args.only else list(QVH_MODELS)
    download(folder, models)
    people = keep_shared_videos(read_people(convert_people(folder)))
    tools = {m: read_tool(convert_model(folder, m, args.top)) for m in models}
    print("Scoring. This takes about a minute.", file=sys.stderr)
    if args.only:
        r = compare(tools[args.only], people, shifts=args.shifts, seed=args.seed)
        r["only_tool"] = []  # expected here: videos with too few people were dropped on purpose
        _show(report(r, args.only), r, args)
    else:
        r = rank(tools, people, shifts=args.shifts, seed=args.seed, group=source_video)
        _show(rank_report(r), r, args)


def _show(text, r, args):
    print(text)
    if args.json:
        Path(args.json).write_text(json.dumps(r, indent=2) + "\n", encoding="utf-8")


def cmd_sheet(args):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["video", "video_seconds", "person", "start", "end"])
    for video, length in args.video:
        for _ in range(args.picks):
            writer.writerow([video, length, args.person, "", ""])


def _video(text):
    """Split 'Spring=7:44' into the name and the length. The length may be left out."""
    name, equals, length = text.rpartition("=")
    if not equals:
        return text, ""
    try:
        parse_time(length)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None
    return name, length


def _named_file(text):
    """Split 'My tool=picks.csv' into the name and the file. Without a name, the file's own name is used."""
    name, equals, path = text.partition("=")
    if equals and name.strip() and path:
        return name.strip(), path
    return Path(text).stem, text


def _whole(low):
    def read(text):
        n = int(text)
        if n < low:
            raise argparse.ArgumentTypeError(f"must be {low} or more")
        return n
    return read


def _overlap(text):
    x = float(text)
    if not 0 < x <= 1:
        raise argparse.ArgumentTypeError("must be above 0 and at most 1")
    return x


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pick_vs_people.py", description="Does your AI clipper pick the moments people pick?")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="compare a tool's picks with people's picks")
    check.add_argument("tool", help="CSV: video,start,end and, if you have them, score,picked")
    check.add_argument("people", help="CSV: video,video_seconds,person,start,end")
    check.add_argument("--name", default="Your tool", help="what to call the tool in the report")
    check.set_defaults(run=cmd_check)

    ranking = sub.add_parser("rank", help="rank several tools on the same videos")
    ranking.add_argument("people", help="CSV: video,video_seconds,person,start,end")
    ranking.add_argument("tools", nargs="+", type=_named_file, metavar="NAME=FILE",
                         help="each tool's CSV, with the name to show in the table")
    ranking.set_defaults(run=cmd_rank)

    for p in (check, ranking):
        p.add_argument("--top", type=_whole(1), default=5, help="how many rows count as picks when none are marked (5)")
        p.add_argument("--overlap", type=_overlap, default=0.5, help="share of the shorter pick that must overlap (0.5)")

    demo = sub.add_parser("demo", help="a real run: seven public models against the QVHighlights raters")
    demo.add_argument("--only", choices=list(QVH_MODELS), help="show the full report for one model instead")
    demo.add_argument("--top", type=_whole(1), default=5, help="how many of a model's best clips count as its picks (5)")
    demo.add_argument("--data", default="demo-data", help="folder for the downloaded files (demo-data)")
    demo.set_defaults(run=cmd_demo)

    for p, shifts in ((check, 1000), (ranking, 200), (demo, 200)):
        p.add_argument("--shifts", type=_whole(100), default=shifts, help=f"how many random places to try ({shifts})")
        p.add_argument("--seed", type=int, default=0, help="change it to draw other random places (0)")
        p.add_argument("--json", metavar="FILE", help="also save every number to this file")

    sheet = sub.add_parser("sheet", help="print a blank sheet for one person to fill in")
    sheet.add_argument("--video", action="append", required=True, type=_video, metavar="NAME=LENGTH",
                       help="the video and how long it is, like 'Spring=7:44'; repeat for more videos")
    sheet.add_argument("--person", default="", help="who will fill it in")
    sheet.add_argument("--picks", type=_whole(1), default=5, help="moments to ask for per video (5)")
    sheet.set_defaults(run=cmd_sheet)

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except InputError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
