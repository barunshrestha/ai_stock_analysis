"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { ApiError } from "@/lib/api";
import { rollApi } from "@/lib/csp-roll-api";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { AlertList, Money } from "./shared";

/** Entry point from a journal trade: review alerts for linked puts, setup for the rest. */
export function TradeRollPanel({ tradeId }: { tradeId: number }) {
  const positionQ = useQuery({
    queryKey: ["csp-roll", "position", tradeId],
    queryFn: () => rollApi.position(tradeId),
    retry: false,
    staleTime: 0,
  });
  const alertsQ = useQuery({
    queryKey: ["csp-roll", "alerts", tradeId],
    queryFn: () => rollApi.alerts(tradeId),
    enabled: positionQ.isSuccess,
  });

  if (positionQ.isPending) return <Skeleton className="h-16 w-full" />;
  const position = positionQ.data;
  const unlinked = positionQ.error instanceof ApiError && positionQ.error.status === 404;

  return (
    <Card className="py-4">
      <CardContent className="space-y-3 px-4">
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <p>
            <span className="font-medium">Roll analyzer</span>{" "}
            <span className="text-muted-foreground">
              {position ? (
                <>
                  · {position.account_name} · {position.roll_count} {position.roll_count === 1 ? "roll" : "rolls"} ·
                  cumulative premium <Money value={position.cumulative_premium} />
                </>
              ) : unlinked ? (
                "· Add your account and cash details to compare rolls."
              ) : (
                "· Could not load roll details."
              )}
            </span>
          </p>
          <Button variant="outline" size="sm" asChild>
            <Link href={unlinked ? `/options/put-rolls?setup=${tradeId}` : `/options/put-rolls/${tradeId}`}>Analyze roll</Link>
          </Button>
        </div>
        {alertsQ.isLoading && <p className="text-xs text-muted-foreground">Checking for review alerts…</p>}
        {(alertsQ.isError || (alertsQ.data?.failed.length ?? 0) > 0) && (
          <p className="text-xs text-muted-foreground">Could not check review alerts.</p>
        )}
        <AlertList alerts={alertsQ.data?.alerts ?? []} />
      </CardContent>
    </Card>
  );
}
