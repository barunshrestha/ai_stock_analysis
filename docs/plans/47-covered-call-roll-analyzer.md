# Implementation Plan: Covered Call Roll Analyzer

- **Issue:** [#47 Covered Call Roll Analyzer](https://github.com/barunshrestha/ai_stock_analysis/issues/47)
- **Branch:** `47-covered-call-roll-analyzer`
- **Status:** Approved and implemented

## 1. Goal

Add a Roll Analyzer beside the Covered Call Screener. For each open covered call it flags when a review is due, compares holding or assignment, buying to close, and rolling, and ranks roll candidates.

The tool only analyzes. It never places orders. "Record roll" saves a trade the user already made at their broker.

## 2. Decisions to review

The issue leaves these open. Each row is the proposed default.

| # | Topic | Proposal |
|---|---|---|
| 1 | Where positions live | Extend the existing options journal. Each call stays an `options_trades` row, and new tables add account, shares, cost basis, goal, fees, and the roll chain. Existing covered calls can be linked, and rolls appear in the journal and P&L dashboard. |
| 2 | Scoring for "willing to sell" | Use the income scoring. "Keep shares" uses defensive and "maximize income" uses income. The user can switch the scoring mode for one analysis. |
| 3 | Fees | Adjustable fee per contract per leg, default **$0.65**. A roll has two legs, so total fees = fee × 2 × contracts. |
| 4 | Debit rolls | Both limits apply: net credit at mid ≥ minimum, and debit ratio ≤ maximum. A debit with no strike gain is rejected. |
| 5 | Same-expiration rolls (days added = 0) | Annualized figures stay blank. For scoring only, per-day components divide by the days remaining to expiration (minimum 1). |
| 6 | Old call with a zero bid | The zero-bid rule applies to new calls. The current call is still priced when its ask is above zero, because near-worthless calls often have no bid. |
| 7 | Undeclared dividends | Yahoo often has only the last ex-dividend date, and none for ETFs. Project the next date from dividend history and label it estimated. |
| 8 | Stale quotes | The screener has no stale-quote rule today. Add a warning when the stock price is older than the previous trading day, and flag a contract whose last trade is more than 5 trading days old. Neither removes candidates. |
| 9 | Score ranges | The fixed ranges in section 7. They can be tuned after trying real positions. |

## 3. What exists today

| Area | Current state | Effect on the plan |
|---|---|---|
| Screener (`backend/services/cc_scan_service.py`) | Frozen filter dataclass, three presets, validation, per-component score points, `scanned_at` timestamp, delayed-quote disclaimer. | Reuse the pattern and the delta helpers. |
| Screener scoring | Scores are relative to the other candidates in the same scan. | Roll scoring needs its own fixed-range normalization. |
| Screener filters | Has delta, strike distance, IV, and downside filters. Has no IV rank, market cap, or uptrend filter. | Roll filters are a separate type and apply none of these. |
| Options chain (`options_chain_service.py`) | Returns the raw Yahoo frame, including `contractSymbol`, `contractSize`, and `lastTradeDate`. Chains are not cached. | Add a 60-second cached fetch for the analyzer. |
| Contract lookup | `find_call_at_strike` picks the nearest strike and can fall back to the last trade. | The analyzer requires an exact strike and real bid/ask. |
| Events | `get_upcoming_events` returns earnings and ex-dividend dates only. | Add the estimated-earnings flag and dividend amount. |
| Ex-dividend dates | Yahoo timestamps are UTC midnight and are converted in local time, so they can show one day early. | Parse in UTC in the new code path. |
| Journal | `net_credit_debit`, `premium_per_contract`, and `close_net_per_contract` hold per-share prices despite their names. Editing a trade recreates its legs. | Link new data to the trade id. |
| Portfolio | Stores symbols only. | Shares and cost basis are entered by the user. |
| Schema changes | New tables come from `Base.metadata.create_all`. | Use new tables only, so no existing table is altered. |

## 4. Data model

New tables in `database.py`. Every user-owned table has `user_id` with cascade delete and is added to `_USER_OWNED_TABLES`.

**`cc_accounts`**: `id`, `user_id`, `name`, `account_type` (`taxable` or `ira`). Unique on user and name.

**`cc_holdings`**: `id`, `user_id`, `account_id`, `symbol`, `shares_owned`, `cost_basis`. Unique on account and symbol. Shares are stored once per account and symbol, so two calls on the same stock cannot disagree about coverage.

**`cc_roll_chains`**: `id`, `user_id`, `holding_id`, `goal` (`keep_shares`, `maximize_income`, `willing_to_sell`), `created_at`.

**`cc_chain_links`**: `id`, `chain_id`, `trade_id` (unique, references `options_trades`), `sequence`, `previous_link_id`, `open_fees`, `close_fees`. Strike, expiration, contracts, premium, open date, status, and buyback price are read from the journal trade.

**`cc_review_alerts`**: `id`, `user_id`, `trade_id`, `trigger`, `reason`, `first_seen_at`, `dismissed_at`. Unique on trade and trigger.

**`cc_roll_profiles`**: same shape as `cc_risk_profiles`, seeded with the three presets on first use.

Rules:

- Cumulative premium and roll count are computed from the links, so journal edits cannot leave stale totals.
- Coverage: the sum of contracts on open linked calls for a holding must be ≤ `floor(shares_owned / 100)`. Shares in another account never count.
- The coverage check runs inside one transaction with a row lock on the holding. It applies when linking, creating, editing shares, and editing contracts through the existing `PATCH /api/options/trades/{id}`.
- Journal covered calls that are not linked have no account, so they are listed as "needs setup" and are not counted until linked.
- A roll keeps the same number of contracts. Partial rolls are out of scope.
- Deleting a journal trade that belongs to a chain with more than one link is refused, to protect the chain history.

## 5. Review alerts

| Trigger | Condition |
|---|---|
| Profit take | Profit captured ≥ 50% |
| Time | 21 days or fewer remain and the call was opened with 30 or more |
| Challenged | Delta ≥ 0.50, or stock price ≥ 98% of the strike (this includes in the money) |
| Early assignment | Ex-dividend date within 5 trading days and extrinsic < dividend, or in the money with extrinsic < $0.10 |
| Near expiration | 5 days or fewer remain and in the money |

- Each alert stores a readable reason with the numbers that fired it.
- "Alert once" means one stored alert per position and trigger. Dismissed alerts do not return for that call. The replacement call after a roll starts fresh.
- Alerts are evaluated when the user opens the analyzer or a linked trade. There are no background jobs or push notifications.
- Trading days are weekdays. Market holidays are not excluded.
- Triggers that need a quote are skipped when the quote is missing.

## 6. Analysis engine

### Roll types

| Type | Strike | Expiration |
|---|---|---|
| Roll out | Same | Later |
| Roll up and out | Higher | Later |
| Roll up | Higher | Same |
| Roll down and out | Lower | Later (off by default) |

All other combinations are ignored.

### Filters

The three presets use the values in the issue. Additional controls:

- `allow_roll_down` (default off)
- `allow_below_cost_basis` (default off). This override is per analysis and is not saved in a profile.
- `fee_per_contract` (default $0.65)

Hard rules for every candidate: bid > 0, ask present and ≥ bid, standard contract (`contractSize` is `REGULAR` and the OCC root matches the symbol), and a computable delta. The target delta range filters income rolls only. Earnings count as before expiration when `today ≤ earnings ≤ new expiration`, matching the screener.

Each rejected candidate is counted against the first filter it fails. That count names the most restrictive filter in the empty state.

### Formulas

All formulas in the issue are implemented as small pure functions. Calculations use unrounded values and round only for display.

- For a candidate, cumulative premium includes the history of the chain, the buyback at the old mid, the new premium at the new mid, and the roll fees.
- Cumulative premium per share = cumulative premium / (100 × contracts).
- Debit ratio is null when strike gain ≤ 0.

### Market data

- Stock price from `stock_service.get_history`, as in the screener.
- Delta from the screener's `_call_delta`, exposed as a shared helper without changing screener behavior.
- Only fetch expirations from the current one through the earlier of the two day limits. Fetch in parallel with a small worker pool and cache for 60 seconds.
- Earnings are estimated when Yahoo's `isEarningsDateEstimate` is true or the start and end dates differ. If the flag is missing, the date is treated as estimated.
- Dividend amount is the most recent payment in dividend history. If no future ex-dividend date is published and payments are regular, project the next date from the usual interval and mark it estimated.
- Ex-dividend risk on a candidate: an ex-dividend date falls on or before the new expiration and the new call's extrinsic value is below the dividend.

## 7. Roll score

Each component is scaled linearly between fixed bounds and clamped to 0–1. Dollar-based components are expressed as a share of the stock price so one set of ranges works for a $15 and a $500 stock.

| Component | Weight | 0 points | Full points |
|---|---|---|---|
| Defensive: added value if assigned per day, % of stock price | 35 | 0% | 0.10% per day |
| Defensive: delta reduction | 25 | 0 | 0.40 |
| Defensive: net credit, % of stock price | 15 | -1% | +2% |
| Income: extrinsic gain per day, % of stock price | 35 | 0% | 0.08% per day |
| Income: net credit, % of stock price | 20 | -1% | +2% |
| Income: distance from the middle of the target delta range | 20 | 0.15 away | 0 |
| Both: liquidity, open interest (half) | 7.5 | 100 | 5,000 (log scale) |
| Both: liquidity, spread % of mid (half) | 7.5 | 25% | 2% |
| Both: days added | 10 | 180 | 0 |

Subtract 10 for earnings before the new expiration and 10 for ex-dividend risk, then clamp to 0–100. The response includes every component and penalty.

## 8. API

New router `backend/routers/cc_roll.py` under `/api/options/cc/roll`, with the same sign-in requirement and per-user ownership as the rest of `/api/options`.

| Method and path | Purpose |
|---|---|
| `GET /positions` | Open linked positions, plus unlinked journal covered calls |
| `POST /positions` | Link an existing trade, or create a journal trade and link it, saving account and holding details |
| `PATCH /positions/{trade_id}` | Update account, shares, cost basis, goal, or fees |
| `GET /positions/{trade_id}/chain` | Roll history, cumulative premium, roll count |
| `GET /alerts` | Evaluate and return undismissed alerts |
| `POST /alerts/{id}/dismiss` | Dismiss an alert |
| `POST /positions/{trade_id}/analyze` | Run the analysis with the given filters |
| `POST /positions/{trade_id}/record` | Record an executed roll: close the old trade and open the replacement in one transaction |
| `GET`, `POST`, `PATCH`, `DELETE /profiles` | Saved roll filter profiles |

The analysis response contains the current position, the alternatives, candidates, highlights, warnings, rejection counts, `scanned_at`, and the disclaimer. Analyses are not stored.

## 9. User interface

Pages under the existing protected `/options` layout:

- `/options/rolls`: positions grouped by account, review alerts with reasons, and setup for unlinked trades.
- `/options/rolls/[id]`: the analyzer for one position.

Entry points are a "Roll analyzer" link on the Covered Call Screener and the journal, and an "Analyze roll" button on the trade page for an open covered call.

Analyzer layout, top to bottom:

1. **Current position:** account, contract, quotes, delta, profit captured, intrinsic and extrinsic value, chain totals, adjusted breakeven, alerts.
2. **Alternatives:** three cards.
   - Hold or accept assignment: outcome if the call expires worthless and outcome if assigned at the old strike.
   - Buy to close only: cost at mid and at ask, and realized P/L.
   - Roll: summary of the top-ranked candidate.
3. **Filters:** profile picker and editable fields in the screener's style.
4. **Candidates:** sortable table with every field in the issue, badges for best net credit, highest strike for a credit, and shortest roll, and a score breakdown popover. "Shortest" means fewest days added, with the higher score breaking ties.
5. **Order guidance:** use one combined limit order starting near the mid.
6. **Warnings and disclaimer:** account-type tax note, 3 or more rolls, new call still in the money, estimated dates, and a statement that a credit is not guaranteed profit and annualized figures are estimates.

"Record roll" opens a dialog prefilled from the candidate. The user enters actual fill prices and fees.

If nothing passes, the page says so, names the filter that removed the most candidates, and points to assignment or closing. Loading, error, and empty states follow the screener.

## 10. Files

New:

- `backend/schemas/cc_roll.py`
- `backend/services/cc_roll_math.py`: formulas
- `backend/services/cc_roll_service.py`: filters, presets, scoring, alerts, orchestration
- `backend/services/cc_roll_events.py`: earnings and dividend details
- `backend/routers/cc_roll.py`
- `backend/tests/test_cc_roll_math.py`, `test_cc_roll_service.py`, `test_cc_roll_api.py`
- `frontend/src/app/options/rolls/page.tsx`, `frontend/src/app/options/rolls/[id]/page.tsx`
- `frontend/src/components/options/rolls/`: positions list, setup dialog, position summary, alternatives, filters, results table, record dialog, chain history

Changed:

- `database.py`, `backend/main.py`
- `backend/routers/options.py`: coverage and deletion guards for linked trades
- `backend/services/options_chain_service.py`, `backend/services/cc_scan_service.py`: shared helpers only
- `frontend/src/lib/api.ts`
- `frontend/src/app/options/calls/page.tsx`, `options-journal-client.tsx`, `trade-detail-client.tsx`

## 11. Build order

1. Formulas and their unit tests.
2. Filters, presets, scoring, and alerts with unit tests.
3. Market data and event loading.
4. Tables, persistence, and API, including journal guards.
5. Positions and setup UI.
6. Analyzer UI and record-roll dialog.
7. Browser verification.

## 12. Testing

**Unit tests** with fixed dates and fake chains:

- Every formula, including zero days added, zero or negative strike gain, and fees.
- Every filter at its boundary, and the values of all three presets.
- Every alert trigger.
- Scoring: fixed ranges give the same score alone or among other candidates, penalties, clamping.
- Acceptance cases: 50% profit captured, in-the-money call near expiration, debit roll, ex-dividend case, no valid candidates, and one stock split across two accounts.

**API tests** with throwaway users, following `test_user_isolation.py`:

- Coverage limit on create, edit, and journal edit.
- Recording a roll is atomic, and chain totals and roll count are correct.
- An alert is created once and stays dismissed.
- Another user's positions, chains, alerts, and profiles return 404.

**Regression:** existing covered-call and options tests still pass.

**Browser:** set up a position, run an analysis, change profile and filters, reach the empty state, record a roll, and confirm the journal shows both trades. Test trades are deleted afterwards. The frontend has no test runner, so UI checks are manual.

## 13. Out of scope

- Placing orders or connecting to a broker.
- Partial rolls and rolling into a different number of contracts.
- Background monitoring, email, or push alerts.
- Tax calculations.
- Saved analysis history.
