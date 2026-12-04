# 10 Value estimate

Role play written by the engineer for the fictional Cedar Fork Wholesale. Every input is an
assumption stated here, with a range. Nothing below was measured at a real company.

| Input | Low | High | Why this range |
|---|---|---|---|
| Planners | 3 | 3 | from the discovery note |
| Minutes a planner spends on the morning review today | 60 | 120 | what the planning lead said in the role play |
| Share of that time the assistant removes, after the shadow stage | 25 percent | 50 percent | the agent gathers stock, demand and policy; the planner still decides |
| Working days a year | 240 | 250 | |
| Loaded cost of a planner hour | 40 dollars | 70 dollars | a range for warehouse planning roles, not a quote |

Time saved a year: 3 planners x (60 to 120 minutes) x (25 to 50 percent) x (240 to 250 days)
= 180 to 750 hours, worth about 7,200 to 52,500 dollars at the hourly range above.

Running cost at this scale: model tokens per question are recorded by the golden set run, and the
cloud bill is in 09-cost.md. Both are small against the low end of the range.

Not counted: fewer stockouts and less over ordering. They are likely the larger value, and the only
honest way to put a number on them is the quarter of measurement in the rollout plan.
