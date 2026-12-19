# 014 The draft statement works out the order quantity

Date: 2026-12-12. Built with billing off, so it is tested on the Spanner emulator only.

Context: after decision 010 the drafter worked out the order quantity from its prompt, and code
checked the result (case pack, the 400 case cap, the item belongs to the planner). That was the
last number the model chose. A model can get the arithmetic wrong and still pass those checks,
for example 200 cases where the rule gives 250.

Decision: create_draft_order no longer takes a number of cases. Its statement in
parlevel/tools/tools-write.yaml reads stock, demand, lead time, minimum order and case pack from
Spanner and applies the handbook rule in SQL: bring available stock up to lead time demand plus
safety stock for the velocity band plus four weeks, round up to the case pack, stop at 400. When
stock already covers the target, the draft is the vendor minimum rounded up to the case pack.

- parlevel/quantity.py holds the same rule in Python. The fixture draft tool uses it.
- tests/test_toolbox.py drafts eleven made up items on the emulator, covering each velocity band,
  both band edges, covered stock, zero demand, the cap and an exact pack multiple, and checks that
  the statement and the Python rule give the same cases.
- The draft callback drops any number of cases the model sends. It still refuses a draft before
  stock_position has been read for the item, and after a planted instruction.
- The drafter prompts no longer carry the rule. The drafter reports the cases the tool returned.
- The check after drafting (case pack, the cap) stays as a second line.

Not yet known: how Gemini behaves with the shorter drafter prompt. The drafting cases of the
golden set need a run on Google Cloud before this goes live (ops task run-evals after deploy-core).
