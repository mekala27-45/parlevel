# 013 Single agent against the multi agent design: the single agent won

Date: 2026-12-06. Raw file: evidence/runs/single-vs-multi-20261206T0205.json.

Setup: the 40 development questions on Gemini 3.8 Flash through the deployed agent. The single
agent holds every read tool and the draft tool, with the drafter's checks on the draft tool and the
same verifier. The multi agent row is the development part of the golden run of 2026-12-06 00:49.

| Design | Correct | Read questions | Median s | p95 s | Mean tokens | Cost per question |
|---|---|---|---|---|---|---|
| coordinator and four specialists | 39 of 40 | 32 of 33 | 13.5 | 186.5 | 7,265 | 0.0068 dollars |
| single agent | 40 of 40 | 33 of 33 | 9.8 | 61.5 | 6,278 | 0.0057 dollars |

History: the first single agent run had no draft tool and failed every drafting case, which
measured the missing tool, not the design. The second had the tool and lost two drafting runs to a
tool that raised and ended the run; a callback now turns such an error into a result the model
reads. The row above is the third run. The multi agent row predates that callback.

What the numbers say: with nine tools, one agent answers as well, faster and cheaper. Each
specialist call costs a model turn to hand over and another to hand back, and the coordinator
sometimes asks twice.

What the numbers do not say: the multi agent design keeps the write tool in one agent whose
instructions are only about drafting, and gives each specialist only its own tools. A planted
instruction read by the policy specialist cannot reach a write tool in that design. In the single
agent the write tool sits next to every read, and only the callbacks stand in between.

Decision: release one keeps the multi agent design, because the injection tests were built around
it and the held out questions have only run on it. The next release tries the shape the numbers
point to: one agent for every read question, and the drafter kept separate as the only holder of
the write tool. It goes through the full golden set and the injection tests before it ships.
