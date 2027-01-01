---
name: pick-vs-people
description: Tests whether an AI tool picks the same video moments that people pick. Use when someone wants to check, score or compare an AI clipper, highlight finder or clip-picking prompt against real people's choices, asks whether its picks are better than chance, or wants to know which of several tools matches people best.
---

# pick-vs-people

Compare an AI tool's picks from a video with picks made by real people. `pick_vs_people.py`, in this folder, does all the scoring. Run the commands from this folder, or give the full path to the script. Never work out the scores yourself.

## Steps

1. **Find the people's picks first.** You need a CSV with `video,video_seconds,person,start,end`. If there is none, stop here: print a blank sheet with `python3 pick_vs_people.py sheet --video "NAME=LENGTH"`, point the user to `docs/COLLECT.md`, and say that real people have to fill it in.
2. **Get the tool's picks.** You need a CSV with `video,start,end`, plus `score` and `picked` when the tool gives them. Turn the tool's own output into this shape without changing any time. Include the moments it considered and dropped, with `picked` set to `no`, or the "found" score means nothing.
3. **If you are the tool being tested,** make your picks before you open the people's file. If you have already seen it, say so and don't run the test.
4. **Run it:** `python3 pick_vs_people.py check TOOL.csv PEOPLE.csv`
5. **Report:** give both verdicts, the table and the "what it means" line as printed. Then name one thing to fix: the finding, the choosing, or the amount of data.

## Several tools

Make one CSV per tool, all from the same videos, and run `python3 pick_vs_people.py rank PEOPLE.csv "NAME=TOOL.csv" "NAME=TOOL.csv"`. Report the first line and the whole table. Call one tool better than another only when the "Clearly ahead of place" column says so. A higher percentage alone is not enough.

## Rules

- Never invent, guess or fill in a person's pick. Picks you made are not people's picks.
- If the verdict is "can't tell", say that. Don't read a trend into it.
- Never change `--overlap`, `--top` or the files after seeing a result in order to get a better one. If the user wants another setting, report both results.
- Don't say that a good score means more views. The test can't show that.
- The files in `examples/` are made up. Never present their result as real.
