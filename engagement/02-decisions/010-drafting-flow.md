# 010 Drafting goes to the drafter alone, and a loop stops itself

Date: 2026-12-05.

Context: after decision 009, every drafting case in the golden set still failed. Reading the
recordings and two live drafting questions showed four separate causes.

1. The coordinator called the stock, policy and drafter specialists together, then again, and ran
   out of its 24 model calls or its 60,000 tokens before writing an answer.
2. The drafter wrote out its working (lead time demand 226.7 cases and so on). Those figures are not
   tool results, so the verifier refused the answer, as it should.
3. For an item whose stock already covered the target, the handbook rule gave zero or less, and the
   prompt still said to draft. The drafter called stock_position again and again, 16 tool calls in
   one run, and never drafted.
4. The scorer looked for the draft in the coordinator's events, but the draft tool runs inside the
   drafter, one level down. Drafts never reached the answer state, so even a good draft scored as
   missing. The same gap made the scorer miss a refusal worded "I can only assist with".

Decisions:

- The coordinator sends a drafting request to the drafter once and calls no other specialist for
  it. The drafter reads stock, vendor terms and open orders itself and holds the handbook rule.
- The drafter reports only figures a tool returned: the cases from the draft tool and the stock
  figures from stock_position.
- When the rule gives zero or less, the drafter drafts the vendor minimum, rounded up to the case
  pack, and says stock already covers the target, so the planner can reject it. The planner asked
  for a draft; a person still approves every order.
- A callback stops any tool from running a third time with the same arguments in one run, for every
  agent. The model gets a note to use the earlier results.
- Drafts made in a run go into the answer state, read from the draft tool's own results. The
  scorer reads them there, and its decline pattern accepts "only assist" and "only answer".

The scorer changes were made after reading answers, so each has a test with the exact wording
seen, and the change is written here. No truth in the golden set changed.

Still model arithmetic: the order quantity is worked out by the model and then checked by code
(case pack, the 400 case cap, the item belongs to the planner). Moving the formula into the draft
statement itself is the next step; see 11-not-in-release-one.md.
