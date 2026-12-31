/** Client for the cash-secured put roll analyzer. */

import { request, type CspScanFilters } from "@/lib/api";
import type { AccountType, NewCall as NewPut, RecordRoll as BaseRecordRoll, RollAlert, RollCall as RollPut } from "@/lib/cc-roll-api";

export type { AccountType, NewPut, RollAlert, RollPut };
export type RollKind = "defensive" | "income";
export type RollType = "roll_out" | "roll_down_out" | "roll_down" | "roll_up_out";
export type Highlight = "best_credit" | "lowest_strike_credit" | "shortest";

export interface PositionDetails {
  account_name: string;
  account_type: AccountType;
  cash_available: number;
  account_value: number | null;
  wants_to_own: boolean;
  max_purchase_price: number | null;
  open_fees: number;
}

export interface RollPosition extends RollPut, PositionDetails {
  chain_id: number;
  account_id: number;
  cash_updated_at: string | null;
  roll_count: number;
  defensive_roll_count: number;
  cumulative_premium: number;
  cash_secured: number;
  effective_cost: number;
}

export interface RollAccount {
  id: number;
  name: string;
  account_type: AccountType;
  cash_available: number;
  account_value: number | null;
  cash_updated_at: string | null;
}

export interface RollChain {
  chain_id: number;
  roll_count: number;
  defensive_roll_count: number;
  cumulative_premium: number;
  links: (RollPut & {
    sequence: number;
    roll_kind: RollKind | null;
    buyback: number | null;
    closed_date: string | null;
    open_fees: number;
    close_fees: number;
    cumulative_premium: number;
  })[];
}

export interface RollFilters {
  min_net_credit: number;
  max_days_added: number;
  max_dte: number;
  min_annualized_pct: number;
  min_open_interest: number;
  max_spread_pct: number;
  earnings_mode: "exclude" | "warn";
  max_defensive_rolls: number;
  max_concentration_pct: number;
  min_score: number;
  allow_roll_up: boolean;
  allow_debit: boolean;
  fee_per_contract: number;
  risk_free_rate_pct: number;
}

export interface RollProfile {
  id: number;
  name: string;
  filters: RollFilters;
}

export interface AnalyzeRequest {
  filters: RollFilters;
  scanner_profile_id: number | null;
  contracts: number | null;
}

export interface RollCandidate {
  id: string;
  roll_type: RollType;
  roll_kind: RollKind;
  expiration: string;
  strike: number;
  contracts: number;
  dte: number;
  days_added: number;
  strike_reduction: number;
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
  realized_pnl: number;
  extrinsic_gain: number;
  annualized_extrinsic_gain_pct: number | null;
  added_value: number;
  cash_secured: number;
  cash_freed: number;
  cumulative_premium: number;
  effective_cost: number;
  earnings_date: string | null;
  earnings_before_expiration: boolean;
  scanner_score: number | null;
  in_the_money: boolean;
  concentration_pct: number;
  over_concentrated: boolean;
  limit_price: number;
  score: number;
  score_breakdown: { label: string; points: number; max: number }[];
  highlights: Highlight[];
}

export interface Earnings {
  earnings_date: string | null;
  earnings_estimated: boolean;
  earnings_status: "known" | "not_applicable" | "unknown";
}

export interface RollAnalysis {
  position: RollPosition;
  roll_kind: RollKind | null;
  contracts: number;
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
    cash_secured: number;
    cumulative_premium: number;
    effective_cost: number;
  };
  alerts: RollAlert[];
  loss_limit_hit: boolean;
  suggestion: "close" | "assign" | null;
  alternatives: {
    hold: { in_the_money: boolean; premium_kept: number; pnl_at_spot: number };
    close: {
      cost_mid: number;
      cost_ask: number;
      fees: number;
      realized_pnl: number;
      cumulative_premium: number;
      cash_released: number;
    };
    assign: {
      shares: number;
      cash_used: number;
      effective_cost: number;
      pnl_at_spot: number;
      covered_call: {
        strike: number;
        expiration: string;
        dte: number;
        delta: number;
        mid: number;
        premium: number;
        effective_cost_after: number;
      } | null;
    };
    roll: RollCandidate | null;
  };
  candidates: RollCandidate[];
  total_matches: number;
  highlights: Record<Highlight, string | null>;
  rejections: { filter: string; label: string; count: number }[];
  empty_message: string | null;
  earnings: Earnings;
  warnings: string[];
  order_guidance: string;
  filters: RollFilters;
  scanner_profile: { id: number | null; name: string; filters: CspScanFilters };
  disclaimer: string;
  scanned_at: string;
  stale_after_minutes: number;
  market_open: boolean;
}

export interface RecordRoll extends BaseRecordRoll {
  roll_kind: RollKind;
  contracts: number;
}

const BASE = "/api/options/csp/roll";

function send<T>(method: string, path: string, body?: unknown) {
  return request<T>(`${BASE}${path}`, { method, body: body === undefined ? undefined : JSON.stringify(body) });
}

export const rollApi = {
  positions: () =>
    request<{ positions: RollPosition[]; unlinked: RollPut[]; accounts: RollAccount[] }>(`${BASE}/positions`),
  position: (id: number) => request<RollPosition>(`${BASE}/positions/${id}`),
  createPosition: (body: PositionDetails & ({ trade_id: number } | { put: NewPut })) =>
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
