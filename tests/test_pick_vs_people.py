"""Run with: python -m unittest discover tests   (no internet needed)"""

import contextlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pick_vs_people as pvp  # noqa: E402
from pick_vs_people import Moment as M  # noqa: E402


def world(videos=12, people=3, seconds=300, same=True, seed=1):
    """Made-up people. With same=True they all pick the same three moments."""
    rng, out = random.Random(seed), {}
    for v in range(videos):
        shared = [M(s, s + 10) for s in sorted(rng.sample(range(0, seconds - 10, 20), 3))]
        out[f"v{v}"] = {"seconds": float(seconds), "people": {
            f"p{i}": shared if same else [M(s, s + 10) for s in rng.sample(range(0, seconds - 10, 20), 3)]
            for i in range(people)}}
    return out


def tool_from(people, listed_right, picks_right):
    """A made-up tool that lists or picks the people's moments, or the gaps next to them."""
    out = {}
    for v, e in people.items():
        right = next(iter(e["people"].values()))
        wrong = [M(m.start + 10, m.end + 10) for m in right]
        picks = right if picks_right else wrong
        out[v] = {"picks": picks, "listed": picks + (right if listed_right else [])}
    return out


class Reading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def file(self, text):
        path = Path(self.dir.name) / "x.csv"
        path.write_text(text, encoding="utf-8")
        return path

    def test_times(self):
        for text, want in (("95", 95), ("95.5", 95.5), ("1:35", 95), ("1:02:03", 3723), (" 0:05 ", 5)):
            self.assertEqual(pvp.parse_time(text), want)
        for text in ("", "soon", "1:75", "-3", "1:2:3:4", "nan", "inf"):
            with self.assertRaises(ValueError):
                pvp.parse_time(text)

    def test_marked_picks_win_over_scores(self):
        t = pvp.read_tool(self.file("video,start,end,score,picked\nA,0,5,1,yes\nA,10,15,99,no\n"))
        self.assertEqual(t["A"]["picks"], [M(0, 5)])
        self.assertEqual(len(t["A"]["listed"]), 2)

    def test_best_scores_are_the_picks_when_none_are_marked(self):
        t = pvp.read_tool(self.file("video,start,end,score\nA,0,5,1\nA,10,15,99\nA,20,25,\n"), top=1)
        self.assertEqual(t["A"]["picks"], [M(10, 15)])

    def test_first_rows_are_the_picks_without_scores(self):
        t = pvp.read_tool(self.file("Video,Start,End\nA,30,35\nA,10,15\n"), top=1)
        self.assertEqual(t["A"]["picks"], [M(30, 35)])

    def test_blank_sheet_lines_are_skipped(self):
        p = pvp.read_people(self.file("video,video_seconds,person,start,end\nA,60,Jo,1,5\nA,60,Jo,,\n"))
        self.assertEqual(p["A"]["people"], {"Jo": [M(1, 5)]})

    def test_mistakes_name_the_line(self):
        head = "video,video_seconds,person,start,end\n"
        for row, words in (
            ("A,60,Jo,5,1", "line 2: the end is not after"),
            ("A,60,Jo,1,90", "line 2: the pick ends after the video"),
            ("A,60,,1,5", "line 2: fill in both"),
            ("A,,Jo,1,5", "line 2: video length"),
            ("A,60,Jo,1,5\nA,70,Al,1,5", "line 3: two different lengths"),
        ):
            with self.assertRaisesRegex(pvp.InputError, words):
                pvp.read_people(self.file(head + row + "\n"))
        for text, words in (("video,start\nA,1\n", "missing column.*end"),
                            ("video,start,end,score\nA,1,5,high\n", "score is not a number"),
                            ("video,start,end,score\nA,1,5,nan\n", "score is not a number"),
                            ("video,start,end,picked\nA,1,5,maybe\n", "yes or no"),
                            ("video,start,end\n", "no picks")):
            with self.assertRaisesRegex(pvp.InputError, words):
                pvp.read_tool(self.file(text))


class Matching(unittest.TestCase):
    def test_half_of_the_shorter_one(self):
        self.assertTrue(pvp.is_match(M(0, 10), M(5, 15), 60))
        self.assertFalse(pvp.is_match(M(0, 10), M(6, 16), 60))
        self.assertTrue(pvp.is_match(M(0, 40), M(10, 14), 60))
        self.assertFalse(pvp.is_match(M(0, 10), M(10, 20), 60))

    def test_a_pick_that_goes_round_the_end(self):
        self.assertTrue(pvp.is_match(M(55, 65), M(0, 5), 60))
        self.assertTrue(pvp.is_match(M(55, 65), M(55, 60), 60))
        self.assertFalse(pvp.is_match(M(55, 65), M(10, 15), 60))

    def test_sliding_keeps_the_lengths(self):
        moved = pvp.slide([M(0, 10), M(50, 58)], 30, 60)
        self.assertEqual(moved, [M(30, 40), M(20, 28)])

    def test_scores_by_hand(self):
        people = [[M(0, 10), M(20, 30)], [M(0, 10), M(40, 50)]]
        picks = [M(0, 10), M(20, 30)]
        self.assertEqual(pvp.chosen_score(picks, people, 60), 0.75)
        self.assertEqual(pvp.found_score(picks, people, 60), 0.75)
        self.assertEqual(pvp.people_score(people, 60), 0.5)
        self.assertIsNone(pvp.people_score(people[:1], 60))


class Verdicts(unittest.TestCase):
    def run_it(self, tool, people):
        return pvp.compare(tool, people, shifts=300)

    def test_perfect_tool(self):
        people = world()
        r = self.run_it(tool_from(people, True, True), people)
        self.assertEqual((r["found"]["verdict"], r["chosen"]["verdict"]), (pvp.BETTER, pvp.BETTER))
        self.assertEqual(r["chosen"]["score"], 1.0)
        self.assertIn("about as well as another person", pvp.what_it_means(r))

    def test_finds_well_but_chooses_badly(self):
        people = world()
        r = self.run_it(tool_from(people, True, False), people)
        self.assertEqual((r["found"]["verdict"], r["chosen"]["verdict"]), (pvp.BETTER, pvp.NOT_BETTER))
        self.assertIn("Work on the choosing", pvp.what_it_means(r))
        self.assertTrue(r["per_video"][0]["passed_over"])

    def test_never_finds_them(self):
        people = world()
        r = self.run_it(tool_from(people, False, False), people)
        self.assertEqual((r["found"]["verdict"], r["chosen"]["verdict"]), (pvp.NOT_BETTER, pvp.NOT_BETTER))
        self.assertTrue(r["per_video"][0]["never_found"])

    def test_one_pick_is_too_few(self):
        people = {"v": {"seconds": 300.0, "people": {"a": [M(0, 10)], "b": [M(100, 110)]}}}
        r = self.run_it({"v": {"picks": [M(200, 210)], "listed": [M(200, 210)]}}, people)
        self.assertEqual((r["found"]["verdict"], r["chosen"]["verdict"]), (pvp.CANNOT_TELL, pvp.CANNOT_TELL))

    def test_one_lucky_pick_proves_nothing(self):
        people = {"v": {"seconds": 300.0, "people": {"a": [M(200, 210)], "b": [M(200, 210)]}}}
        r = self.run_it({"v": {"picks": [M(200, 210)], "listed": [M(200, 210)]}}, people)
        self.assertEqual((r["found"]["verdict"], r["chosen"]["verdict"]), (pvp.CANNOT_TELL, pvp.CANNOT_TELL))

    def test_one_person_is_not_enough_to_say_no(self):
        people = world(people=1)
        r = self.run_it(tool_from(people, False, False), people)
        self.assertEqual(r["chosen"]["verdict"], pvp.CANNOT_TELL)
        self.assertIn("Ask at least two more", pvp.what_it_means(r))

    def test_picking_the_whole_video_earns_nothing(self):
        people = world()
        everything = {v: {"picks": [M(0, 300)], "listed": [M(0, 300)]} for v in people}
        r = self.run_it(everything, people)
        self.assertEqual(r["chosen"]["score"], 1.0)
        self.assertNotEqual(r["chosen"]["verdict"], pvp.BETTER)
        self.assertNotEqual(r["found"]["verdict"], pvp.BETTER)

    def test_a_guessing_tool_rarely_passes(self):
        """Guesses should be called better than chance about 1 time in 20."""
        rng, passed = random.Random(3), 0

        def guess():
            return [M(s, s + rng.uniform(5, 25)) for s in (rng.uniform(0, 270) for _ in range(3))]

        for seed in range(100):
            people = {v: {"seconds": 300.0, "people": {p: guess() for p in "abc"}} for v in "123456"}
            tool = {v: {"picks": g, "listed": g} for v, g in ((v, guess()) for v in people)}
            passed += pvp.compare(tool, people, shifts=100, seed=seed)["chosen"]["verdict"] == pvp.BETTER
        self.assertLessEqual(passed, 12)

    def test_same_seed_same_numbers(self):
        people = world(same=False)
        tool = tool_from(people, True, True)
        self.assertEqual(self.run_it(tool, people), self.run_it(tool, people))

    def test_names_that_do_not_match(self):
        with self.assertRaisesRegex(pvp.InputError, "names match"):
            pvp.compare({"other": {"picks": [M(0, 1)], "listed": [M(0, 1)]}}, world())


def mixed_tool(people, right_share, rng):
    """A made-up tool that picks each of a person's moments with this chance, or the gap next to it."""
    out = {}
    for v, e in people.items():
        moments = next(iter(e["people"].values()))
        picks = [m if rng.random() < right_share else M(m.start + 10, m.end + 10) for m in moments]
        out[v] = {"picks": picks, "listed": picks}
    return out


class Ranking(unittest.TestCase):
    def rank(self, tools, people, **more):
        return pvp.rank(tools, people, shifts=100, rounds=500, **more)

    def test_a_clear_order(self):
        people, rng = world(videos=60), random.Random(4)
        r = self.rank({"low": mixed_tool(people, 0.2, rng), "high": mixed_tool(people, 0.8, rng),
                       "none": mixed_tool(people, 0.0, rng)}, people)
        self.assertEqual([row["name"] for row in r["rows"]], ["high", "low", "none"])
        self.assertEqual([row["ahead_of"] for row in r["rows"]], [["low", "none"], ["none"], []])
        self.assertEqual(r["another_person"]["ahead_of"], ["high", "low", "none"])
        text = pvp.rank_report(r)
        self.assertIn("**high matches people best.**", text)
        self.assertIn("better than every tool", text)
        self.assertIn("Not shown to be better than random places: none.", text)

    def test_scores_are_the_same_as_in_check(self):
        people, rng = world(videos=30, same=False), random.Random(5)
        tools = {"a": mixed_tool(people, 0.7, rng), "b": mixed_tool(people, 0.4, rng)}
        r = self.rank(tools, people)
        for row in r["rows"]:
            alone = pvp.compare(tools[row["name"]], people, shifts=100)
            self.assertAlmostEqual(row["score"], alone["chosen"]["score"])
            self.assertAlmostEqual(r["another_person"]["score"], alone["another_person"])

    def test_the_same_tool_twice_is_a_tie(self):
        people = world(videos=30)
        tool = mixed_tool(people, 0.5, random.Random(6))
        r = self.rank({"a": tool, "b": tool}, people)
        self.assertEqual([row["ahead_of"] for row in r["rows"]], [[], []])
        self.assertIn("can't separate it from b", pvp.rank_report(r))

    def test_few_videos_name_no_winner(self):
        people, rng = world(videos=pvp.ENOUGH_TO_RANK - 1), random.Random(7)
        r = self.rank({"good": mixed_tool(people, 1.0, rng), "bad": mixed_tool(people, 0.0, rng)}, people)
        self.assertEqual(r["rows"][0]["ahead_of"], [])
        self.assertIsNone(r["rows"][0]["range"])
        self.assertIn("Can't tell which tool is best", pvp.rank_report(r))

    def test_equal_tools_rarely_get_a_winner(self):
        """With five equally good tools, any winner at all should be called about 1 time in 20."""
        rng, wrong = random.Random(8), 0
        for seed in range(100):
            people = world(videos=pvp.ENOUGH_TO_RANK, people=1, seed=seed)
            scores = {n: [sum(rng.random() < 0.5 for _ in range(5)) / 5 for _ in people] for n in "abcde"}
            _, ahead = pvp._gaps(list(scores), scores, [[i] for i in range(len(people))], random.Random(seed), 300)
            wrong += any(ahead.values())
        self.assertLessEqual(wrong, 12)

    def test_copies_of_one_video_are_not_new_evidence(self):
        """Forty copies of each of 5 videos are still 5 videos."""
        people = {f"{v} #{i}": e for v, e in world(videos=5).items() for i in range(40)}
        rng = random.Random(9)
        tools = {"good": mixed_tool(people, 0.9, rng), "bad": mixed_tool(people, 0.1, rng)}
        self.assertEqual(self.rank(tools, people)["rows"][0]["ahead_of"], ["bad"])
        r = self.rank(tools, people, group=lambda v: v.split(" ")[0])
        self.assertEqual((r["drawn_as"], r["rows"][0]["ahead_of"]), (5, []))

    def test_only_videos_that_every_tool_has(self):
        people, rng = world(videos=30), random.Random(10)
        a, b = mixed_tool(people, 0.5, rng), mixed_tool(people, 0.5, rng)
        del b["v3"]
        r = self.rank({"a": a, "b": b}, people)
        self.assertEqual((r["videos"], r["left_out"]), (29, ["v3"]))
        self.assertIn("Left out, because not every tool has picks there: v3.", pvp.rank_report(r))

    def test_longer_picks_come_with_a_warning(self):
        people = world(videos=30)
        long = {v: {"picks": [M(0, 150)], "listed": [M(0, 150)]} for v in people}
        text = pvp.rank_report(self.rank({"long": long, "short": mixed_tool(people, 0.5, random.Random(11))}, people))
        self.assertIn("chance alone gives them", text)

    def test_one_person_has_no_other_person(self):
        people, rng = world(videos=30, people=1), random.Random(12)
        r = self.rank({"a": mixed_tool(people, 0.9, rng), "b": mixed_tool(people, 0.1, rng)}, people)
        self.assertIsNone(r["another_person"])
        self.assertNotIn("| Another person |", pvp.rank_report(r))

    def test_mistakes(self):
        people = world()
        tool = mixed_tool(people, 0.5, random.Random(13))
        for tools, words in (({"a": tool}, "at least two"), ({"a": tool, pvp.PERSON: tool}, "another name"),
                             ({"a": tool, "b": {"x": tool["v0"]}}, "names match")):
            with self.assertRaisesRegex(pvp.InputError, words):
                self.rank(tools, people)

    def test_places(self):
        self.assertEqual([pvp._places(x) for x in ([5, 6, 7], [6, 7], [3, 5, 6], [2])], ["5 to 7", "6, 7", "3, 5, 6", "2"])


class Commands(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pvp.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_the_sample(self):
        with tempfile.TemporaryDirectory() as d:
            saved = Path(d) / "r.json"
            code, out, _ = self.run_cli("check", str(ROOT / "examples/sample_tool.csv"),
                                        str(ROOT / "examples/sample_people.csv"), "--json", str(saved))
            self.assertEqual(code, 0)
            self.assertIn("Work on the choosing", out)
            self.assertEqual(json.loads(saved.read_text())["videos"], 2)

    def test_ranking_two_files(self):
        tool, people = str(ROOT / "examples/sample_tool.csv"), str(ROOT / "examples/sample_people.csv")
        code, out, _ = self.run_cli("rank", people, f"First={tool}", tool)
        self.assertEqual(code, 0)
        self.assertIn("| First |", out)
        self.assertIn("| sample_tool |", out)
        code, _, err = self.run_cli("rank", people, tool, tool)
        self.assertEqual(code, 2)
        self.assertIn("Two tools are called 'sample_tool'", err)

    def test_a_missing_file_is_a_plain_message(self):
        code, _, err = self.run_cli("check", "nowhere.csv", "nowhere.csv")
        self.assertEqual(code, 2)
        self.assertIn("nowhere.csv: cannot be read", err)

    def test_blank_sheet(self):
        code, out, _ = self.run_cli("sheet", "--video", "Spring=7:44", "--video", "Other", "--picks", "2")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[1], "Spring,7:44,,,")
        self.assertEqual(out.splitlines()[3], "Other,,,,")
        self.assertEqual(len(out.splitlines()), 5)


class RealData(unittest.TestCase):
    def test_conversion_on_a_tiny_made_up_file(self):
        person = {"qid": 7, "vid": "abc", "duration": 10, "relevant_clip_ids": [1, 2],
                  "saliency_scores": [[4, 4, 1], [4, 0, 2]]}
        tool = {"qid": 7, "pred_relevant_windows": [[0, 12, 0.9]],
                "pred_saliency_scores": [0.1, 0.9, 0.3, 0.2, 0.0, 5.0]}  # the sixth clip is past the end
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "people.jsonl").write_text(json.dumps(person) + "\n")
            (d / "Some model.jsonl").write_text(json.dumps(tool) + "\n")
            t, p = pvp.convert_model(d, "Some model", top=2), pvp.convert_people(d)
            got, people = pvp.read_tool(t), pvp.read_people(p)
        self.assertEqual(got["abc #7"]["picks"], [M(2, 4), M(4, 6)])
        self.assertIn(M(0, 10), got["abc #7"]["listed"])
        self.assertEqual(people["abc #7"]["people"], {"rater 1": [M(2, 4), M(4, 6)], "rater 2": [M(2, 4)]})

    def test_a_changed_download_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("people", *pvp.QVH_MODELS):
                (Path(d) / f"{name}.jsonl").write_text("{}\n")
            with self.assertRaisesRegex(pvp.InputError, "not the file"):
                pvp.download(Path(d), list(pvp.QVH_MODELS))

    def test_every_source_is_pinned(self):
        for where, digest in (pvp.QVH_PEOPLE, *pvp.QVH_MODELS.values()):
            self.assertRegex(where, r"^[^/]+/[^/]+/[0-9a-f]{40}/.+\.jsonl$")
            self.assertRegex(digest, r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
