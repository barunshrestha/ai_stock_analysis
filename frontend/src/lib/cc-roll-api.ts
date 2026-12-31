/** Client for the covered-call roll analyzer. */

import { request } from "@/lib/api";

export type AccountType = "taxable" | "ira";
export type RollGoal = "keep_shares" | "maximize_income" | "willing_to_sell";
export type ScoringMode = "defensive" | "income";
export type RollType = "roll_out" | "roll_up_out" | "roll_up" | "roll_down_out";
export type Highlight = "best_credit" | "highest_strike_credit" | "shortest";

export interface RollCall {
  trade_id: number;
  symbol: string;
  status: string;
  strike: number;
  expiration: string;
  contracts: number;
  premium: number;
  open_date: string;
}

export interface PositionDetails {
  account_name: string;
  account_type: AccountType;
  shares_owned: number;
  cost_basis: number;
  goal: RollGoal;
  open_fees: number;
}

export interface RollPosition extends RollCall, PositionDetails {
  chain_id: number;
  account_id: number;
  roll_count: number;
  cumulative_premium: number;
  adjusted_breakeven: number;
  open_contracts_on_holding: number;
  max_contracts: number;
}

export interface RollAccount {
  id: number;
  name: string;
  account_type: AccountType;
  holdings: { symbol: string; shares_owned: number; cost_basis: number }[];
}

export type NewCall = Omit<RollCall, "trade_id" | "status">;

export interface RollChain {
  chain_id: number;
  roll_count: number;
  cumulative_premium: number;
  links: (RollCall & {
    sequence: number;
    buyback: number | null;
    closed_date: string | null;
    open_fees: number;
    close_fees: number;
    cumulative_premium: number;
  })[];
}

export interface RollAlert {
  id: number;
  trade_id: number;
  trigger: string;
  label: string;
  reason: string;
  first_seen_at: string;
}

export interface RollFilters {
  max_days_added: number;
  max_dte: number;
  min_net_credit: number;
  max_debit_ratio_pct: number;
  delta_min: number;
  delta_max: number;
  min_open_interest: number;
  max_spread_pct: number;
  earnings_mode: "exclude" | "warn";
  min_score: number;
  allow_roll_down: boolean;
  fee_per_contract: number;
}

export interface RollProfile {
  id: number;
  name: string;
  filters: RollFilters;
}

export interface AnalyzeRequest {
  filters: RollFilters;
  scoring_mode: ScoringMode | null;
  allow_below_cost_basis: boolean;
}

export interface RollCandidate {
  id: string;
  roll_type: RollType;
  expiration: string;
  strike: number;
  dte: number;
  days_added: number;
  strike_gain: number;
  bid: number;
  ask: number;
  mid: number;
  delta: number;
  open_interest: number;
  spread_pct: number;
  net_mid: number;
  net_worst: number;
  fees: number;
  net_after_fees: number;
  debit_ratio_pct: number | null;
  realized_pnl: number;
  added_value: number;
  annualized_added_value_pct: number | null;
  extrinsic_gain: number;
  cumulative_premium: number;
  adjusted_breakeven: number;
  total_pnl_if_assigned: number;
  earnings_before_expiration: boolean;
  ex_dividend_before_expiration: boolean;
  ex_dividend_risk: boolean;
  in_the_money: boolean;
  below_cost_basis: boolean;
  stale: boolean;
  score: number;
  score_breakdown: { label: string; points: number; max: number }[];
  highlights: Highlight[];
}

export interface RollEvents {
  earnings_date: string | null;
  earnings_estimated: boolean;
  ex_dividend_date: string | null;
  ex_dividend_estimated: boolean;
  dividend_amount: number | null;
  unavailable: boolean;
}

export interface RollAnalysis {
  position: RollPosition;
  scoring_mode: ScoringMode;
  current: {
    spot: number;
    bid: number;
    ask: number;
    mid: number;
    delta: number | null;
    dte: number;
    in_the_money: boolean;
    intrinsic: number;
    extrinsic: number;
    profit_captured_pct: number;
    unrealized_pnl: number;
    open_interest: number;
    stale: boolean;
    cumulative_premium: number;
    adjusted_breakeven: number;
  };
  alerts: RollAlert[];
  alternatives: {
    hold: { in_the_money: boolean; premium_kept: number; pnl_if_assigned: number };
    close: { cost_mid: number; cost_ask: number; fees: number; realized_pnl: number; cumulative_premium: number };
    roll: RollCandidate | null;
  };
  candidates: RollCandidate[];
  total_matches: number;
  highlights: Record<Highlight, string | null>;
  rejections: { filter: string; label: string; count: number }[];
  empty_message: string | null;
  events: RollEvents;
  warnings: string[];
  order_guidance: string;
  filters: RollFilters;
  disclaimer: string;
  scanned_at: string;
}

export interface RecordRoll {
  roll_date: string;
  buyback: number;
  strike: number;
  expiration: string;
  premium: number;
  close_fees: number;
  open_fees: number;
}

const BASE = "/api/options/cc/roll";

function send<T>(method: string, path: string, body?: unknown) {
  return request<T>(`${BASE}${path}`, { method, body: body === undefined ? undefined : JSON.stringify(body) });
}

export const rollApi = {
  positions: () =>
    request<{ positions: RollPosition[]; unlinked: RollCall[]; accounts: RollAccount[] }>(`${BASE}/positions`),
  position: (id: number) => request<RollPosition>(`${BASE}/positions/${id}`),
  createPosition: (body: PositionDetails & ({ trade_id: number } | { call: NewCall })) =>
    send<RollPosition>("POST", "/positions", body),
  updatePosition: (id: number, body: PositionDetails) => send<RollPosition>("PATCH", `/positions/${id}`, body),
  chain: (id: number) => request<RollChain>(`${BASE}/positions/${id}/chain`),
  analyze: (id: number, body: AnalyzeRequest) => send<RollAnalysis>("POST", `/positions/${id}/analyze`, body),
  record: (id: number, body: RecordRoll) => send<RollPosition>("POST", `/positions/${id}/record`, body),
  alerts: (tradeId?: number) =>
    request<{ alerts: RollAlert[]; failed: number[] }>(`${BASE}/alerts${tradeId ? `?trade_id=${tradeId}` : ""}`),
  dismissAlert: (id: number) => send<{ ok: boolean }>("POST", `/alerts/${id}/dismiss`),
  profiles: () => request<{ profiles: RollProfile[] }>(`${BASE}/profiles`),
  createProfile: (name: string, filters: RollFilters) => send<RollProfile>("POST", "/profiles", { name, filters }),
  updateProfile: (id: number, body: { name?: string; filters?: RollFilters }) =>
    send<RollProfile>("PATCH", `/profiles/${id}`, body),
  deleteProfile: (id: number) => send<{ ok: boolean }>("DELETE", `/profiles/${id}`),
};
