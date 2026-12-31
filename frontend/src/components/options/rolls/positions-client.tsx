"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { rollApi, type RollPosition } from "@/lib/cc-roll-api";
import { formatPrice } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { PositionDialog, type PositionDialogTarget } from "./position-dialog";
import { ACCOUNT_LABELS, AlertList, callLabel, errorText, GOAL_LABELS, Money, Stat, todayIso } from "./shared";

export function PositionsClient({ setupTradeId }: { setupTradeId?: number }) {
  const [target, setTarget] = useState<PositionDialogTarget | null>(null);
  const [setupHandled, setSetupHandled] = useState(false);
  const positionsQ = useQuery({ queryKey: ["cc-roll", "positions"], queryFn: rollApi.positions, staleTime: 0 });
  const positions = positionsQ.data?.positions ?? [];
  const alertsQ = useQuery({
    queryKey: ["cc-roll", "alerts"],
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
  const dialogTarget: PositionDialogTarget | null = target ?? (requested ? { kind: "link", call: requested } : null);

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
          Add covered call
        </Button>
      </div>

      {positions.length === 0 && (
        <div className="rounded-md border border-dashed px-4 py-10 text-center text-sm text-muted-foreground">
          No covered calls set up yet.{" "}
          {unlinked.length > 0 ? "Set up one from your journal below or add a new one." : "Add one to start analyzing rolls."}
        </div>
      )}

      {[...groups.values()].map((group) => (
        <section key={group[0].account_id} className="space-y-3">
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            {group[0].account_name}
            <Badge variant="secondary">{ACCOUNT_LABELS[group[0].account_type]}</Badge>
          </h2>
          {group.map((p) => (
            <Card key={p.trade_id} className="gap-3 py-4">
              <CardContent className="space-y-3 px-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 font-medium">
                    {callLabel(p)}
                    <Badge variant="outline">{GOAL_LABELS[p.goal]}</Badge>
                    {p.expiration < todayIso() && <Badge variant="destructive">Expired</Badge>}
                  </div>
                  <div className="flex gap-2">
                    <Button variant="ghost" size="sm" onClick={() => setTarget({ kind: "edit", position: p })}>Edit</Button>
                    <Button size="sm" asChild>
                      <Link href={`/options/rolls/${p.trade_id}`}>Analyze</Link>
                    </Button>
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                  <Stat label="Premium received">{formatPrice(p.premium)}</Stat>
                  <Stat label="Shares">{p.shares_owned.toLocaleString()}</Stat>
                  <Stat label="Contracts used">{p.open_contracts_on_holding} of {p.max_contracts}</Stat>
                  <Stat label="Cost basis">{formatPrice(p.cost_basis)}</Stat>
                  <Stat label="Cumulative premium"><Money value={p.cumulative_premium} /></Stat>
                  <Stat label="Rolls">{p.roll_count}</Stat>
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
              Open covered calls in your journal. Add the account and share details to analyze them.
            </p>
          </CardHeader>
          <CardContent className="divide-y">
            {unlinked.map((call) => (
              <div key={call.trade_id} className="flex items-center justify-between gap-2 py-2 text-sm">
                <span>{callLabel(call)}</span>
                <Button variant="outline" size="sm" onClick={() => setTarget({ kind: "link", call })}>Set up</Button>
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
