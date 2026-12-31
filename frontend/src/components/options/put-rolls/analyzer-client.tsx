"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { rollApi, type AnalyzeRequest, type RollCandidate, type RollProfile } from "@/lib/csp-roll-api";
import { SELECT_CLASS } from "@/components/options/rolls/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Alternatives, ChainHistory, PositionSummary } from "./analysis-summary";
import { CandidatesTable } from "./candidates-table";
import { PositionDialog } from "./position-dialog";
import { RecordRollDialog, type RecordDraft } from "./record-roll-dialog";
import { defaultScannerId, RollFiltersCard } from "./roll-filters";
import { errorText, formatDay, HIGHLIGHT_LABELS, KIND_LABELS, Money, putLabel, todayIso } from "./shared";

const REFRESH_KEY = "csp-roll-refresh-minutes";
const REFRESH_CHOICES = ["0", "5", "10", "15", "30", "60"];

/** Regular US session on weekdays, matching the backend. Checked here so a page left open notices the bell. */
function marketIsOpen(now: number) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "numeric", hourCycle: "h23" })
      .formatToParts(now)
      .map((p) => [p.type, p.value]),
  );
  const minutes = Number(parts.hour) * 60 + Number(parts.minute);
  return parts.weekday !== "Sat" && parts.weekday !== "Sun" && minutes >= 570 && minutes < 960;
}

function useNow() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

function savedRefresh() {
  if (typeof window === "undefined") return "15";
  const value = window.localStorage.getItem(REFRESH_KEY);
  return value && REFRESH_CHOICES.includes(value) ? value : "15";
}

export function AnalyzerClient({ tradeId }: { tradeId: number }) {
  const router = useRouter();
  const [applied, setApplied] = useState<AnalyzeRequest | null>(null);
  const [dismissed, setDismissed] = useState<number[]>([]);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<RecordDraft | null>(null);
  const [refreshMinutes, setRefreshMinutes] = useState(savedRefresh);
  const now = useNow();
  const open = marketIsOpen(now);

  const positionQ = useQuery({
    queryKey: ["csp-roll", "position", tradeId],
    queryFn: () => rollApi.position(tradeId),
    retry: false,
    staleTime: 0,
  });
  const profilesQ = useQuery({ queryKey: ["csp-roll-profiles"], queryFn: rollApi.profiles, staleTime: Infinity });
  const scannersQ = useQuery({ queryKey: ["csp-profiles"], queryFn: () => api.cspProfiles() });
  const accountsQ = useQuery({ queryKey: ["csp-roll", "positions"], queryFn: rollApi.positions, enabled: editing });

  const position = positionQ.data;
  const profiles = profilesQ.data?.profiles ?? [];
  const scanners = scannersQ.data?.profiles ?? [];
  // Pin the starting profile so later profile edits don't silently change the analysis.
  const [pinned, setPinned] = useState<{ profile: RollProfile; request: AnalyzeRequest } | null>(null);
  const initialProfile = profiles.find((p) => p.name === "Balanced") ?? profiles[0];
  if (!pinned && initialProfile && position && !scannersQ.isPending) {
    setPinned({
      profile: initialProfile,
      request: {
        filters: initialProfile.filters,
        scanner_profile_id: defaultScannerId(scanners, initialProfile.name),
        contracts: position.contracts,
      },
    });
  }
  const request = applied ?? pinned?.request ?? null;
  const analyzable = position?.status === "open" && position.expiration >= todayIso();

  const analysisQ = useQuery({
    queryKey: ["csp-roll", "analysis", tradeId, request],
    queryFn: () => rollApi.analyze(tradeId, request!),
    enabled: analyzable && request != null,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    refetchInterval: open && refreshMinutes !== "0" ? Number(refreshMinutes) * 60_000 : false,
    retry: false,
  });

  const back = (
    <Button variant="ghost" size="sm" asChild>
      <Link href="/options/put-rolls"><ArrowLeft className="mr-1 size-4" />All positions</Link>
    </Button>
  );

  if (positionQ.isPending) return <Skeleton className="h-96 w-full" />;
  if (!position) {
    const missing = positionQ.error instanceof ApiError && positionQ.error.status === 404;
    return (
      <div className="space-y-3">
        {back}
        <p className="text-sm text-destructive">
          {missing ? "This put is not set up for roll analysis." : errorText(positionQ.error, "Could not load this position.")}
        </p>
        {missing ? (
          <Button variant="outline" size="sm" asChild><Link href={`/options/put-rolls?setup=${tradeId}`}>Set up position</Link></Button>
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
  const stale = analysis && now - Date.parse(analysis.scanned_at) > analysis.stale_after_minutes * 60_000;
  const record = (candidate?: RollCandidate) =>
    setDraft({
      candidate,
      buyback: analysis?.current.mid,
      fee: analysis?.filters.fee_per_contract,
      kind: analysis?.roll_kind ?? undefined,
      contracts: analysis?.contracts,
    });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-2">
          {back}
          <h1 className="text-2xl font-semibold tracking-tight">{putLabel(position)}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" asChild><Link href={`/options/${tradeId}`}>Journal entry</Link></Button>
          <Button variant="outline" size="sm" onClick={() => setEditing(true)}>Edit position</Button>
          {position.status === "open" && <Button variant="outline" size="sm" onClick={() => record()}>Record roll</Button>}
        </div>
      </div>

      {analysis && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
          <div className="flex flex-wrap items-center gap-2">
            <span>Quotes from {new Date(analysis.scanned_at).toLocaleTimeString()}</span>
            {!open && <Badge variant="outline">Market closed</Badge>}
            {stale && (
              <>
                <Badge variant="destructive">Stale: over {analysis.stale_after_minutes} minutes old</Badge>
                <Button variant="outline" size="sm" disabled={analysisQ.isFetching} onClick={() => analysisQ.refetch()}>Refresh</Button>
              </>
            )}
          </div>
          <label className="flex items-center gap-2">
            <span className="whitespace-nowrap">Auto-refresh</span>
            <select className={SELECT_CLASS} value={refreshMinutes}
              onChange={(e) => {
                setRefreshMinutes(e.target.value);
                window.localStorage.setItem(REFRESH_KEY, e.target.value);
              }}>
              {REFRESH_CHOICES.map((m) => <option key={m} value={m}>{m === "0" ? "Off" : `Every ${m} min`}</option>)}
            </select>
          </label>
        </div>
      )}

      <PositionSummary position={position} analysis={analysis} onDismissed={(id) => setDismissed((d) => [...d, id])} />

      {!analyzable && (
        <p className="text-sm text-muted-foreground">
          {position.status === "open" ? "This put has expired. Close it in the journal." : "This put is no longer open."}
        </p>
      )}
      {analyzable && (profilesQ.isPending || scannersQ.isPending || analysisQ.isLoading) && (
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

      {analyzable && pinned && (
        <RollFiltersCard
          profiles={profiles}
          scanners={scanners}
          initialProfile={pinned.profile}
          initialRequest={pinned.request}
          kind={analysis?.roll_kind}
          maxContracts={position.contracts}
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
            {analysis.roll_kind && (
              <p className="text-sm text-muted-foreground">
                {KIND_LABELS[analysis.roll_kind]} rolls into {analysis.contracts} {analysis.contracts === 1 ? "contract" : "contracts"}
                {analysis.roll_kind === "income" && ` · CSP scanner profile: ${analysis.scanner_profile.name}`}
                {analysis.total_matches > analysis.candidates.length && ` · showing the top ${analysis.candidates.length}`}
              </p>
            )}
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
                <CandidatesTable rows={analysis.candidates} earnings={analysis.earnings} onRecord={record} />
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
        />
      )}
      {draft && (
        <RecordRollDialog
          position={position}
          draft={draft}
          onClose={() => setDraft(null)}
          onRecorded={(next) => router.push(`/options/put-rolls/${next.trade_id}`)}
        />
      )}
    </div>
  );
}
