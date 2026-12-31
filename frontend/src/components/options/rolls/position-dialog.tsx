"use client";

import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  rollApi,
  type AccountType,
  type PositionDetails,
  type RollAccount,
  type RollCall,
  type RollGoal,
  type RollPosition,
} from "@/lib/cc-roll-api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ACCOUNT_LABELS, callLabel, errorText, Field, GOAL_LABELS, SelectField, todayIso, useRefreshRolls } from "./shared";

export type PositionDialogTarget =
  | { kind: "new" }
  | { kind: "link"; call: RollCall }
  | { kind: "edit"; position: RollPosition };

export function PositionDialog({
  target,
  accounts,
  onClose,
  onSaved,
}: {
  target: PositionDialogTarget;
  accounts: RollAccount[];
  onClose: () => void;
  onSaved?: (position: RollPosition) => void;
}) {
  const existing = target.kind === "edit" ? target.position : null;
  const linked = target.kind === "link" ? target.call : existing;
  const refresh = useRefreshRolls();
  const [form, setForm] = useState({
    symbol: linked?.symbol ?? "",
    strike: "",
    expiration: "",
    contracts: "1",
    premium: "",
    open_date: todayIso(),
    account_name: existing?.account_name ?? "",
    account_type: (existing?.account_type ?? "taxable") as string,
    shares_owned: existing ? String(existing.shares_owned) : "",
    cost_basis: existing ? String(existing.cost_basis) : "",
    goal: (existing?.goal ?? "keep_shares") as string,
    open_fees: existing ? String(existing.open_fees) : "0",
  });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  /** Reuse saved account and holding details so a second call on the same shares matches. */
  function setWithLookup(key: "symbol" | "account_name", value: string) {
    setForm((f) => {
      const next = { ...f, [key]: value };
      const account = accounts.find((a) => a.name === next.account_name.trim());
      if (!account) return next;
      next.account_type = account.account_type;
      const holding = account.holdings.find((h) => h.symbol === next.symbol.trim().toUpperCase());
      if (holding) {
        next.shares_owned = String(holding.shares_owned);
        next.cost_basis = String(holding.cost_basis);
      }
      return next;
    });
  }

  const save = useMutation({
    mutationFn: () => {
      const details: PositionDetails = {
        account_name: form.account_name.trim(),
        account_type: form.account_type as AccountType,
        shares_owned: Number(form.shares_owned),
        cost_basis: Number(form.cost_basis),
        goal: form.goal as RollGoal,
        open_fees: Number(form.open_fees || 0),
      };
      if (target.kind === "edit") return rollApi.updatePosition(target.position.trade_id, details);
      if (target.kind === "link") return rollApi.createPosition({ ...details, trade_id: target.call.trade_id });
      return rollApi.createPosition({
        ...details,
        call: {
          symbol: form.symbol.trim().toUpperCase(),
          strike: Number(form.strike),
          expiration: form.expiration,
          contracts: Number(form.contracts),
          premium: Number(form.premium),
          open_date: form.open_date,
        },
      });
    },
    onSuccess: (position) => {
      refresh();
      onSaved?.(position);
      onClose();
    },
  });

  const shares = Number(form.shares_owned);
  const num = { type: "number", step: "0.01", min: "0", required: true } as const;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{existing ? "Edit position" : "Set up covered call"}</DialogTitle>
          <DialogDescription>
            {linked ? callLabel(linked) : "This also adds the call to your options journal."}
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            {target.kind === "new" && (
              <>
                <Field label="Symbol" required maxLength={10} value={form.symbol}
                  onChange={(e) => setWithLookup("symbol", e.target.value.toUpperCase())} />
                <Field label="Contracts" type="number" min="1" step="1" required value={form.contracts} onChange={set("contracts")} />
                <Field label="Strike" {...num} min="0.01" value={form.strike} onChange={set("strike")} />
                <Field label="Expiration" type="date" required value={form.expiration} onChange={set("expiration")} />
                <Field label="Premium received per share" {...num} min="0.01" value={form.premium} onChange={set("premium")} />
                <Field label="Open date" type="date" required value={form.open_date} onChange={set("open_date")} />
              </>
            )}
            <Field label="Account name" required maxLength={100} list="roll-accounts" value={form.account_name}
              onChange={(e) => setWithLookup("account_name", e.target.value)} />
            <datalist id="roll-accounts">
              {accounts.map((a) => <option key={a.id} value={a.name} />)}
            </datalist>
            <SelectField label="Account type" options={ACCOUNT_LABELS} value={form.account_type} onChange={set("account_type")} />
            <Field label="Shares owned in this account" {...num} step="any" value={form.shares_owned} onChange={set("shares_owned")}
              hint={form.shares_owned ? `Covers up to ${Math.floor(shares / 100)} contracts` : undefined} />
            <Field label="Cost basis per share" {...num} step="any" value={form.cost_basis} onChange={set("cost_basis")} />
            <SelectField label="Goal" options={GOAL_LABELS} value={form.goal} onChange={set("goal")} />
            <Field label="Opening fees (total $)" {...num} required={false} value={form.open_fees} onChange={set("open_fees")} />
          </div>
          <p className="text-xs text-muted-foreground">
            Account type, shares, and cost basis are shared by every call on this stock in the same account.
          </p>
          {save.isError && <p role="alert" className="text-sm text-destructive">{errorText(save.error)}</p>}
          <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save position"}</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
