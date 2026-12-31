"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";

import { ApiError } from "@/lib/api";
import { rollApi, type AccountType, type Highlight, type RollAlert, type RollCall, type RollGoal, type RollType } from "@/lib/cc-roll-api";
import { changeColor, formatPrice } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export const GOAL_LABELS: Record<RollGoal, string> = {
  keep_shares: "Keep shares",
  maximize_income: "Maximize income",
  willing_to_sell: "Willing to sell",
};

export const ACCOUNT_LABELS: Record<AccountType, string> = { taxable: "Taxable", ira: "IRA" };

export const ROLL_TYPE_LABELS: Record<RollType, string> = {
  roll_out: "Roll out",
  roll_up_out: "Roll up and out",
  roll_up: "Roll up",
  roll_down_out: "Roll down and out",
};

export const HIGHLIGHT_LABELS: Record<Highlight, string> = {
  best_credit: "Best credit",
  highest_strike_credit: "Highest strike for a credit",
  shortest: "Shortest roll",
};

export const SELECT_CLASS =
  "h-9 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground";

export function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function formatDay(iso: string) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export function callLabel(call: Pick<RollCall, "symbol" | "strike" | "expiration" | "contracts">) {
  return `${call.contracts}× ${call.symbol} $${call.strike} call · ${formatDay(call.expiration)}`;
}

/** FastAPI validation errors arrive as a JSON list; show only their messages. */
export function errorText(error: unknown, fallback = "Something went wrong. Try again.") {
  if (!(error instanceof ApiError)) return fallback;
  try {
    const parsed = JSON.parse(error.message);
    if (Array.isArray(parsed)) {
      return parsed
        .map((e: { loc?: string[]; msg?: string }) => {
          const field = e.loc?.at(-1);
          const msg = (e.msg ?? "Invalid value").replace(/^Value error, /, "");
          return field && field !== "body" ? `${field.replaceAll("_", " ")}: ${msg}` : msg;
        })
        .join(" ");
    }
  } catch {
    // Plain message.
  }
  return error.message || fallback;
}

export function useRefreshRolls() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["cc-roll", "options-trades", "options-trade", "csp-monitoring-summary"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function Money({ value }: { value: number | null }) {
  return (
    <span className={cn("tabular-nums", changeColor(value))}>
      {value != null && value > 0 ? "+" : ""}
      {formatPrice(value)}
    </span>
  );
}

export function Stat({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div title={hint}>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium tabular-nums">{children}</dd>
    </div>
  );
}

export function Field({ label, hint, ...props }: ComponentProps<typeof Input> & { label: string; hint?: string }) {
  return (
    <label className="block space-y-1 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <Input {...props} />
      {hint && <span className="block text-xs text-muted-foreground">{hint}</span>}
    </label>
  );
}

export function SelectField({
  label,
  options,
  ...props
}: ComponentProps<"select"> & { label: string; options: Record<string, string> }) {
  return (
    <label className="block space-y-1 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <select className={SELECT_CLASS} {...props}>
        {Object.entries(options).map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

export function AlertList({ alerts, onDismissed }: { alerts: RollAlert[]; onDismissed?: (id: number) => void }) {
  const qc = useQueryClient();
  const dismiss = useMutation({
    mutationFn: rollApi.dismissAlert,
    onSuccess: (_data, id) => {
      onDismissed?.(id);
      qc.invalidateQueries({ queryKey: ["cc-roll", "alerts"] });
      qc.invalidateQueries({ queryKey: ["cc-roll", "analysis"], refetchType: "none" });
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
