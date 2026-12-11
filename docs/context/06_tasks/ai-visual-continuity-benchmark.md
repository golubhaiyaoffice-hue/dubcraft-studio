---
type: task
scope: ai-visual
updated: 2026-12-08
status: benchmark verified
---

# AI Visual continuity benchmark

This offline experiment covers AV-08. It used two consecutive source ranges from the earlier
pig-faced character and monk benchmark (local QA evidence).
Side-by-side outputs, source clips, scoring and telemetry (local QA evidence)

## What ran

B0010 and B0011 were scored. B0007–B0009 supplied model-generated context in chronological
order. Both models ran A with Visual Evidence V2 and current audio/video, B with the experimental
prompt, one preceding analysis and the model's character registry, and C with the experimental
prompt, three previous compact states, the registry and three separately timestamped predecessor
stills. Compact LFM3 states used bounded excerpts of prior model output when the model reached the
output cap before writing its state. The two branches shared only their model's warm-up prefix.
All four A responses matched the previous benchmark text.

WeMM used its native 4 FPS setting at 448×256, processing 120 frames per scored clip
(3.9911 actual FPS). LFM3's installed media path configured 2 FPS at 832×480 and returned
60 current-clip frames (about 1.995 FPS). Logs verified original audio and three extra encoded
images in each C request for each model. Video/audio inputs and sampling within each model were
fixed. All requests used a 32,768-token context and a 1,024-token maximum response to accommodate
the six requested sections. The historical run used 512. The scoring references were excluded
from all model inputs.

## Result

| Model | A | B | C |
| --- | --- | --- | --- |
| WeMM | 1/5 motion checks. Fall captured, rake incorrectly blamed. | 0/5. Prior events repeated, 2/2 capped. | 1/5. Main IDs retained. Fall recovered, rake again incorrectly blamed. |
| LFM3 | 1/5. Fallen monk and the most complete scene sequence. | 1/5. Fall described, incorrectly attributed to an axe. | 0/5. Prior scenes repeated, 2/2 capped. |

None identified either sequence of repeated slaps, the standing recoil or the final kick. Stable
IDs sometimes preserved a wrong identity or made an earlier character appear present in the next
block. The best clock correspondence was WeMM C's two rough clip-local matches. Neither model
returned reliable absolute source timestamps. A gave the best factual coverage overall. Keep
Visual Evidence V2 with current A/V as the comparison baseline. Treat any future compact identity
cue as a separate test before considering implementation. This benchmark changes prompt and
history together from A to B/C, and C changes both text history and image input.

WeMM averaged 12.13 / 15.32 / 14.16 s for A/B/C and peaked at 8,575 MiB dedicated board usage.
LFM3 averaged 5.30 / 7.15 / 7.55 s and peaked at 5,407 MiB. Peak figures are sampled GPU board
totals. All per-block token counts, memory samples and idle gaps are in the report.

## Check

The standalone runner (local QA evidence)
processed 18 final requests across both models, including six seed requests and 12 scored
responses. The final LFM3 B/C rerun handled Markdown table profiles and empty compact states.
Earlier LFM3 attempts are archived and excluded from scoring. The
report verifier (local QA evidence)
checked the media ranges, historical inputs, same-model sampling, image tokens and audio.
Both model workers exited. Native workflow wiring and owner acceptance remain open.
