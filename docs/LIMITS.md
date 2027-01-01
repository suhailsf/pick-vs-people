# How it scores, and what the scores can't show

## How it scores

- **A match** is two moments that overlap by at least half of the shorter one. Change this with `--overlap`.
- **Random places** are the AI's own picks, moved together to a random place in the same video, 1,000 times (200 in the demo and in a ranking). The number, length and spacing of the picks stay the same, so an AI gains nothing by picking long clips.
- **Better than chance** means that at most 5 in 100 random placings did as well.
- **Can't tell** means that there are too few picks, or that people agree with each other too little, for a low score to mean anything. With fewer than 10 comparisons, the answer is always "can't tell".
- **Another person** is how often one person's picks match someone else's. People don't always agree either, so this is a more realistic goal than 100%.
- If no row says `yes` under `picked`, the 5 rows with the best `score` count as the picks. If there is no `score` either, the first 5 rows do. Change the 5 with `--top`.

## What no run can show

- **Views.** A clip that matches people's picks may still not get watched or shared.
- **Good moments that nobody picked.** They count as misses.
- **Small differences from a few videos.** Only big ones will show.
- **Shared starting points.** If the AI and the people both start their clips only at scene cuts, some matches come from the cuts, and the AI looks better than it is. In a made-up test where everyone picked from the same 13 starting points, a guessing tool passed as "better than chance" about 6 times in 10. Without shared starting points, it passed about 1 time in 20, as it should. So be careful with a result that only just passes.

## How the ranking works

- **Only shared videos count.** A video is left out when any of the tools has no picks in it.
- **Clearly ahead** means that so large a gap would be rare if all the tools were equally good. The test flips a coin for each video, 2,000 times, to see how large the gaps get by luck. It looks at all pairs together, so comparing many tools doesn't bring lucky winners. In made-up tests with 7 equally good tools, it named a winner in about 5 of 100 tries.
- **Not clearly ahead** doesn't mean equal. It means that these videos can't tell the two apart.
- **Likely range** is where a tool's score would fall 95 times in 100 with other videos like these. Two ranges can overlap when one tool is still clearly ahead, because both were scored on the same videos.
- **Fewer than 20 videos** never name a winner.

## About the result in the README

It was run on December 31, 2026, on 1,255 written searches in short clips from 457 YouTube videos. That is 6,275 picks by each model and 35,932 by people.

- **It is not about hooks.** The raters scored how well each 2-second clip fit a written search. Nobody asked what would make someone start watching.
- **The top four are too close to call.** UniVTG scored highest, 1 to 2 points above the next three. The test can't rule out luck for a gap of that size.
- **UniVTG may have had more training.** Its file has no label. Its scores are close to the version that its authors trained on millions of extra examples. Five of the other six record that they learned from the QVHighlights training videos alone. The file for Moment-DETR doesn't say.
- **The models practiced on ratings like these.** They learned from ratings that were collected the same way on other videos. A tool that never saw such ratings starts at a disadvantage.
- **The authors tuned on this set.** At least five of the seven files come from the training step that did best on these same 1,550 searches. That makes the models look a little better than they would on new videos.
- **One file per model.** Training the same model again gives slightly different picks. The ranges don't include that.
- **The models and the people picked different amounts.** A model's picks are its 5 best clips. A person's picks are all the clips they scored 4 out of 4, and the middle rater had 7. So the row for another person is only roughly comparable. The order of the seven models stays the same with 1, 3, 5, 7 or 10 picks each.
- **The raters are not named.** "Rater 1" may be a different person in each clip.
- **Some searches were left out.** Only those where at least two raters gave a 4 are in: 1,255 of 1,550.
- **The models are from 2021 to 2024 and the clips are short,** mostly 150 seconds. The result says nothing about today's clipping tools or about full films.
- **Found is not ranked.** The models' full lists cover most of each video, so having the good moments on them proves little.
