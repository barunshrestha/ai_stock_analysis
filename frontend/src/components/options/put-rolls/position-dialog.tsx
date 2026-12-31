"use client";

import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import {
  rollApi,
  type AccountType,
  type PositionDetails,
  type RollAccount,
  type RollPosition,
  type RollPut,
} from "@/lib/csp-roll-api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ACCOUNT_LABELS, errorText, Field, putLabel, SelectField, todayIso, useRefreshRolls } from "./shared";

export type PositionDialogTarget =
  | { kind: "new" }
  | { kind: "link"; put: RollPut }
  | { kind: "edit"; position: RollPosition };

const text = (n: number | null | undefined) => (n == null ? "" : String(n));

export function PositionDialog({
  target,
  accounts,
  onClose,
}: {
  target: PositionDialogTarget;
  accounts: RollAccount[];
  onClose: () => void;
}) {
  const existing = target.kind === "edit" ? target.position : null;
  const linked = target.kind === "link" ? target.put : existing;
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
    cash_available: text(existing?.cash_available),
    account_value: text(existing?.account_value),
    wants_to_own: existing?.wants_to_own ?? true,
    max_purchase_price: text(existing?.max_purchase_price),
    open_fees: existing ? String(existing.open_fees) : "0",
  });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));
  const findAccount = (name: string) => accounts.find((a) => a.name === name.trim());
  const saved = findAccount(form.account_name);

  /** Reuse saved account details so a second put does not overwrite the account's cash. */
  function setAccount(name: string) {
    setForm((f) => {
      const account = findAccount(name);
      if (!account) return { ...f, account_name: name };
      return {
        ...f,
        account_name: name,
        account_type: account.account_type,
        cash_available: account.cash_updated_at ? String(account.cash_available) : f.cash_available,
        account_value: account.cash_updated_at ? text(account.account_value) : f.account_value,
      };
    });
  }

  const save = useMutation({
    mutationFn: () => {
      const details: PositionDetails = {
        account_name: form.account_name.trim(),
        account_type: form.account_type as AccountType,
        cash_available: Number(form.cash_available),
        account_value: form.account_value ? Number(form.account_value) : null,
        wants_to_own: form.wants_to_own,
        max_purchase_price: form.max_purchase_price ? Number(form.max_purchase_price) : null,
        open_fees: Number(form.open_fees || 0),
      };
      if (target.kind === "edit") return rollApi.updatePosition(target.position.trade_id, details);
      if (target.kind === "link") return rollApi.createPosition({ ...details, trade_id: target.put.trade_id });
      return rollApi.createPosition({
        ...details,
        put: {
          symbol: form.symbol.trim().toUpperCase(),
          strike: Number(form.strike),
          expiration: form.expiration,
          contracts: Number(form.contracts),
          premium: Number(form.premium),
          open_date: form.open_date,
        },
      });
    },
    onSuccess: () => {
      refresh();
      onClose();
    },
  });

  const num = { type: "number", step: "any", min: "0", required: true } as const;
  const updated = saved?.cash_updated_at ? ` Last updated ${new Date(saved.cash_updated_at).toLocaleDateString()}.` : "";

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{existing ? "Edit position" : "Set up cash-secured put"}</DialogTitle>
          <DialogDescription>
            {linked ? putLabel(linked) : "This also adds the put to your options journal."}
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
                  onChange={(e) => setForm((f) => ({ ...f, symbol: e.target.value.toUpperCase() }))} />
                <Field label="Contracts" type="number" min="1" step="1" required value={form.contracts} onChange={set("contracts")} />
                <Field label="Strike" {...num} min="0.01" value={form.strike} onChange={set("strike")} />
                <Field label="Expiration" type="date" required value={form.expiration} onChange={set("expiration")} />
                <Field label="Premium received per share" {...num} min="0.01" value={form.premium} onChange={set("premium")} />
                <Field label="Open date" type="date" required value={form.open_date} onChange={set("open_date")} />
              </>
            )}
            <Field label="Account name" required maxLength={100} list="put-roll-accounts" value={form.account_name}
              onChange={(e) => setAccount(e.target.value)} />
            <datalist id="put-roll-accounts">
              {accounts.map((a) => <option key={a.id} value={a.name} />)}
            </datalist>
            <SelectField label="Account type" options={ACCOUNT_LABELS} value={form.account_type} onChange={set("account_type")} />
            <Field label="Cash available ($)" {...num} value={form.cash_available} onChange={set("cash_available")}
              hint={`Free cash, excluding cash already securing open puts.${updated}`} />
            <Field label="Total account value ($, optional)" {...num} min="0.01" required={false} value={form.account_value}
              onChange={set("account_value")} hint="Used for the concentration warning. Blank uses the cash in this account." />
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={form.wants_to_own}
                onChange={(e) => setForm((f) => ({ ...f, wants_to_own: e.target.checked }))} />
              I still want to own this stock
            </label>
            <Field label={`Highest price I'd pay per share${form.wants_to_own ? "" : " (optional)"}`} {...num} min="0.01"
              required={form.wants_to_own} value={form.max_purchase_price} onChange={set("max_purchase_price")} />
            <Field label="Opening fees (total $)" {...num} required={false} value={form.open_fees} onChange={set("open_fees")} />
          </div>
          <p className="text-xs text-muted-foreground">
            Account type, cash, and account value are shared by every put in the same account. Closing a put in the
            journal does not update the cash.
          </p>
          {save.isError && <p role="alert" className="text-sm text-destructive">{errorText(save.error)}</p>}
          <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save position"}</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
