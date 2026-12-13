"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";

import { ApiError, api, type InsiderStockRollup, type InsiderTrade } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";

type SideFilter = "all" | "buy" | "sell";

const FILTERS: { id: SideFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "buy", label: "Buy" },
  { id: "sell", label: "Sell" },
];

function money(value: number | null): string {
  if (value == null) return "—";
  return value.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  });
}

function shares(value: number): string {
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(`${value}T12:00:00`);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Failed to load insider trades.";
}

/** Regroup every loaded page. Same rules as the API rollup for one page. */
function rollupSide(trades: InsiderTrade[], side: "buy" | "sell"): InsiderStockRollup[] {
  const grouped = new Map<string, InsiderStockRollup>();
  for (const trade of trades) {
    if (trade.side !== side) continue;
    const current = grouped.get(trade.symbol) ?? {
      symbol: trade.symbol,
      trade_count: 0,
      shares: 0,
      value: null,
      latest_transaction_date: null,
    };
    current.trade_count += 1;
    current.shares += trade.shares;
    if (trade.value != null) current.value = (current.value ?? 0) + trade.value;
    if (
      trade.transaction_date &&
      (!current.latest_transaction_date || trade.transaction_date > current.latest_transaction_date)
    ) {
      current.latest_transaction_date = trade.transaction_date;
    }
    grouped.set(trade.symbol, current);
  }
  return Array.from(grouped.values()).sort((a, b) => {
    if (a.value == null && b.value == null) {
      if (b.shares !== a.shares) return b.shares - a.shares;
      return a.symbol.localeCompare(b.symbol);
    }
    if (a.value == null) return 1;
    if (b.value == null) return -1;
    if (b.value !== a.value) return b.value - a.value;
    if (b.shares !== a.shares) return b.shares - a.shares;
    return a.symbol.localeCompare(b.symbol);
  });
}

function RollupTable({ title, rows, tone }: { title: string; rows: InsiderStockRollup[]; tone: "buy" | "sell" }) {
  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold tracking-wide">{title}</h2>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No {tone === "buy" ? "purchases" : "sales"} in the loaded pages.</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Symbol</TableHead>
              <TableHead className="text-right">Trades</TableHead>
              <TableHead className="text-right">Shares</TableHead>
              <TableHead className="text-right">Value</TableHead>
              <TableHead>Latest</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.symbol}>
                <TableCell>
                  <Link href={`/stocks/${row.symbol}`} className="font-mono font-medium hover:underline">
                    {row.symbol}
                  </Link>
                </TableCell>
                <TableCell className="text-right tabular-nums">{row.trade_count}</TableCell>
                <TableCell className="text-right tabular-nums">{shares(row.shares)}</TableCell>
                <TableCell className={cn("text-right tabular-nums", tone === "buy" ? "text-positive" : "text-negative")}>
                  {money(row.value)}
                </TableCell>
                <TableCell className="text-muted-foreground">{formatDate(row.latest_transaction_date)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  );
}

export function InsidersClient() {
  const [filter, setFilter] = useState<SideFilter>("all");
  const query = useInfiniteQuery({
    queryKey: ["insiders-latest"],
    queryFn: ({ pageParam }) => api.insidersLatest(pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more ? last.page + 1 : undefined),
    staleTime: 15 * 60_000,
  });

  const trades = useMemo(() => {
    const seen = new Set<string>();
    const rows: InsiderTrade[] = [];
    for (const page of query.data?.pages ?? []) {
      for (const trade of page.trades) {
        if (seen.has(trade.id)) continue;
        seen.add(trade.id);
        rows.push(trade);
      }
    }
    return rows;
  }, [query.data]);

  const visibleTrades = useMemo(
    () => (filter === "all" ? trades : trades.filter((trade) => trade.side === filter)),
    [trades, filter],
  );
  const bought = useMemo(() => rollupSide(visibleTrades, "buy"), [visibleTrades]);
  const sold = useMemo(() => rollupSide(visibleTrades, "sell"), [visibleTrades]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Insider trading</h1>
          <p className="text-sm text-muted-foreground">
            Latest Form 4 purchases and sales. Awards and gifts are left out.
          </p>
        </div>
        <div className="inline-flex rounded-md border p-0.5">
          {FILTERS.map((item) => (
            <Button
              key={item.id}
              type="button"
              size="sm"
              variant={filter === item.id ? "default" : "ghost"}
              className="h-8 px-3"
              onClick={() => setFilter(item.id)}
            >
              {item.label}
            </Button>
          ))}
        </div>
      </div>

      {query.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      ) : query.isError && trades.length === 0 ? (
        <p className="text-sm text-destructive">{errorMessage(query.error)}</p>
      ) : trades.length === 0 && !query.hasNextPage ? (
        <p className="text-sm text-muted-foreground">No insider purchases or sales in the latest filings.</p>
      ) : (
        <>
          <div className="grid gap-6 lg:grid-cols-2">
            {filter !== "sell" && <RollupTable title="Bought" rows={bought} tone="buy" />}
            {filter !== "buy" && <RollupTable title="Sold" rows={sold} tone="sell" />}
          </div>

          <section className="space-y-2">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold tracking-wide">Trades</h2>
              <Badge variant="secondary">{visibleTrades.length}</Badge>
            </div>
            {visibleTrades.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                {query.hasNextPage
                  ? "None of the loaded filings match this filter. Load the next page to keep looking."
                  : "No trades match this filter."}
              </p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Insider</TableHead>
                    <TableHead>Symbol</TableHead>
                    <TableHead>Side</TableHead>
                    <TableHead className="text-right">Shares</TableHead>
                    <TableHead className="text-right">Price</TableHead>
                    <TableHead className="text-right">Value</TableHead>
                    <TableHead>Date</TableHead>
                    <TableHead>Filing</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {visibleTrades.map((trade) => (
                    <TableRow key={trade.id}>
                      <TableCell>
                        <div className="font-medium">{trade.reporting_name}</div>
                        {trade.owner_type && (
                          <div className="text-xs text-muted-foreground">{trade.owner_type}</div>
                        )}
                      </TableCell>
                      <TableCell>
                        <Link href={`/stocks/${trade.symbol}`} className="font-mono hover:underline">
                          {trade.symbol}
                        </Link>
                      </TableCell>
                      <TableCell>
                        <span className={trade.side === "buy" ? "text-positive" : "text-negative"}>
                          {trade.side === "buy" ? "Buy" : "Sell"}
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{shares(trade.shares)}</TableCell>
                      <TableCell className="text-right tabular-nums">{money(trade.price)}</TableCell>
                      <TableCell className="text-right tabular-nums">{money(trade.value)}</TableCell>
                      <TableCell className="text-muted-foreground">{formatDate(trade.transaction_date)}</TableCell>
                      <TableCell>
                        {trade.filing_url ? (
                          <a
                            href={trade.filing_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sm hover:underline"
                          >
                            Filing
                          </a>
                        ) : (
                          "—"
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
            {query.isError && (
              <p className="text-sm text-destructive">{errorMessage(query.error)}</p>
            )}
            {query.hasNextPage && (
              <Button
                type="button"
                variant="outline"
                disabled={query.isFetchingNextPage}
                onClick={() => query.fetchNextPage()}
              >
                {query.isFetchingNextPage ? "Loading…" : "Load more"}
              </Button>
            )}
          </section>
        </>
      )}
    </div>
  );
}
