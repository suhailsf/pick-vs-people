# pick-vs-people

This tool checks whether an AI picks the same moments in a video that people pick.

For example, an AI tool watches a film and picks five clips. Ana watches the same film and picks five too. Two of the AI's clips are moments that Ana also picked, so the AI matched Ana 2 times out of 5, or 40%. The tool does this for every person and every video, then compares the score with random picks.

It also shows what to fix. Either the AI never found the good moments, or it found them and picked the wrong ones.

## A real result

An AI model from 2021, [Moment-DETR](https://github.com/jayleicn/moment_detr), compared with people who rated the same video clips:

| Who picked | Picks that match a person's |
|---|---:|
| Random places | 16% |
| The opening seconds | 13% |
| Evenly spaced | 16% |
| **Moment-DETR** | **41%** |
| Another person | 60% |

The AI did much better than random picks, but not as well as another person.

**What this result doesn't show:** these people judged whether a clip fit a written search, like "a man talking from a beach". Nobody asked them which clip would make someone want to watch. More limits are in [docs/LIMITS.md](docs/LIMITS.md).

## Try it

You need Python (tested on 3.11, 3.12 and 3.13). There is nothing else to install, and no account or API key.

```
git clone https://github.com/suhailsf/pick-vs-people.git
cd pick-vs-people
python3 pick_vs_people.py demo
```

This makes the table above in about a minute. It downloads two small data files (3 MB) and no video.

## Use it on your own videos

You need two spreadsheets, saved as CSV files.

**1. The AI's picks.** List every moment it considered, and write `yes` beside the ones it picked in the end.

```
video,start,end,picked
My film,0:05,0:15,yes
My film,2:10,2:20,no
```

**2. People's picks.** Ask at least three people. Each person picks alone, before seeing what the AI picked. [docs/COLLECT.md](docs/COLLECT.md) has a message you can send them and four free films to start with.

```
video,video_seconds,person,start,end
My film,7:44,Ana,2:11,2:21
```

**3. Compare them.**

```
python3 pick_vs_people.py check ai.csv people.csv
```

The report starts with the answer:

```
**Chosen:** no better than chance. **Found:** better than chance.

The tool finds the good moments and then chooses the wrong ones. Work on the choosing.
```

- **Found** means that the moments people picked were somewhere on the AI's full list.
- **Chosen** means that the AI's final picks were moments people picked.
- If there are too few picks to know, the report says "can't tell".

To see a full report now, run it on the two files in `examples/`. The picks in them are made up.

## Use it in Claude Code

```
git clone https://github.com/suhailsf/pick-vs-people.git ~/.claude/skills/pick-vs-people
```

Then ask: "Check whether my AI picks the same video moments that people pick."

## Credits

The code is under the [MIT license](LICENSE). The people's ratings and the AI's output in the demo come from [QVHighlights](https://github.com/jayleicn/moment_detr) by Jie Lei, Tamara L. Berg and Mohit Bansal. The ratings are under CC BY-NC-SA 4.0, which doesn't allow commercial use, so the demo downloads them from the authors instead of including them here.
