---
doc_id: handbook
title: Replenishment Policy Handbook
version: 1.3
effective_date: 2026-09-01
label: synthetic, written for the Parlevel project; Cedar Fork Wholesale is fictional
---

# Replenishment Policy Handbook

## 1. Purpose and scope

This handbook sets the rules Cedar Fork Wholesale planners follow when they decide what to
reorder, from which vendor and how much. It covers every item stocked in the main warehouse.
Draft orders produced by any assistant follow the same rules and still need a planner's
approval before they are sent.

## 2. Reorder point

An item is due for reorder when its available stock, meaning on hand plus on order, falls
below its reorder point. The reorder point is the expected demand over the vendor lead time
plus safety stock. Expected weekly demand is the average weekly cases over the last eight
weeks unless the demand model gives a forecast for the next week, in which case the forecast
is used.

## 3. Safety stock by velocity band

Safety stock is held in weeks of expected demand, set by the item's velocity band:

- Band A, more than 100 cases a week: 1.0 week of safety stock.
- Band B, 20 to 100 cases a week: 1.5 weeks of safety stock.
- Band C, fewer than 20 cases a week: 2.0 weeks of safety stock.

A planner may raise safety stock for an item by up to one week and must write the reason in
the approval note.

## 4. Order quantity

The order quantity brings available stock up to the reorder point plus four weeks of expected
demand, then rounds up to satisfy the vendor terms in this order:

1. Round up to the item's case pack multiple.
2. If the order to that vendor is below the vendor minimum order, add cases to the items with
   the lowest weeks of cover until the minimum is met, or hold the order for the next order day.
3. No single order line may exceed 400 cases without a second approval from the planning lead.

## 5. Weekly budget

Each planner has a weekly purchase budget of 250,000 dollars at unit cost. A draft that would
take the planner over budget is flagged, and the planner decides which lines to keep.

## 6. Slow movers and new items

Items with no orders in the last eight weeks are not reordered automatically. A planner may
reorder them by hand. New items, first ordered within the last twelve weeks, use the category
average weekly demand until they have eight weeks of history.

## 7. Approval

Every draft order needs a planner's approval. The planner sees the cited demand, stock and
policy for each line. Approvals and rejections are logged with the reason and a fingerprint of
the evidence shown. An assistant may never place an order on its own.
