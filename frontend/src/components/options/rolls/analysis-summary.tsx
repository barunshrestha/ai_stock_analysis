"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";

import { rollApi, type RollAnalysis, type RollCandidate, type RollPosition } from "@/lib/cc-roll-api";
import { formatPct, formatPrice } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ACCOUNT_LABELS, AlertList, formatDay, GOAL_LABELS, Money, ROLL_TYPE_LABELS, Stat } from "./shared";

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
  const e = analysis?.events;
  return (
    <Card className="gap-4">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">Current position</CardTitle>
          <Badge variant="secondary">{position.account_name} · {ACCOUNT_LABELS[position.account_type]}</Badge>
          <Badge variant="outline">{GOAL_LABELS[position.goal]}</Badge>
          {c?.in_the_money && <Badge variant="destructive">In the money</Badge>}
          {c?.stale && <Badge variant="outline">Last trade over 5 trading days ago</Badge>}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-6">
          <Stat label="Opened">{formatDay(position.open_date)}</Stat>
          <Stat label="Premium received">{formatPrice(position.premium)}</Stat>
          <Stat label="Shares / cost basis">{position.shares_owned.toLocaleString()} @ {formatPrice(position.cost_basis)}</Stat>
          <Stat label="Cumulative premium"><Money value={position.cumulative_premium} /></Stat>
          <Stat label="Rolls">{position.roll_count}</Stat>
          <Stat label="Adjusted breakeven">{formatPrice(position.adjusted_breakeven)}</Stat>
          {c && e && (
            <>
              <Stat label="Stock price">{formatPrice(c.spot)}</Stat>
              <Stat label="Call mid (bid / ask)">{formatPrice(c.mid)} ({c.bid.toFixed(2)} / {c.ask.toFixed(2)})</Stat>
              <Stat label="Days left">{c.dte}</Stat>
              <Stat label="Delta">{c.delta?.toFixed(2) ?? "—"}</Stat>
              <Stat label="Intrinsic / extrinsic">{formatPrice(c.intrinsic)} / {formatPrice(c.extrinsic)}</Stat>
              <Stat label="Profit captured">{formatPct(c.profit_captured_pct)}</Stat>
              <Stat label="Unrealized P/L"><Money value={c.unrealized_pnl} /></Stat>
              <Stat label="Earnings">
                {e.earnings_date ? `${formatDay(e.earnings_date)}${e.earnings_estimated ? " (est.)" : ""}` : e.unavailable ? "Unavailable" : "None listed"}
              </Stat>
              <Stat label="Ex-dividend">
                {e.ex_dividend_date
                  ? `${formatDay(e.ex_dividend_date)}${e.ex_dividend_estimated ? " (est.)" : ""}${e.dividend_amount ? ` · ${formatPrice(e.dividend_amount)}` : ""}`
                  : e.unavailable ? "Unavailable" : "None listed"}
              </Stat>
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

function Option({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-base">{title}</CardTitle>
        <p className="text-xs text-muted-foreground">{note}</p>
      </CardHeader>
      <CardContent className="space-y-3 px-4">{children}</CardContent>
    </Card>
  );
}

export function Alternatives({ analysis, onRecord }: { analysis: RollAnalysis; onRecord: (c: RollCandidate) => void }) {
  const { hold, close, roll } = analysis.alternatives;
  const strike = formatPrice(analysis.position.strike);
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Option
        title="Hold or accept assignment"
        note={hold.in_the_money ? "In the money now. Shares would be called away at this price." : "Out of the money now."}
      >
        <dl className="space-y-2">
          <Line label={`Expires worthless below ${strike}, premium kept`}><Money value={hold.premium_kept} /></Line>
          <Line label={`Assigned at ${strike}, total P/L`}><Money value={hold.pnl_if_assigned} /></Line>
        </dl>
      </Option>
      <Option title="Buy to close only" note="Keep the shares with no call against them.">
        <dl className="space-y-2">
          <Line label="Cost at mid, with fees">{formatPrice(close.cost_mid)}</Line>
          <Line label="Cost at ask, with fees">{formatPrice(close.cost_ask)}</Line>
          <Line label="Realized P/L on this call"><Money value={close.realized_pnl} /></Line>
          <Line label="Cumulative premium"><Money value={close.cumulative_premium} /></Line>
        </dl>
      </Option>
      <Option
        title="Roll"
        note={roll ? `Top score: ${ROLL_TYPE_LABELS[roll.roll_type].toLowerCase()} to $${roll.strike} on ${formatDay(roll.expiration)}` : "No roll passes these filters."}
      >
        {roll ? (
          <>
            <dl className="space-y-2">
              <Line label="Net after fees"><Money value={roll.net_after_fees} /></Line>
              <Line label="Realized P/L on this call"><Money value={roll.realized_pnl} /></Line>
              <Line label="Days added">{roll.days_added}</Line>
              <Line label={`Assigned at ${formatPrice(roll.strike)}, total P/L`}><Money value={roll.total_pnl_if_assigned} /></Line>
            </dl>
            {roll.in_the_money && <p className="text-xs text-amber-700 dark:text-amber-400">The new call is still in the money.</p>}
            <Button variant="outline" size="sm" onClick={() => onRecord(roll)}>Record this roll</Button>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">Consider holding for assignment or closing.</p>
        )}
      </Option>
    </div>
  );
}

export function ChainHistory({ tradeId }: { tradeId: number }) {
  const chainQ = useQuery({ queryKey: ["cc-roll", "chain", tradeId], queryFn: () => rollApi.chain(tradeId) });
  if (chainQ.isPending) return <Skeleton className="h-24 w-full" />;
  if (chainQ.isError) return <p className="text-sm text-destructive">Could not load roll history.</p>;
  const chain = chainQ.data;
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle className="text-base">Roll history</CardTitle>
        <p className="text-sm text-muted-foreground">
          {chain.roll_count} {chain.roll_count === 1 ? "roll" : "rolls"} · cumulative premium <Money value={chain.cumulative_premium} />
        </p>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              {["Call", "Opened", "Premium", "Buyback", "Fees", "Cumulative", "Status"].map((h) => <TableHead key={h}>{h}</TableHead>)}
            </TableRow>
          </TableHeader>
          <TableBody>
            {chain.links.map((l) => (
              <TableRow key={l.trade_id}>
                <TableCell>
                  <Link href={`/options/${l.trade_id}`} className="hover:underline">${l.strike} · {formatDay(l.expiration)}</Link>
                </TableCell>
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
