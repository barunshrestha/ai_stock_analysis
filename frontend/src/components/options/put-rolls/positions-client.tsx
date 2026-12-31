"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { rollApi, type RollPosition } from "@/lib/csp-roll-api";
import { formatPrice } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { PositionDialog, type PositionDialogTarget } from "./position-dialog";
import { ACCOUNT_LABELS, AlertList, putLabel, errorText, Money, Stat, todayIso } from "./shared";

export function PositionsClient({ setupTradeId }: { setupTradeId?: number }) {
  const [target, setTarget] = useState<PositionDialogTarget | null>(null);
  const [setupHandled, setSetupHandled] = useState(false);
  const positionsQ = useQuery({ queryKey: ["csp-roll", "positions"], queryFn: rollApi.positions, staleTime: 0 });
  const positions = positionsQ.data?.positions ?? [];
  const alertsQ = useQuery({
    queryKey: ["csp-roll", "alerts"],
    queryFn: () => rollApi.alerts(),
    enabled: positions.length > 0,
  });

  if (positionsQ.isPending) return <Skeleton className="h-64 w-full" />;
  if (positionsQ.isError) {
    return (
      <div className="space-y-2">
        <p className="text-sm text-destructive">{errorText(positionsQ.error, "Could not load positions.")}</p>
        <Button variant="outline" size="sm" onClick={() => positionsQ.refetch()}>Try again</Button>
      </div>
    );
  }

  const { unlinked, accounts } = positionsQ.data;
  const requested = !setupHandled && setupTradeId ? unlinked.find((c) => c.trade_id === setupTradeId) : undefined;
  const dialogTarget: PositionDialogTarget | null = target ?? (requested ? { kind: "link", put: requested } : null);

  const groups = new Map<number, RollPosition[]>();
  for (const p of positions) groups.set(p.account_id, [...(groups.get(p.account_id) ?? []), p]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {positions.length > 0 && alertsQ.isFetching && "Checking positions for review alerts…"}
          {alertsQ.isError && "Could not check review alerts."}
          {alertsQ.data && alertsQ.data.failed.length > 0 &&
            `Could not check ${alertsQ.data.failed.length} position(s) for alerts.`}
        </p>
        <Button onClick={() => setTarget({ kind: "new" })}>
          <Plus className="mr-1 size-4" />
          Add put
        </Button>
      </div>

      {positions.length === 0 && (
        <div className="rounded-md border border-dashed px-4 py-10 text-center text-sm text-muted-foreground">
          No puts set up yet.{" "}
          {unlinked.length > 0 ? "Set up one from your journal below or add a new one." : "Add one to start analyzing rolls."}
        </div>
      )}

      {[...groups.values()].map((group) => (
        <section key={group[0].account_id} className="space-y-3">
          <h2 className="flex flex-wrap items-center gap-2 text-lg font-semibold">
            {group[0].account_name}
            <Badge variant="secondary">{ACCOUNT_LABELS[group[0].account_type]}</Badge>
            <span className="text-sm font-normal text-muted-foreground">{formatPrice(group[0].cash_available)} cash available</span>
          </h2>
          {group.map((p) => (
            <Card key={p.trade_id} className="gap-3 py-4">
              <CardContent className="space-y-3 px-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 font-medium">
                    {putLabel(p)}
                    <Badge variant="outline">{p.wants_to_own ? "Wants to own" : "Does not want to own"}</Badge>
                    {p.expiration < todayIso() && <Badge variant="destructive">Expired</Badge>}
                  </div>
                  <div className="flex gap-2">
                    <Button variant="ghost" size="sm" onClick={() => setTarget({ kind: "edit", position: p })}>Edit</Button>
                    <Button size="sm" asChild>
                      <Link href={`/options/put-rolls/${p.trade_id}`}>Analyze</Link>
                    </Button>
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                  <Stat label="Premium received">{formatPrice(p.premium)}</Stat>
                  <Stat label="Cash secured">{formatPrice(p.cash_secured)}</Stat>
                  <Stat label="Effective cost">{formatPrice(p.effective_cost)}</Stat>
                  <Stat label="Max purchase price">{formatPrice(p.max_purchase_price)}</Stat>
                  <Stat label="Cumulative premium"><Money value={p.cumulative_premium} /></Stat>
                  <Stat label="Rolls (defensive)">{p.roll_count} ({p.defensive_roll_count})</Stat>
                </dl>
                <AlertList alerts={(alertsQ.data?.alerts ?? []).filter((a) => a.trade_id === p.trade_id)} />
              </CardContent>
            </Card>
          ))}
        </section>
      ))}

      {unlinked.length > 0 && (
        <Card className="gap-3">
          <CardHeader>
            <CardTitle className="text-base">Needs setup</CardTitle>
            <p className="text-sm text-muted-foreground">
              Open short puts in your journal. Add the account and cash details to analyze them.
            </p>
          </CardHeader>
          <CardContent className="divide-y">
            {unlinked.map((put) => (
              <div key={put.trade_id} className="flex items-center justify-between gap-2 py-2 text-sm">
                <span>{putLabel(put)}</span>
                <Button variant="outline" size="sm" onClick={() => setTarget({ kind: "link", put })}>Set up</Button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {dialogTarget && (
        <PositionDialog
          target={dialogTarget}
          accounts={accounts}
          onClose={() => {
            setTarget(null);
            setSetupHandled(true);
          }}
        />
      )}
    </div>
  );
}
