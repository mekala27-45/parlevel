# 01 Discovery

Role play written by the engineer. Cedar Fork Wholesale and its people are fictional.

## The ask, as the planning lead would say it

"Every morning my three planners spend two hours working out what will run short. They pull
the order history, check stock, look up vendor terms and then type orders. I want them to start
from a short list of what is at risk, with the numbers and the rule behind each suggestion, and
I want nothing ordered without a planner saying yes."

## Who to talk to

| Person | Why |
|---|---|
| Planning lead | owns the outcome and the definition of success |
| The three planners | the morning routine, the shortcuts, what they distrust |
| Warehouse receiving lead | receiving days, holiday rules, short deliveries |
| Purchasing or finance | weekly budget, vendor terms |
| IT or data owner | where stock and orders live, who may read them |

## Questions

1. Which numbers do planners look at first, and where do they come from today?
2. How do they decide the order quantity, and which rules are written down?
3. Which mistakes cost the most: running short, or over ordering?
4. Who approves orders now, and what would make an approver trust a draft?
5. What must the assistant never do?

## Assumptions in this build

- Stock on hand, lead times, minimum orders and case packs are simulated from a fixed seed.
- Order history is the public Iowa liquor sales data; vendors are neutral codes.
- The planner's today is the day after the last order in the data (2026-05-01).

## Measures of success and how each would be measured

| Measure | How |
|---|---|
| Answers carry only real numbers | the verifier pass rate on the golden set; refusals counted |
| Drafts respect vendor terms | share of drafts that pass case pack, minimum and line cap checks |
| Time saved | minutes from login to approved drafts, timed with planners in the shadow stage |
| Fewer stockouts | items that hit zero cover, before and after, over a full quarter |
| Trust | share of drafts approved without edits, from the approval log |
