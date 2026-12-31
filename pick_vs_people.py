#!/usr/bin/env python3
"""pick-vs-people: does your AI clipper pick the moments people pick?

Compares the moments an AI tool picked from a video with the moments real
people picked from the same video, and gives two separate answers:

  found   did the people's moments appear anywhere on the tool's long list?
  chosen  did the tool's final picks match the people's picks?

No dependencies. Tested on Python 3.11, 3.12 and 3.13.

  python pick_vs_people.py demo                       a real run on public data
  python pick_vs_people.py check tool.csv people.csv  your own picks
  python pick_vs_people.py sheet --video "Spring=7:44"  a blank sheet for people
"""

import argparse
import csv
import hashlib
import json
import math
import random
import statistics
import sys
import urllib.request
from collections import namedtuple
from pathlib import Path

__version__ = "0.1.0"

Moment = namedtuple("Moment", "start end")

BETTER = "better than chance"
NOT_BETTER = "no better than chance"
CANNOT_TELL = "can't tell"
ENOUGH = 10  # with fewer comparisons than this, the answer is always "can't tell"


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


def _names(names):
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


# ---------------------------------------------------------------- the real run

QVH = "https://raw.githubusercontent.com/jayleicn/moment_detr/main/"
QVH_FILES = {
    "people.jsonl": (
        QVH + "data/highlight_val_release.jsonl",
        "f668a1eaea156ec5315e14718999cea043a8cf948d3cafbd8e8d655318c3cd02",
    ),
    "tool.jsonl": (
        QVH + "standalone_eval/sample_val_preds.jsonl",
        "df3227ef84985db846f102e75cda43b5f9f962d12b95b990028eed88f1901b40",
    ),
}
CLIP = 2  # QVHighlights rates a video in clips of 2 seconds


def download(folder):
    """Fetch the two public files once and check that they are the ones we tested."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in QVH_FILES.items():
        path = folder / name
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


def convert_qvhighlights(folder, top=5):
    """Turn the public files into the same two spreadsheets that `check` reads.

    A person's picks are the clips they rated 4, "Very Good". The tool's long
    list is its 10 time windows, and its picks are its 5 best-rated clips.
    """
    def load(name):
        with open(folder / name, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    predictions = {p["qid"]: p for p in load("tool.jsonl")}
    tool_rows, people_rows = [], []
    for item in load("people.jsonl"):
        video, seconds = f"{item['vid']} #{item['qid']}", item["duration"]
        for clip, scores in zip(item["relevant_clip_ids"], item["saliency_scores"]):
            start = clip * CLIP
            if start >= seconds:
                continue
            for i, score in enumerate(scores, 1):
                if score == 4:
                    people_rows.append([video, seconds, f"rater {i}", start, min(start + CLIP, seconds)])
        p = predictions[item["qid"]]
        for start, end, score in p["pred_relevant_windows"]:
            if min(end, seconds) > start:
                tool_rows.append([video, start, min(end, seconds), score, "no"])
        clips = [(s, i) for i, s in enumerate(p["pred_saliency_scores"]) if (i + 1) * CLIP <= seconds]
        for score, i in sorted(clips, key=lambda c: (-c[0], c[1]))[:top]:
            tool_rows.append([video, i * CLIP, (i + 1) * CLIP, score, "yes"])

    for name, header, rows in (
        ("tool.csv", ["video", "start", "end", "score", "picked"], tool_rows),
        ("people.csv", ["video", "video_seconds", "person", "start", "end"], people_rows),
    ):
        with open(folder / name, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)
    return folder / "tool.csv", folder / "people.csv"


def keep_shared_videos(people):
    """Drop the videos with picks from fewer than two people."""
    return {v: e for v, e in people.items() if len(e["people"]) >= 2}


# ---------------------------------------------------------------- commands

def cmd_check(args):
    r = compare(read_tool(args.tool, args.top), read_people(args.people), args.overlap, args.shifts, args.seed)
    _finish(r, args, args.name)


def cmd_demo(args):
    folder = Path(args.data)
    download(folder)
    tool, people = convert_qvhighlights(folder)
    print("Scoring. This takes about a minute.", file=sys.stderr)
    r = compare(read_tool(tool), keep_shared_videos(read_people(people)), shifts=args.shifts, seed=args.seed)
    r["only_tool"] = []  # expected here: videos with too few people were dropped on purpose
    _finish(r, args, "Moment-DETR")


def _finish(r, args, name):
    text = report(r, name)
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
    check.add_argument("--top", type=_whole(1), default=5, help="how many rows count as picks when none are marked (5)")
    check.add_argument("--overlap", type=_overlap, default=0.5, help="share of the shorter pick that must overlap (0.5)")
    check.set_defaults(run=cmd_check)

    demo = sub.add_parser("demo", help="a real run: Moment-DETR against the QVHighlights raters")
    demo.add_argument("--data", default="demo-data", help="folder for the downloaded files (demo-data)")
    demo.set_defaults(run=cmd_demo)

    for p, shifts in ((check, 1000), (demo, 200)):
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
