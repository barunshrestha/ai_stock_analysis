"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";

import { rollApi, type RollAnalysis, type RollCandidate, type RollPosition } from "@/lib/csp-roll-api";
import { formatPct, formatPrice } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ACCOUNT_LABELS, AlertList, earningsLabel, formatDay, KIND_LABELS, Money, ROLL_TYPE_LABELS, Stat } from "./shared";

export function PositionSummary({
  position,
  analysis,
  onDismissed,
}: {
  position: RollPosition;
  analysis?: RollAnalysis;
  onDismissed: (id: number) => void;
}) {
  const c = analysis?.current;
  return (
    <Card className="gap-4">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">Current position</CardTitle>
          <Badge variant="secondary">{position.account_name} · {ACCOUNT_LABELS[position.account_type]}</Badge>
          <Badge variant="outline">{position.wants_to_own ? "Wants to own" : "Does not want to own"}</Badge>
          {c?.in_the_money && <Badge variant="destructive">In the money</Badge>}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-6">
          <Stat label="Opened">{formatDay(position.open_date)}</Stat>
          <Stat label="Premium received">{formatPrice(position.premium)}</Stat>
          <Stat label="Cumulative premium"><Money value={position.cumulative_premium} /></Stat>
          <Stat label="Effective cost">{formatPrice(position.effective_cost)}</Stat>
          <Stat label="Max purchase price">{formatPrice(position.max_purchase_price)}</Stat>
          <Stat label="Cash available">{formatPrice(position.cash_available)}</Stat>
          <Stat label="Cash secured">{formatPrice(position.cash_secured)}</Stat>
          <Stat label="Rolls">{position.roll_count}</Stat>
          <Stat label="Defensive rolls used">
            {position.defensive_roll_count}{analysis && ` of ${analysis.filters.max_defensive_rolls}`}
          </Stat>
          {c && analysis && (
            <>
              <Stat label="Stock price">{formatPrice(c.spot)}</Stat>
              <Stat label="Put mid (bid / ask)">{formatPrice(c.mid)} ({c.bid.toFixed(2)} / {c.ask.toFixed(2)})</Stat>
              <Stat label="Days left">{c.dte}</Stat>
              <Stat label="Delta">{c.delta?.toFixed(2) ?? "—"}</Stat>
              <Stat label="Intrinsic / extrinsic">{formatPrice(c.intrinsic)} / {formatPrice(c.extrinsic)}</Stat>
              <Stat label="Profit captured">{formatPct(c.profit_captured_pct)}</Stat>
              <Stat label="Unrealized P/L"><Money value={c.unrealized_pnl} /></Stat>
              <Stat label="Earnings">{earningsLabel(analysis.earnings)}</Stat>
            </>
          )}
        </dl>
        {analysis && <AlertList alerts={analysis.alerts} onDismissed={onDismissed} />}
      </CardContent>
    </Card>
  );
}

function Line({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-3 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-right font-medium tabular-nums">{children}</dd>
    </div>
  );
}

function Option({ title, note, tag, children }: { title: string; note: string; tag?: string; children: ReactNode }) {
  return (
    <Card className={`gap-3 py-4 ${tag ? "border-primary" : ""}`}>
      <CardHeader className="px-4">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">{title}</CardTitle>
          {tag && <Badge>{tag}</Badge>}
        </div>
        <p className="text-xs text-muted-foreground">{note}</p>
      </CardHeader>
      <CardContent className="space-y-3 px-4">{children}</CardContent>
    </Card>
  );
}

export function Alternatives({ analysis, onRecord }: { analysis: RollAnalysis; onRecord: (c: RollCandidate) => void }) {
  const { hold, close, assign, roll } = analysis.alternatives;
  const call = assign.covered_call;
  const strike = formatPrice(analysis.position.strike);
  const tag = (key: "close" | "assign") =>
    analysis.suggestion === key ? (analysis.loss_limit_hit ? "Consider first" : "Suggested") : undefined;

  const holdCard = (
    <Option
      key="hold"
      title="Hold to expiration"
      note={hold.in_the_money ? "In the money now. You would be assigned at this price." : "Out of the money now."}
    >
      <dl className="space-y-2">
        <Line label={`Expires worthless above ${strike}, premium kept`}><Money value={hold.premium_kept} /></Line>
        <Line label="P/L if it expires at today's price"><Money value={hold.pnl_at_spot} /></Line>
      </dl>
    </Option>
  );
  const closeCard = (
    <Option key="close" title="Buy to close now" note="End the position and release the cash." tag={tag("close")}>
      <dl className="space-y-2">
        <Line label="Cost at mid, with fees">{formatPrice(close.cost_mid)}</Line>
        <Line label="Cost at ask, with fees">{formatPrice(close.cost_ask)}</Line>
        <Line label="Realized P/L on this put"><Money value={close.realized_pnl} /></Line>
        <Line label="Cumulative premium"><Money value={close.cumulative_premium} /></Line>
        <Line label="Cash released, after cost">{formatPrice(close.cash_released)}</Line>
      </dl>
    </Option>
  );

  return (
    <div className="grid gap-4 md:grid-cols-2">
      {analysis.loss_limit_hit ? [closeCard, holdCard] : [holdCard, closeCard]}
      <Option
        title="Take assignment and sell covered calls"
        note={`Buy ${assign.shares.toLocaleString()} shares at ${strike}.`}
        tag={tag("assign")}
      >
        <dl className="space-y-2">
          <Line label="Cash used">{formatPrice(assign.cash_used)}</Line>
          <Line label="Effective cost">{formatPrice(assign.effective_cost)}</Line>
          <Line label="P/L at today's price"><Money value={assign.pnl_at_spot} /></Line>
          {call && (
            <>
              <Line label={`Est. $${call.strike} call, ${formatDay(call.expiration)}`}><Money value={call.premium} /></Line>
              <Line label="Effective cost after that call">{formatPrice(call.effective_cost_after)}</Line>
            </>
          )}
        </dl>
        <p className="text-xs text-muted-foreground">
          {call
            ? `Estimate from today's quotes at ${call.delta.toFixed(2)} delta. Prices will differ after assignment. `
            : "No 30–45 day call at or above your effective cost could be estimated. "}
          <Link href="/options/calls" className="underline">Open the covered call screener</Link>
        </p>
      </Option>
      <Option
        title="Roll"
        note={roll
          ? `Top score: ${ROLL_TYPE_LABELS[roll.roll_type].toLowerCase()} to ${roll.contracts}× $${roll.strike} on ${formatDay(roll.expiration)}`
          : "No favorable roll."}
      >
        {roll ? (
          <>
            <dl className="space-y-2">
              <Line label="Net after fees"><Money value={roll.net_after_fees} /></Line>
              <Line label="Realized P/L on this put"><Money value={roll.realized_pnl} /></Line>
              <Line label="Days added">{roll.days_added}</Line>
              <Line label="New effective cost">{formatPrice(roll.effective_cost)}</Line>
              <Line label="Cash freed"><Money value={roll.cash_freed} /></Line>
            </dl>
            {roll.in_the_money && <p className="text-xs text-amber-700 dark:text-amber-400">The new put is still in the money.</p>}
            <Button variant="outline" size="sm" onClick={() => onRecord(roll)}>Record this roll</Button>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">See the reason under Roll candidates.</p>
        )}
      </Option>
    </div>
  );
}

export function ChainHistory({ tradeId }: { tradeId: number }) {
  const chainQ = useQuery({ queryKey: ["csp-roll", "chain", tradeId], queryFn: () => rollApi.chain(tradeId) });
  if (chainQ.isPending) return <Skeleton className="h-24 w-full" />;
  if (chainQ.isError) return <p className="text-sm text-destructive">Could not load roll history.</p>;
  const chain = chainQ.data;
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle className="text-base">Roll history</CardTitle>
        <p className="text-sm text-muted-foreground">
          {chain.roll_count} {chain.roll_count === 1 ? "roll" : "rolls"} ({chain.defensive_roll_count} defensive) · cumulative
          premium <Money value={chain.cumulative_premium} />
        </p>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              {["Put", "Roll", "Opened", "Premium", "Buyback", "Fees", "Cumulative", "Status"].map((h) => <TableHead key={h}>{h}</TableHead>)}
            </TableRow>
          </TableHeader>
          <TableBody>
            {chain.links.map((l) => (
              <TableRow key={l.trade_id}>
                <TableCell>
                  <Link href={`/options/${l.trade_id}`} className="hover:underline">{l.contracts}× ${l.strike} · {formatDay(l.expiration)}</Link>
                </TableCell>
                <TableCell>{l.roll_kind ? KIND_LABELS[l.roll_kind] : "Original"}</TableCell>
                <TableCell>{formatDay(l.open_date)}</TableCell>
                <TableCell>{formatPrice(l.premium)}</TableCell>
                <TableCell>{formatPrice(l.buyback)}</TableCell>
                <TableCell>{formatPrice(l.open_fees + l.close_fees)}</TableCell>
                <TableCell><Money value={l.cumulative_premium} /></TableCell>
                <TableCell className="capitalize">{l.status}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}
