# 008 Gemini 3.8 Flash for every role, for now

Date: 2026-12-05.

Context: the plan put specialists on Flash-Lite to save tokens. On the free trial, every Gemini 3.8
call failed with 403 "Access requires an eligible paid billing account". After the billing
upgrade, the coordinator's Flash calls worked but the specialists' gemini-3.5-flash-lite calls
still returned the same 403 (runtime logs, 2026-12-05).

Decision: every agent and the verifier's model check run on gemini-3.8-flash for this release.

Correction, same day: a probe about 20 minutes after the upgrade (ops task model-probe) got answers
from gemini-3.8-flash, gemini-3.5-flash-lite and gemini-3.1-flash-lite, three times each, with and
without a tool. The Flash-Lite 403 was the upgrade still spreading, not a model restriction. Flash
stays for this release; the model comparison is where Flash-Lite earns its place back.

Cost: Flash is 0.75 dollars per million input tokens against 0.30 for 3.5 Flash-Lite (pricing page,
2026-12-04). At this project's volume the difference is cents.

Also from Phase 2: the training job and the endpoint run our own code in the public python image
and install pinned packages at start, so train and serve use the same scikit-learn (1.9.1). The
plan listed LightGBM; the gradient boosting candidate is scikit-learn's HistGradientBoostingRegressor,
which keeps the model loadable by the same serving code.
- Correction: decision 011 compares the tiers on the development questions; Flash-Lite matched Flash there.
