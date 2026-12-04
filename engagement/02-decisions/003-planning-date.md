# 003 The planner's today is the day after the last order in the data

Date: 2026-12-04.

Context: the public order history ended on 2026-04-30 when curated. Windows written as
CURRENT_DATE minus N days held only half the history they were meant to.

Decision: every analysis query takes an as_of date, the day after the last order (2026-05-01),
as a parameter. The orders table requires a partition filter, and a query parameter still lets
BigQuery prune partitions. In Toolbox tools, as_of is a secure parameter the application binds.

Also: orders is partitioned by month. Daily partitions over 2012 to 2026 would pass the 4,000
partition limit.
