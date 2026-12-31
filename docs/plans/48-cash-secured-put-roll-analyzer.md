# Implementation Plan: Cash-Secured Put Roll Analyzer

- **Issue:** [#48 Cash-Secured Put Roll Analyzer](https://github.com/barunshrestha/ai_stock_analysis/issues/48)
- **Branch:** `48-cash-secured-put-roll-analyzer`
- **Status:** Approved and implemented

## 1. Goal

Add a Roll Analyzer beside the Cash Secured Put Scanner. For each open put it flags when a review is due, compares holding, closing, and taking assignment, and offers a roll only when it passes strict rules.

The tool only analyzes. It never places orders. "Record roll" saves a trade the user already made at their broker.

The design follows the Covered Call Roll Analyzer from issue #47.

## 2. Decisions to review

The issue leaves these open. Each row is the proposed default.

| # | Topic | Proposal |
|---|---|---|
| 1 | Meaning of "cash available" | Free cash in the account, excluding cash already securing open puts. It is stored once per account. A roll can use free cash + the old put's collateral − any net debit after fees. A net credit is not counted as extra cash. |
| 2 | "Max share of account in one symbol" | The issue has no account size. Add an optional **total account value** per account. When blank, use total cash in the account (free cash + collateral of all open linked puts). Going over the limit is a **warning**. |
| 3 | "Max defensive rolls per chain" | A **hard limit**. Once reached, no more defensive rolls are offered and a warning is shown. Income rolls are not limited. Each recorded roll stores whether it was defensive. |
| 4 | Which kind of roll applies | Challenged or in the money → defensive, even if 50% profit was captured. Otherwise 50% or more captured → income. Otherwise no rolls are offered, and the page says neither condition is met. |
| 5 | "Active profile" of the CSP scanner | The scanner does not remember an active profile. Add a scanner-profile picker to the analyzer, defaulting to the saved scanner profile with the same name as the roll profile, then Balanced. Income rolls must pass **all** of its filters, including its 45-day maximum in the presets. |
| 6 | Refresh and 15-minute stale flag | Issue #32 described these, but the scanner never got them. Add them to the analyzer only: a Rescan button, auto-refresh every N minutes (default 15, can be turned off) during market hours, and a stale flag after 15 minutes. |
| 7 | Fewer contracts | The analyzer has a "contracts to roll into" field, defaulting to the same number. All old contracts are bought back. See section 6 for how totals change. |
| 8 | Debit rolls | When enabled, a roll that is a net debit after fees skips the minimum credit if the strike drops and the debit per share after fees is ≤ 25% of the drop. Credits below the minimum are still rejected. |
| 9 | Same-expiration rolls (days added = 0) | The annualized figure is blank and its minimum is skipped. Extrinsic gain must still be positive. For scoring only, per-day components use the days remaining (minimum 1). |
| 10 | Missing earnings dates | ETFs and funds show "Not applicable". If Yahoo has only a past date, project the next one in 91-day steps and mark it estimated. If nothing is known, keep candidates and warn. |
| 11 | Maximum purchase price | Required when the user still wants to own the stock. Optional otherwise, and enforced whenever it is set. |
| 12 | Loss limit | Loss ≥ 2 × premium received, so the put now costs 3 × the premium. The close card moves first and is marked as the first choice. Qualifying rolls are still listed. |
| 13 | Fees and risk-free rate | Fee per contract per leg, default **$0.65**. Risk-free rate defaults to the existing `CSP_RISK_FREE_RATE` setting (5%). Both are editable in the roll profile. |
| 14 | Old put with a zero bid | The zero-bid rule applies to new puts. The current put is still priced when its ask is above zero, as in the call analyzer. |
| 15 | Score ranges | The fixed ranges in section 7. |

## 3. What exists today

| Area | Current state | Effect on the plan |
|---|---|---|
| CSP scanner (`csp_scan_service.py`) | Filters one symbol's puts. Scores are relative to other survivors in the same scan, and a single survivor scores 100. | Call its functions directly over the scanner's full window, so income candidates get the same score the scanner would show. This does not add to recent scans. |
| Scanner UI (`csp-scan-client.tsx`) | Sliders, 400 ms delayed rescan, explanation popovers, and save, rename, duplicate, delete for profiles. | Match these controls. Move the popover title into a shared component. |
| Data source | No adapter layer. The scanner calls `stock_service` and `options_chain_service` directly. | Use the same functions and add a 60-second cached put chain. |
| Put delta | `_abs_delta` returns 0 when the estimate fails. | Add a shared helper that treats 0 as missing. |
| Call roll analyzer | Accounts, chains, alerts, profiles, standard-contract check, earnings lookup with an estimated flag. | Share accounts and generic helpers. Put logic goes in its own modules so the call analyzer keeps working unchanged. |
| Journal | `cash_secured_put` and `short_put` are both single short puts. Premium columns hold per-share prices. | Accept both. New trades are created as `cash_secured_put`. |
| Schema changes | New tables come from `Base.metadata.create_all`. | Use new tables only. |

## 4. Data model

Accounts reuse `cc_accounts`, so an account created for covered calls is available here. New user-owned tables have `user_id` with cascade delete and are added to `_USER_OWNED_TABLES`.

**`csp_account_cash`**: `account_id` (unique), `user_id`, `cash_available`, `account_value` (optional).

**`csp_roll_chains`**: `id`, `user_id`, `account_id`, `wants_to_own`, `max_purchase_price`, `created_at`.

**`csp_chain_links`**: `id`, `chain_id`, `trade_id` (unique), `sequence`, `previous_link_id`, `roll_kind` (`defensive`, `income`, or empty for the first put), `open_fees`, `close_fees`.

**`csp_review_alerts`** and **`csp_roll_profiles`**: same shape as the call analyzer's tables.

Rules:

- Cumulative premium, roll count, and defensive roll count are computed from the links.
- Recording a roll closes the old trade, opens the replacement, and updates free cash in one transaction: free cash + old collateral − new collateral + net cash after fees, floored at zero. Recording is never blocked by the cash check, because it logs a trade that already happened.
- Closing a linked put in the journal does not change free cash. The form shows when cash was last updated.
- Journal guards: a linked trade must stay a single short put with a positive premium, contracts cannot change after a roll, and a trade in a chain with more than one link cannot be deleted.

## 5. Review alerts

| Trigger | Condition |
|---|---|
| Loss limit | `(old mid − premium) ≥ 2 × premium`. Listed first. |
| Profit take | Profit captured ≥ 50% |
| Time | 21 days or fewer remain and the put was opened with 30 or more |
| Challenged | Absolute delta ≥ 0.45, or stock price ≤ 102% of the strike (includes in the money) |
| Early assignment | In the money and extrinsic < max($0.10, estimated carry) |
| Near expiration | 5 days or fewer remain and in the money |

Alerts behave like the call analyzer's: one stored alert per position and trigger, dismissed alerts stay dismissed, and they are evaluated when the user opens the analyzer or a linked trade. Outside an analysis, the early assignment check uses the default risk-free rate.

## 6. Analysis engine

### Roll types

| Type | Strike | Expiration | Allowed for |
|---|---|---|---|
| Out | Same | Later | Both |
| Down and out | Lower | Later | Both |
| Down | Lower | Same | Both |
| Up and out | Higher | Later | Income only, off by default |

### Rules

Checked in this order. Each rejected candidate counts against the first rule it fails.

1. Standard contract and valid quote.
2. Earnings excluded, when that mode is on. Earnings count when `today ≤ earnings ≤ new expiration`.
3. Open interest and bid-ask spread.
4. Income: passes the scanner profile and strike < stock price. Defensive: absolute delta decreases.
5. Net credit per share after fees ≥ minimum, or the debit exception.
6. Extrinsic gain > 0 and annualized extrinsic gain ≥ minimum.
7. Cash secured ≤ cash usable for this roll.
8. Effective cost ≤ maximum purchase price.
9. Roll score ≥ minimum.

Position-level blocks are reported directly: no eligible roll kind, defensive roll while not wanting to own, defensive roll limit reached, or no delta for the current put on a defensive roll.

Defensive rolls use none of the scanner's filters. "Prefer lower" comes from the added value and delta reduction scores, and the lower strike wins ties.

### Formulas

Every formula in the issue is a pure function. Shared formulas (mid, spread, days added, realized P/L, profit captured, cumulative premium) are reused from `cc_roll_math.py`.

- Candidate cumulative premium = chain total so far − buyback at old mid + new premium at new mid − roll fees.
- Cumulative premium per share = cumulative premium / (100 × new contracts).
- Fees = fee × (old contracts + new contracts).
- Net credit per share after fees = net roll at mid − 2 × fee / 100.
- Cash freed = old collateral − new collateral. This equals the issue's formula when counts match.
- With fewer contracts, the total net credit includes buying back the extra contracts. Added value if assigned covers only the rolled contracts.

### Market data

- Stock price, expirations, and put chains come from the scanner's sources. For income rolls, also load every expiration in the scanner's window.
- Absolute delta uses the configured risk-free rate. The scanner check keeps the scanner's own delta.
- Earnings reuse the lookup and estimated flag from `cc_roll_events.py`, extended with the fallback in decision 10.
- Market hours are weekdays 9:30–16:00 New York time. Holidays are ignored.

## 7. Roll score

Each component is scaled linearly between fixed bounds and clamped to 0–1.

| Component | Weight | 0 points | Full points |
|---|---|---|---|
| Defensive: added value if assigned per day added, % of new strike | 30 | 0% | 0.10% per day |
| Defensive: delta reduction | 25 | 0 | 0.30 |
| Defensive: extrinsic gain, % of new strike | 15 | 0% | 2% |
| Income: annualized extrinsic gain | 35 | 0% | 30% |
| Income: scanner composite score | 30 | 0 | 100 |
| Liquidity, open interest (half) | 15 or 20 total | 100 | 5,000 (log scale) |
| Liquidity, spread % of mid (half) | | 25% | 2% |
| Fewer days added | 15 | 90 | 0 |

Subtract 10 for earnings before expiration and 10 if the worst fill is a debit, then clamp to 0–100. The response includes every component and penalty.

The scanner component is relative by nature, so income scores can shift with the other puts in that scan. The score explanation says so.

## 8. API

New router under `/api/options/csp/roll` with the same sign-in and per-user ownership as the call analyzer.

| Method and path | Purpose |
|---|---|
| `GET /positions` | Open linked puts, unlinked journal puts, and accounts |
| `POST /positions` | Link an existing trade or create one |
| `GET`, `PATCH /positions/{trade_id}` | Read or update a position |
| `GET /positions/{trade_id}/chain` | Roll history and totals |
| `GET /alerts`, `POST /alerts/{id}/dismiss` | Review alerts |
| `POST /positions/{trade_id}/analyze` | Analyze with roll filters, scanner profile, and contract count |
| `POST /positions/{trade_id}/record` | Record an executed roll |
| `GET`, `POST`, `PATCH`, `DELETE /profiles` | Saved roll profiles |

## 9. User interface

- `/options/put-rolls`: positions grouped by account with free cash, alerts, and setup.
- `/options/put-rolls/[id]`: the analyzer.

Entry points: a link on the put scanner, a "Put rolls" button in the journal (the existing one becomes "Call rolls"), and a roll panel on open put trades.

Analyzer layout:

1. **Current position:** quotes, delta, profit captured, intrinsic and extrinsic value, chain totals, defensive rolls used, effective cost, alerts.
2. **Alternatives**, always shown:
   - Hold to expiration: premium kept if it expires worthless, and the outcome at today's stock price.
   - Buy to close now: cost at mid and ask, realized P/L, cash released.
   - Take assignment and sell covered calls: shares, cash used, effective cost, and one estimated call 30–45 days out near 0.30 delta at or above the effective cost, with a link to the covered call screener. The card stays visible if no call can be estimated.
   - Roll: the top candidate, when there is one.
3. **Filters:** scanner-style sliders with explanations, per-field validation, rescan after a pause, and profile save, update, rename, duplicate, and delete.
4. **Candidates:** every column in the issue, each with an explanation popover. Sorted by score. Highlights for best credit, lowest strike for a credit, and shortest roll. Order guidance shows the suggested combined limit price near the mid.
5. **Warnings:** still in the money, roll limit reached, concentration, taxable account note on realized gains or losses and wash sales, downside risk, estimated or missing earnings.
6. **Chain history.**

Empty state: "No favorable roll", the rule that removed the most candidates, and a suggestion. Suggest assignment when the user wants to own the stock and the current effective cost is at or below the maximum price. Otherwise suggest closing.

## 10. Files

New:

- `backend/schemas/csp_roll.py`, `backend/routers/csp_roll.py`
- `backend/services/csp_roll_math.py`, `csp_roll_service.py`, `csp_roll_store.py`, `csp_roll_events.py`
- `backend/tests/test_csp_roll_math.py`, `test_csp_roll_service.py`, `test_csp_roll_api.py`
- `frontend/src/app/options/put-rolls/page.tsx`, `frontend/src/app/options/put-rolls/[id]/page.tsx`
- `frontend/src/components/options/put-rolls/`
- `frontend/src/components/options/explain-title.tsx`
- `frontend/src/lib/csp-roll-api.ts`

Changed:

- `database.py`, `backend/main.py`
- `backend/services/options_chain_service.py`, `csp_scan_service.py`: shared helpers only
- `frontend/src/app/options/scan/page.tsx`, `csp-scan-client.tsx`, `options-journal-client.tsx`, `trade-detail-client.tsx`

## 11. Build order

1. Formulas and unit tests.
2. Rules, presets, scoring, and alerts with unit tests.
3. Market data, scanner check, and earnings.
4. Tables, persistence, API, and journal guards.
5. Positions and setup UI.
6. Analyzer UI, refresh, and record-roll dialog.
7. Browser verification.

## 12. Testing

- **Unit:** every formula, every rule at its boundary, all three presets, every alert, scoring penalties and clamping, fewer contracts, debit rolls, and scanner filters applying to income rolls only.
- **Acceptance:** 50% profit take, in-the-money put, early assignment risk, insufficient cash (including cash in another account), earnings conflict, roll limit, and a chain with no favorable roll.
- **API:** atomic recording, chain totals, cash update, alerts once, journal guards, and 404 for another user's data.
- **Regression:** existing CSP scanner and call roll tests, frontend lint and type check.
- **Browser:** set up a put, analyze, change profiles and sliders, open popovers, reach the empty state, record a roll, and confirm the journal. Test trades are deleted afterwards.

## 13. Out of scope

- Placing orders or syncing cash with a broker.
- Background, email, or push alerts.
- Tax calculations.
- Adding refresh and stale flags to the CSP scanner itself.
- Converting an assigned put into a covered call position.
- Saved analysis history.
