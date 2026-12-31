"use client";

import type { Earnings, RollCandidate } from "@/lib/csp-roll-api";
import { formatPct, formatPrice } from "@/lib/format";
import { ExplainTitle } from "@/components/options/explain-title";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { earningsLabel, formatDay, HIGHLIGHT_LABELS, Money, ROLL_TYPE_LABELS } from "./shared";

const WARN = "border-amber-500/50 text-amber-700 dark:text-amber-400";

const COLUMNS: [string, string][] = [
  ["Score", "A 0–100 rank on fixed ranges. Defensive: added value per day 30, delta reduction 25, extrinsic gain 15, liquidity 15, fewer days 15. Income: annualized extrinsic gain 35, scanner score 30, liquidity 20, fewer days 15. Earnings and a debit at the worst fill each cost 10. The scanner score is relative to the other puts in that scan."],
  ["Type", "Out keeps the strike and expires later. Down and out lowers the strike and expires later. Down lowers the strike on the same expiration. Up and out raises the strike and expires later."],
  ["Expiration", "The date the new put expires."],
  ["Strike", "The price per share you would pay for the stock if the new put is assigned."],
  ["Days added", "Calendar days from the current expiration to the new one."],
  ["Delta", "A model estimate, shown as a positive number. It is also a rough chance of the new put finishing in the money."],
  ["Net at mid", "New mid minus old mid, per share. Below it is the total after fees for buying back every current contract and selling the new ones."],
  ["Net worst fill", "New bid minus old ask, per share. This is the result if you cross the spread on both legs."],
  ["Realized P/L", "The gain or loss locked in on the current put: premium received minus the current mid, times 100 per contract."],
  ["Extrinsic gain", "Extra time value per share in the new put compared with the current one."],
  ["Annualized (est.)", "Extrinsic gain divided by the new strike, scaled to a year over the days added. An estimate, not an expected return. Blank when no days are added."],
  ["Added if assigned", "Strike reduction plus net credit, times 100 per contract, minus fees. Assumes the stock ends below the new strike."],
  ["Cash secured", "Cash set aside for the new put: new strike × 100 × contracts."],
  ["Cash freed", "Cash released from collateral by the roll. Negative means the new put needs more cash."],
  ["Effective cost", "New strike minus the cumulative premium per share across this roll chain, after buybacks and fees."],
  ["Earnings", "The next earnings date. Dates marked est. are not confirmed."],
];

function Score({ row }: { row: RollCandidate }) {
  return (
    <Popover>
      <PopoverTrigger
        className="cursor-pointer font-semibold underline decoration-dotted underline-offset-4"
        aria-label={`Score ${row.score}, show breakdown`}
      >
        {row.score.toFixed(1)}
      </PopoverTrigger>
      <PopoverContent className="w-72">
        <p className="font-medium">Score {row.score.toFixed(1)} / 100</p>
        <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
          {row.score_breakdown.map((part) => (
            <li key={part.label} className="flex justify-between gap-3">
              <span>{part.label}</span>
              <span className="tabular-nums">
                {part.max ? `${part.points.toFixed(1)} / ${part.max}` : part.points.toFixed(0)}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-2 border-t pt-2 text-xs text-muted-foreground">
          Open interest {row.open_interest.toLocaleString()} · spread {row.spread_pct.toFixed(1)}% · cumulative premium{" "}
          {formatPrice(row.cumulative_premium)}
        </p>
      </PopoverContent>
    </Popover>
  );
}

export function CandidatesTable({
  rows,
  earnings,
  onRecord,
}: {
  rows: RollCandidate[];
  earnings: Earnings;
  onRecord: (row: RollCandidate) => void;
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          {COLUMNS.map(([label, explanation]) => (
            <TableHead key={label}><ExplainTitle label={label} explanation={explanation} /></TableHead>
          ))}
          <TableHead className="sticky right-0 bg-card"><span className="sr-only">Actions</span></TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={r.id} className={`tabular-nums ${r.highlights.length ? "bg-primary/5" : ""}`}>
            <TableCell><Score row={r} /></TableCell>
            <TableCell>
              <div className="space-y-1">
                <div>{ROLL_TYPE_LABELS[r.roll_type]}</div>
                <div className="flex flex-wrap gap-1">
                  {r.highlights.map((h) => <Badge key={h} variant="secondary">{HIGHLIGHT_LABELS[h]}</Badge>)}
                  {r.in_the_money && <Badge variant="outline" className={WARN}>Still ITM</Badge>}
                  {r.over_concentrated && <Badge variant="outline" className={WARN}>{r.concentration_pct.toFixed(0)}% of account</Badge>}
                </div>
              </div>
            </TableCell>
            <TableCell>{formatDay(r.expiration)}</TableCell>
            <TableCell>{formatPrice(r.strike)}</TableCell>
            <TableCell>{r.days_added}</TableCell>
            <TableCell>{r.delta.toFixed(2)}</TableCell>
            <TableCell>
              <Money value={r.net_mid} />
              <div className="text-xs text-muted-foreground">{formatPrice(r.net_after_fees)} after fees</div>
            </TableCell>
            <TableCell><Money value={r.net_worst} /></TableCell>
            <TableCell><Money value={r.realized_pnl} /></TableCell>
            <TableCell><Money value={r.extrinsic_gain} /></TableCell>
            <TableCell>{formatPct(r.annualized_extrinsic_gain_pct)}</TableCell>
            <TableCell><Money value={r.added_value} /></TableCell>
            <TableCell>{formatPrice(r.cash_secured)}</TableCell>
            <TableCell><Money value={r.cash_freed} /></TableCell>
            <TableCell>{formatPrice(r.effective_cost)}</TableCell>
            <TableCell>
              {earningsLabel(earnings)}
              {r.earnings_before_expiration && <div><Badge variant="outline" className={WARN}>Before expiration</Badge></div>}
            </TableCell>
            <TableCell className="sticky right-0 bg-card">
              <Button variant="outline" size="sm" onClick={() => onRecord(r)}>Record</Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
