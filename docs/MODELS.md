# Where each model's picks came from

No model was run for this. Each one's authors published its output for the same 1,550 searches, and the demo downloads those files. The exact file and version are in `QVH_MODELS` in `pick_vs_people.py`, and the demo stops if a file has changed.

To check that each file is what it seems, we worked out a standard score from it, called Hit@1, and compared that with the score its authors recorded beside it. Six of the seven match to the last digit.

| Model | Year | Project | Searches scored | Hit@1, worked out here | Hit@1, recorded by the authors |
|---|---:|---|---:|---:|---:|
| UniVTG | 2023 | [showlab/UniVTG](https://github.com/showlab/UniVTG) | 1,255 | 67.42 | none beside the file |
| CG-DETR | 2023 | [wjun0830/CGDETR](https://github.com/wjun0830/CGDETR) | 1,255 | 66.71 | 66.71 |
| TR-DETR | 2024 | [mingyao1120/TR-DETR](https://github.com/mingyao1120/TR-DETR) | 1,255 | 64.77 | 64.77 |
| QD-DETR | 2023 | [wjun0830/QD-DETR](https://github.com/wjun0830/QD-DETR) | 1,255 | 64.13 | 64.13 |
| TaskWeave | 2024 | [EdenGabriel/TaskWeave](https://github.com/EdenGabriel/TaskWeave) | 1,255 | 63.68 | 63.68 |
| EaTR | 2023 | [jinhyunj/EaTR](https://github.com/jinhyunj/EaTR) | 1,255 | 57.87 | 57.87 |
| Moment-DETR | 2021 | [jayleicn/moment_detr](https://github.com/jayleicn/moment_detr) | 1,255 | 55.55 | 55.55 |

Hit@1 covers all 1,550 searches. It is how often a model's single best clip is one that any rater gave 4 out of 4. It is not the score in the README.

- **UniVTG:** the file is in the project's folder for drawing charts, with no label or score. Its authors list 68.77 for the version trained on extra data and 61.81 for the one without. This file is closer to the first, but it matches neither.
- **QD-DETR, CG-DETR and TaskWeave** published more than one version. We used the main one that works from pictures without sound. For TaskWeave, that is the version made for picking highlights.
- **Licenses:** all seven projects are under the MIT license. The files also repeat the written searches, which are under CC BY-NC-SA 4.0. So the demo downloads the files and doesn't include them here.

## Not tested

- **VideoLights:** its authors published a file of picks, but we couldn't download it.
- **UVCOM, FlashVTG, LLMEPET, SG-DETR and BAM-DETR:** we found no picks for these searches in their projects on December 31, 2026. Testing them means running the models.
