"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { rollApi, type RollCandidate, type RollPosition } from "@/lib/cc-roll-api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { callLabel, errorText, Field, Money, todayIso, useRefreshRolls } from "./shared";

export interface RecordDraft {
  candidate?: RollCandidate;
  buyback?: number;
  legFees?: number;
}

const fixed = (n: number | undefined) => (n == null ? "" : n.toFixed(2));

export function RecordRollDialog({
  position,
  draft,
  onClose,
  onRecorded,
}: {
  position: RollPosition;
  draft: RecordDraft;
  onClose: () => void;
  onRecorded: (next: RollPosition) => void;
}) {
  const refresh = useRefreshRolls();
  const c = draft.candidate;
  const [form, setForm] = useState({
    roll_date: todayIso(),
    buyback: fixed(draft.buyback),
    strike: c ? String(c.strike) : "",
    expiration: c?.expiration ?? "",
    premium: fixed(c?.mid),
    close_fees: fixed(draft.legFees ?? 0),
    open_fees: fixed(draft.legFees ?? 0),
  });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  const record = useMutation({
    mutationFn: () =>
      rollApi.record(position.trade_id, {
        roll_date: form.roll_date,
        buyback: Number(form.buyback),
        strike: Number(form.strike),
        expiration: form.expiration,
        premium: Number(form.premium),
        close_fees: Number(form.close_fees || 0),
        open_fees: Number(form.open_fees || 0),
      }),
    onSuccess: (next) => {
      onRecorded(next);
      refresh();
    },
  });

  const net =
    (Number(form.premium) - Number(form.buyback)) * 100 * position.contracts -
    Number(form.close_fees || 0) -
    Number(form.open_fees || 0);
  const num = { type: "number", step: "any", min: "0", required: true } as const;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Record a roll</DialogTitle>
          <DialogDescription>
            Log a roll you already made at your broker. This closes {callLabel(position)} in your journal and opens
            the replacement. No order is placed.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            record.mutate();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Roll date" type="date" required min={position.open_date} value={form.roll_date} onChange={set("roll_date")} />
            <Field label="Buyback price per share" {...num} value={form.buyback} onChange={set("buyback")} />
            <Field label="New strike" {...num} min="0.01" value={form.strike} onChange={set("strike")} />
            <Field label="New expiration" type="date" required min={position.expiration} value={form.expiration} onChange={set("expiration")} />
            <Field label="New premium per share" {...num} min="0.01" value={form.premium} onChange={set("premium")} />
            <div />
            <Field label="Buyback fees (total $)" {...num} required={false} value={form.close_fees} onChange={set("close_fees")} />
            <Field label="Opening fees (total $)" {...num} required={false} value={form.open_fees} onChange={set("open_fees")} />
          </div>
          <p className="text-sm">Net after fees: <Money value={Math.round(net * 100) / 100} /></p>
          {record.isError && <p role="alert" className="text-sm text-destructive">{errorText(record.error)}</p>}
          <Button type="submit" disabled={record.isPending}>{record.isPending ? "Saving…" : "Save roll to journal"}</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
