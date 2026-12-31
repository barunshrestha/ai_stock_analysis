"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";

import { rollApi, type Earnings, type Highlight, type RollAlert, type RollKind, type RollPut, type RollType } from "@/lib/csp-roll-api";
import { errorText, formatDay } from "@/components/options/rolls/shared";
import { Button } from "@/components/ui/button";

export { ACCOUNT_LABELS, errorText, Field, formatDay, Money, SelectField, Stat, todayIso } from "@/components/options/rolls/shared";

export const KIND_LABELS: Record<RollKind, string> = { defensive: "Defensive", income: "Income" };

export const ROLL_TYPE_LABELS: Record<RollType, string> = {
  roll_out: "Out",
  roll_down_out: "Down and out",
  roll_down: "Down",
  roll_up_out: "Up and out",
};

export const HIGHLIGHT_LABELS: Record<Highlight, string> = {
  best_credit: "Best credit",
  lowest_strike_credit: "Lowest strike for a credit",
  shortest: "Shortest roll",
};

export function putLabel(put: Pick<RollPut, "symbol" | "strike" | "expiration" | "contracts">) {
  return `${put.contracts}× ${put.symbol} $${put.strike} put · ${formatDay(put.expiration)}`;
}

export function earningsLabel(e: Earnings) {
  if (e.earnings_date) return `${formatDay(e.earnings_date)}${e.earnings_estimated ? " (est.)" : ""}`;
  return e.earnings_status === "not_applicable" ? "Not applicable" : "Unknown";
}

export function useRefreshRolls() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["csp-roll", "cc-roll", "options-trades", "options-trade", "csp-monitoring-summary"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function AlertList({ alerts, onDismissed }: { alerts: RollAlert[]; onDismissed?: (id: number) => void }) {
  const qc = useQueryClient();
  const dismiss = useMutation({
    mutationFn: rollApi.dismissAlert,
    onSuccess: (_data, id) => {
      onDismissed?.(id);
      qc.invalidateQueries({ queryKey: ["csp-roll", "alerts"] });
      qc.invalidateQueries({ queryKey: ["csp-roll", "analysis"], refetchType: "none" });
    },
  });
  if (alerts.length === 0) return null;
  return (
    <ul className="space-y-2">
      {alerts.map((alert) => (
        <li
          key={alert.id}
          className="flex items-start justify-between gap-2 rounded-md border border-amber-500/40 bg-amber-500/5 px-3 py-2 text-sm"
        >
          <p>
            <span className="font-medium text-amber-700 dark:text-amber-400">{alert.label}:</span> {alert.reason}
          </p>
          <Button
            variant="ghost"
            size="icon"
            className="size-6 shrink-0"
            aria-label={`Dismiss ${alert.label} alert`}
            disabled={dismiss.isPending}
            onClick={() => dismiss.mutate(alert.id)}
          >
            <X className="size-3.5" />
          </Button>
        </li>
      ))}
      {dismiss.isError && <li className="text-sm text-destructive">{errorText(dismiss.error)}</li>}
    </ul>
  );
}
