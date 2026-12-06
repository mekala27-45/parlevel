# 011 Model choice: Flash-Lite matched Flash on the development questions

Date: 2026-12-06. Raw file: evidence/runs/model-comparison-*.json.

Setup: the 40 development questions, the same deployed agents, tools and verifier. The model is
chosen per session (state key model_id) and applied to every agent call by the model callback.
The Flash row is the development part of the golden run of 2026-12-06 00:49; the two Flash-Lite
rows ran right after it. Cost per question is agent tokens times the regional list price for each
model, an upper bound; the verifier's own model check runs on Flash in every row and is not in it.

| Model | Correct | Median s | p95 s | Mean tokens | Cost per question |
|---|---|---|---|---|---|
| gemini-3.8-flash | 39 of 40 | 13.5 | 186.5 | 7,265 | 0.0068 dollars |
| gemini-3.5-flash-lite | 40 of 40 | 10.0 | 33.0 | 4,492 | 0.0020 dollars |
| gemini-3.1-flash-lite | 40 of 40 | 13.1 | 59.6 | 4,162 | 0.0015 dollars |

What the numbers say: on these 40 questions the Flash-Lite tiers were as accurate, used fewer
tokens and cost a third or less per question. Forty questions is a small sample: one question is
2.5 points, and two Flash runs 26 minutes apart scored 59 and 56 of 60 on the full set.

Decision: release one stays on Flash for every role, because the held out 20 have only been run on
Flash. The next release moves the agents to gemini-3.5-flash-lite after a held out run on it agrees.
Its lower p95 also matters: the long Flash tail came from drafting runs that made many calls.

Not compared: an open model from Model Garden. Not attempted in this release.
