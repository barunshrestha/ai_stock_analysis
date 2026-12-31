"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ApiError } from "@/lib/api";
import { rollApi, type AnalyzeRequest, type RollCandidate, type RollProfile } from "@/lib/cc-roll-api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Alternatives, ChainHistory, PositionSummary } from "./analysis-summary";
import { CandidatesTable } from "./candidates-table";
import { PositionDialog } from "./position-dialog";
import { RecordRollDialog, type RecordDraft } from "./record-roll-dialog";
import { RollFiltersCard } from "./roll-filters";
import { callLabel, errorText, formatDay, HIGHLIGHT_LABELS, Money, todayIso } from "./shared";

export function AnalyzerClient({ tradeId }: { tradeId: number }) {
  const router = useRouter();
  const [applied, setApplied] = useState<AnalyzeRequest | null>(null);
  const [dismissed, setDismissed] = useState<number[]>([]);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<RecordDraft | null>(null);

  const positionQ = useQuery({
    queryKey: ["cc-roll", "position", tradeId],
    queryFn: () => rollApi.position(tradeId),
    retry: false,
    staleTime: 0,
  });
  const profilesQ = useQuery({ queryKey: ["cc-roll-profiles"], queryFn: rollApi.profiles, staleTime: Infinity });
  const accountsQ = useQuery({ queryKey: ["cc-roll", "positions"], queryFn: rollApi.positions, enabled: editing });

  const position = positionQ.data;
  const profiles = profilesQ.data?.profiles ?? [];
  // Pin the starting profile so later profile edits don't silently change the analysis.
  const [pinned, setPinned] = useState<RollProfile | null>(null);
  const initialProfile = pinned ?? profiles.find((p) => p.name === "Balanced") ?? profiles[0];
  if (!pinned && initialProfile) setPinned(initialProfile);
  const request: AnalyzeRequest | null =
    applied ?? (initialProfile ? { filters: initialProfile.filters, scoring_mode: null, allow_below_cost_basis: false } : null);
  const analyzable = position?.status === "open" && position.expiration >= todayIso();

  const analysisQ = useQuery({
    queryKey: ["cc-roll", "analysis", tradeId, request],
    queryFn: () => rollApi.analyze(tradeId, request!),
    enabled: analyzable && request != null,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    retry: false,
  });

  const back = (
    <Button variant="ghost" size="sm" asChild>
      <Link href="/options/rolls"><ArrowLeft className="mr-1 size-4" />All positions</Link>
    </Button>
  );

  if (positionQ.isPending) return <Skeleton className="h-96 w-full" />;
  if (!position) {
    const missing = positionQ.error instanceof ApiError && positionQ.error.status === 404;
    return (
      <div className="space-y-3">
        {back}
        <p className="text-sm text-destructive">
          {missing ? "This call is not set up for roll analysis." : errorText(positionQ.error, "Could not load this position.")}
        </p>
        {missing ? (
          <Button variant="outline" size="sm" asChild><Link href={`/options/rolls?setup=${tradeId}`}>Set up position</Link></Button>
        ) : (
          <Button variant="outline" size="sm" onClick={() => positionQ.refetch()}>Try again</Button>
        )}
      </div>
    );
  }

  const analysis = analysisQ.data && {
    ...analysisQ.data,
    alerts: analysisQ.data.alerts.filter((a) => !dismissed.includes(a.id)),
  };
  const record = (candidate?: RollCandidate) =>
    setDraft({
      candidate,
      buyback: analysis?.current.mid,
      legFees: (analysis?.filters.fee_per_contract ?? 0.65) * position.contracts,
    });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-2">
          {back}
          <h1 className="text-2xl font-semibold tracking-tight">{callLabel(position)}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" asChild><Link href={`/options/${tradeId}`}>Journal entry</Link></Button>
          <Button variant="outline" size="sm" onClick={() => setEditing(true)}>Edit position</Button>
          {position.status === "open" && <Button variant="outline" size="sm" onClick={() => record()}>Record roll</Button>}
        </div>
      </div>

      <PositionSummary position={position} analysis={analysis} onDismissed={(id) => setDismissed((d) => [...d, id])} />

      {!analyzable && (
        <p className="text-sm text-muted-foreground">
          {position.status === "open" ? "This call has expired. Close it in the journal." : "This call is no longer open."}
        </p>
      )}
      {analyzable && (profilesQ.isPending || analysisQ.isLoading) && (
        <div className="space-y-2" aria-live="polite">
          <p className="text-sm text-muted-foreground">Loading option chains…</p>
          <Skeleton className="h-48 w-full" />
        </div>
      )}
      {profilesQ.isError && <p className="text-sm text-destructive">Could not load roll profiles.</p>}
      {analysisQ.isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border p-4 text-sm">
          <p className="text-destructive">{errorText(analysisQ.error, "The analysis failed.")}</p>
          <Button variant="outline" size="sm" onClick={() => analysisQ.refetch()}>Try again</Button>
        </div>
      )}

      {analysis && <Alternatives analysis={analysis} onRecord={record} />}

      {analyzable && initialProfile && (
        <RollFiltersCard
          key={position.goal}
          profiles={profiles}
          initialProfile={initialProfile}
          defaultMode={position.goal === "keep_shares" ? "defensive" : "income"}
          busy={analysisQ.isFetching}
          onApply={(next) => {
            if (JSON.stringify(next) === JSON.stringify(request)) analysisQ.refetch();
            else setApplied(next);
          }}
        />
      )}

      {analysis && (
        <Card className={analysisQ.isFetching ? "gap-3 opacity-60" : "gap-3"}>
          <CardHeader>
            <CardTitle className="text-base">Roll candidates ({analysis.total_matches})</CardTitle>
            <p className="text-sm text-muted-foreground">
              {analysis.scoring_mode === "defensive" ? "Defensive" : "Income"} scoring · analyzed{" "}
              {new Date(analysis.scanned_at).toLocaleString()}
              {analysis.total_matches > analysis.candidates.length && ` · showing the top ${analysis.candidates.length}`}
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            {analysis.empty_message ? (
              <p className="rounded-md border border-dashed p-4 text-sm">{analysis.empty_message}</p>
            ) : (
              <>
                <div className="grid gap-3 sm:grid-cols-3">
                  {(Object.keys(HIGHLIGHT_LABELS) as (keyof typeof HIGHLIGHT_LABELS)[]).map((key) => {
                    const pick = analysis.candidates.find((c) => c.id === analysis.highlights[key]);
                    return (
                      <div key={key} className="rounded-md border p-3 text-sm">
                        <p className="text-xs text-muted-foreground">{HIGHLIGHT_LABELS[key]}</p>
                        {pick ? (
                          <p>${pick.strike} · {formatDay(pick.expiration)} · <Money value={pick.net_mid} />/share</p>
                        ) : (
                          <p className="text-muted-foreground">No credit available</p>
                        )}
                      </div>
                    );
                  })}
                </div>
                <p className="text-sm">{analysis.order_guidance}</p>
                <CandidatesTable rows={analysis.candidates} events={analysis.events} onRecord={record} />
              </>
            )}
            {analysis.rejections.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Filtered out: {analysis.rejections.map((r) => `${r.label} (${r.count})`).join(" · ")}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {analysis && (
        <div className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/5 p-4 text-sm">
          <ul className="list-disc space-y-1 pl-5">
            {analysis.warnings.map((w) => <li key={w}>{w}</li>)}
            {analysis.candidates.some((c) => c.in_the_money) && (
              <li>Candidates marked &quot;Still ITM&quot; leave you in the money after the roll.</li>
            )}
          </ul>
          <p className="text-xs text-muted-foreground">{analysis.disclaimer}</p>
        </div>
      )}

      <ChainHistory tradeId={tradeId} />

      {editing && (
        <PositionDialog
          target={{ kind: "edit", position }}
          accounts={accountsQ.data?.accounts ?? []}
          onClose={() => setEditing(false)}
          onSaved={(saved) => saved.goal !== position.goal && setApplied(null)}
        />
      )}
      {draft && (
        <RecordRollDialog
          position={position}
          draft={draft}
          onClose={() => setDraft(null)}
          onRecorded={(next) => router.push(`/options/rolls/${next.trade_id}`)}
        />
      )}
    </div>
  );
}
