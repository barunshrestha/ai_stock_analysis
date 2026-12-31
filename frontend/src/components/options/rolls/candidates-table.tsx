"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";

import type { RollCandidate, RollEvents } from "@/lib/cc-roll-api";
import { changeColor, formatPct, formatPrice } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDay, HIGHLIGHT_LABELS, Money, ROLL_TYPE_LABELS } from "./shared";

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
          Open interest {row.open_interest.toLocaleString()} · spread {row.spread_pct.toFixed(1)}% · breakeven{" "}
          {formatPrice(row.adjusted_breakeven)}
        </p>
      </PopoverContent>
    </Popover>
  );
}

function Flags({ row, events }: { row: RollCandidate; events: RollEvents }) {
  const flags: [boolean, string, boolean][] = [
    [row.earnings_before_expiration, events.earnings_estimated ? "Earnings (est.)" : "Earnings", true],
    [row.ex_dividend_before_expiration,
      `${row.ex_dividend_risk ? "Ex-div risk" : "Ex-div"}${events.ex_dividend_estimated ? " (est.)" : ""}`,
      row.ex_dividend_risk],
    [row.in_the_money, "Still ITM", true],
    [row.below_cost_basis, "Below basis", true],
    [row.stale, "Stale trade", false],
  ];
  const shown = flags.filter(([on]) => on);
  if (shown.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="flex gap-1">
      {shown.map(([, text, warn]) => (
        <Badge key={text} variant="outline" className={warn ? "border-amber-500/50 text-amber-700 dark:text-amber-400" : ""}>
          {text}
        </Badge>
      ))}
    </div>
  );
}

interface Column {
  key: keyof RollCandidate;
  label: string;
  hint?: string;
  render: (row: RollCandidate) => ReactNode;
}

const COLUMNS: Column[] = [
  { key: "score", label: "Score", render: (r) => <Score row={r} /> },
  {
    key: "roll_type",
    label: "Type",
    render: (r) => (
      <div className="space-y-1">
        <div>{ROLL_TYPE_LABELS[r.roll_type]}</div>
        {r.highlights.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {r.highlights.map((h) => <Badge key={h} variant="secondary">{HIGHLIGHT_LABELS[h]}</Badge>)}
          </div>
        )}
      </div>
    ),
  },
  { key: "expiration", label: "Expiration", render: (r) => formatDay(r.expiration) },
  { key: "strike", label: "Strike", render: (r) => formatPrice(r.strike) },
  { key: "days_added", label: "Days added", render: (r) => r.days_added },
  { key: "delta", label: "Delta", render: (r) => r.delta.toFixed(2) },
  {
    key: "net_mid",
    label: "Net at mid",
    hint: "Per share, with the total after fees below",
    render: (r) => (
      <>
        <Money value={r.net_mid} />
        <div className="text-xs text-muted-foreground">{formatPrice(r.net_after_fees)} after fees</div>
      </>
    ),
  },
  { key: "net_worst", label: "Net worst fill", hint: "New bid minus old ask, per share", render: (r) => <Money value={r.net_worst} /> },
  { key: "realized_pnl", label: "Realized P/L", hint: "Realized on the current call", render: (r) => <Money value={r.realized_pnl} /> },
  {
    key: "added_value",
    label: "Added if assigned",
    hint: "Extra money versus assignment at the old strike, if the stock finishes above the new strike",
    render: (r) => <Money value={r.added_value} />,
  },
  {
    key: "annualized_added_value_pct",
    label: "Annualized (est.)",
    hint: "An estimate, not an expected return",
    render: (r) => <span className={changeColor(r.annualized_added_value_pct)}>{formatPct(r.annualized_added_value_pct)}</span>,
  },
  { key: "extrinsic_gain", label: "Extrinsic gain", hint: "Per share", render: (r) => <Money value={r.extrinsic_gain} /> },
  { key: "cumulative_premium", label: "Cumulative premium", render: (r) => <Money value={r.cumulative_premium} /> },
  { key: "total_pnl_if_assigned", label: "Total P/L if assigned", render: (r) => <Money value={r.total_pnl_if_assigned} /> },
];

export function CandidatesTable({
  rows,
  events,
  onRecord,
}: {
  rows: RollCandidate[];
  events: RollEvents;
  onRecord: (row: RollCandidate) => void;
}) {
  const [sort, setSort] = useState<{ key: keyof RollCandidate; desc: boolean }>({ key: "score", desc: true });
  const sorted = useMemo(
    () =>
      [...rows].sort((a, b) => {
        const x = a[sort.key] as number | string | null;
        const y = b[sort.key] as number | string | null;
        if (x === y) return 0;
        if (x == null) return 1;
        if (y == null) return -1;
        return (x < y ? -1 : 1) * (sort.desc ? -1 : 1);
      }),
    [rows, sort],
  );

  return (
    <Table>
      <TableHeader>
        <TableRow>
          {COLUMNS.map((col) => (
            <TableHead
              key={col.key}
              title={col.hint}
              aria-sort={sort.key === col.key ? (sort.desc ? "descending" : "ascending") : "none"}
            >
              <button
                type="button"
                className="inline-flex cursor-pointer items-center gap-1"
                onClick={() => setSort((s) => ({ key: col.key, desc: s.key === col.key ? !s.desc : true }))}
              >
                {col.label}
                {sort.key === col.key && (sort.desc ? <ArrowDown className="size-3" /> : <ArrowUp className="size-3" />)}
              </button>
            </TableHead>
          ))}
          <TableHead>Flags</TableHead>
          <TableHead className="sticky right-0 bg-card"><span className="sr-only">Actions</span></TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {sorted.map((row) => (
          <TableRow key={row.id} className={row.highlights.length ? "bg-primary/5" : undefined}>
            {COLUMNS.map((col) => (
              <TableCell key={col.key} className="tabular-nums">{col.render(row)}</TableCell>
            ))}
            <TableCell><Flags row={row} events={events} /></TableCell>
            <TableCell className="sticky right-0 bg-card">
              <Button variant="outline" size="sm" onClick={() => onRecord(row)}>Record</Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
