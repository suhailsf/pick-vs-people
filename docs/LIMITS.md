# How it scores, and what the scores can't show

## How it scores

- **A match** is two moments that overlap by at least half of the shorter one. Change this with `--overlap`.
- **Random places** are the AI's own picks, moved together to a random place in the same video, 1,000 times (200 in the demo). The number, length and spacing of the picks stay the same, so an AI gains nothing by picking long clips.
- **Better than chance** means that at most 5 in 100 random placings did as well.
- **Can't tell** means that there are too few picks, or that people agree with each other too little, for a low score to mean anything. With fewer than 10 comparisons, the answer is always "can't tell".
- **Another person** is how often one person's picks match someone else's. People don't always agree either, so this is a more realistic goal than 100%.
- If no row says `yes` under `picked`, the 5 rows with the best `score` count as the picks. If there is no `score` either, the first 5 rows do. Change the 5 with `--top`.

## What no run can show

- **Views.** A clip that matches people's picks may still not get watched or shared.
- **Good moments that nobody picked.** They count as misses.
- **Small differences from a few videos.** Only big ones will show.
- **Shared starting points.** If the AI and the people both start their clips only at scene cuts, some matches come from the cuts, and the AI looks better than it is. In a made-up test where everyone picked from the same 13 starting points, a guessing tool passed as "better than chance" about 6 times in 10. Without shared starting points, it passed about 1 time in 20, as it should. So be careful with a result that only just passes.

## About the result in the README

It was run on December 31, 2026, on 1,255 written searches in short clips from 457 YouTube videos. That is 6,275 picks by the model and 35,932 by people.

- **It is not about hooks.** The raters scored how well each 2-second clip fit a written search. Nobody asked what would make someone start watching.
- **The model also had 93% of people's moments on its full list.** That sounds better than it is. Its lists cover about 71% of each video, so random lists of the same size would have had 71%.
- **The model and the people picked different amounts.** The model's picks are its 5 best clips. A person's picks are all the clips they scored 4 out of 4, and the middle rater had 7. So the last two rows are only roughly comparable.
- **The raters are not named.** "Rater 1" may be a different person in each clip.
- **Some searches were left out.** Only those where at least two raters gave a 4 are in: 1,255 of 1,550.
- **The model is from 2021 and the clips are short,** mostly 150 seconds. The result says nothing about today's clipping tools or about full films.
