"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import type { CspRiskProfile } from "@/lib/api";
import { rollApi, type AnalyzeRequest, type RollFilters, type RollKind, type RollProfile } from "@/lib/csp-roll-api";
import { ExplainTitle } from "@/components/options/explain-title";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { errorText, Field, SelectField } from "./shared";

type NumberKey = Exclude<keyof RollFilters, "earnings_mode" | "allow_roll_up" | "allow_debit">;
type Inputs = Record<NumberKey, string>;

interface FieldSpec {
  key: NumberKey;
  label: string;
  unit: string;
  max: number;
  limit: number;
  step: number;
  explanation: string;
}

const FIELDS: FieldSpec[] = [
  { key: "min_net_credit", label: "Min net credit", unit: "$ per share", max: 2, limit: 1000, step: 0.01,
    explanation: "The least credit per share a roll must pay at the midpoint after fees." },
  { key: "max_days_added", label: "Max days added", unit: "days", max: 180, limit: 730, step: 1,
    explanation: "The most calendar days a roll can add beyond the current expiration." },
  { key: "max_dte", label: "Max days to new expiration", unit: "days", max: 240, limit: 730, step: 1,
    explanation: "The latest new expiration, in calendar days from today." },
  { key: "min_annualized_pct", label: "Min annualized extrinsic gain", unit: "%", max: 50, limit: 1000, step: 0.5,
    explanation: "Extrinsic gain as a share of the new strike, scaled to a year. Skipped for rolls on the same expiration." },
  { key: "min_open_interest", label: "Min open interest", unit: "contracts", max: 5000, limit: 1_000_000, step: 50,
    explanation: "New puts with fewer open contracts than this are dropped." },
  { key: "max_spread_pct", label: "Max bid-ask spread", unit: "% of mid", max: 50, limit: 200, step: 0.5,
    explanation: "New puts whose gap between bid and ask is wider than this share of the mid are dropped." },
  { key: "max_defensive_rolls", label: "Max defensive rolls per chain", unit: "rolls", max: 10, limit: 100, step: 1,
    explanation: "Once this many defensive rolls are recorded in a chain, no more are offered. Income rolls are not limited." },
  { key: "max_concentration_pct", label: "Max share of account in one symbol", unit: "%", max: 100, limit: 100, step: 1,
    explanation: "Warns when puts on this stock secure more than this share of the account." },
  { key: "min_score", label: "Min roll score", unit: "points", max: 100, limit: 100, step: 1,
    explanation: "Rolls scoring below this are hidden." },
  { key: "fee_per_contract", label: "Fee per contract", unit: "$ per leg", max: 5, limit: 100, step: 0.01,
    explanation: "Charged once for each contract bought back and once for each contract sold." },
  { key: "risk_free_rate_pct", label: "Risk-free rate", unit: "%", max: 10, limit: 25, step: 0.05,
    explanation: "Used to estimate interest on the strike for the early assignment alert, and to estimate delta." },
];
const WHOLE = new Set<NumberKey>(["max_days_added", "max_dte", "min_open_interest", "max_defensive_rolls"]);

function toInputs(filters: RollFilters): Inputs {
  return Object.fromEntries(FIELDS.map((f) => [f.key, String(filters[f.key])])) as Inputs;
}

function fieldError(f: FieldSpec, raw: string) {
  const value = Number(raw);
  if (raw.trim() === "" || !Number.isFinite(value) || value < 0 || value > f.limit) return `Enter a number from 0 to ${f.limit}.`;
  if (WHOLE.has(f.key) && !Number.isInteger(value)) return "Enter a whole number.";
  return null;
}

/** The scanner profile named like the roll profile, else Balanced. */
export function defaultScannerId(scanners: CspRiskProfile[], rollName: string) {
  return (scanners.find((s) => s.name === rollName) ?? scanners.find((s) => s.name === "Balanced"))?.id ?? null;
}

export function RollFiltersCard({
  profiles,
  scanners,
  initialProfile,
  initialRequest,
  kind,
  maxContracts,
  busy,
  onApply,
}: {
  profiles: RollProfile[];
  scanners: CspRiskProfile[];
  initialProfile: RollProfile;
  initialRequest: AnalyzeRequest;
  kind: RollKind | null | undefined;
  maxContracts: number;
  busy: boolean;
  onApply: (request: AnalyzeRequest) => void;
}) {
  const qc = useQueryClient();
  const [profileId, setProfileId] = useState(initialProfile.id);
  const [filters, setFilters] = useState(initialRequest.filters);
  const [inputs, setInputs] = useState(() => toInputs(initialRequest.filters));
  const [scannerId, setScannerId] = useState(initialRequest.scanner_profile_id);
  const [contracts, setContracts] = useState(String(initialRequest.contracts ?? maxContracts));
  const [name, setName] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const selected = profiles.find((p) => p.id === profileId);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const count = Number(contracts);
  const contractsError = Number.isInteger(count) && count >= 1 && count <= maxContracts ? null : `Enter 1 to ${maxContracts}.`;

  function read(nextFilters = filters, nextInputs = inputs): RollFilters | null {
    const next = { ...nextFilters };
    for (const f of FIELDS) {
      if (fieldError(f, nextInputs[f.key])) return null;
      next[f.key] = Number(nextInputs[f.key]);
    }
    return next;
  }

  function apply(next = read(), scanner = scannerId, n = contracts) {
    if (timer.current) clearTimeout(timer.current);
    const c = Number(n);
    if (!next || !Number.isInteger(c) || c < 1 || c > maxContracts) return;
    onApply({ filters: next, scanner_profile_id: scanner, contracts: c });
  }

  /** One drag fires many events. Rescan once the input pauses, as the scanner does. */
  function applySoon(next: RollFilters | null, n = contracts) {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => apply(next, scannerId, n), 400);
  }

  function changeNumber(key: NumberKey, raw: string) {
    const next = { ...inputs, [key]: raw };
    setInputs(next);
    applySoon(read(filters, next));
  }

  function change(patch: Partial<RollFilters>) {
    const next = { ...filters, ...patch };
    setFilters(next);
    apply(read(next));
  }

  function choose(profile: RollProfile) {
    update.reset();
    const scanner = defaultScannerId(scanners, profile.name);
    setProfileId(profile.id);
    setFilters(profile.filters);
    setInputs(toInputs(profile.filters));
    setScannerId(scanner);
    apply(profile.filters, scanner);
  }

  const refresh = () => qc.invalidateQueries({ queryKey: ["csp-roll-profiles"] });
  const saveNew = useMutation({
    mutationFn: (f: RollFilters) => rollApi.createProfile(name.trim(), f),
    onSuccess: (p) => {
      setProfileId(p.id);
      setName("");
      refresh();
    },
  });
  const update = useMutation({
    mutationFn: (body: { name?: string; filters?: RollFilters }) => rollApi.updateProfile(profileId, body),
    onSuccess: (_p, body) => {
      if (body.name) setName("");
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: () => rollApi.deleteProfile(profileId), onSuccess: refresh });
  const profileError = saveNew.error ?? update.error ?? remove.error;
  const withFilters = (fn: (f: RollFilters) => void) => () => {
    const f = read();
    if (f) fn(f);
  };
  const scanner = scanners.find((s) => s.id === scannerId);

  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle className="text-base">Roll rules</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="space-y-4"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            apply();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <SelectField
              label="Risk profile"
              options={Object.fromEntries(profiles.map((p) => [String(p.id), p.name]))}
              value={selected ? String(profileId) : ""}
              onChange={(e) => {
                const p = profiles.find((x) => String(x.id) === e.target.value);
                if (p) choose(p);
              }}
            />
            {kind === "income" && scanners.length > 0 && (
              <div className="space-y-1">
                <SelectField
                  label="CSP scanner profile"
                  options={Object.fromEntries(scanners.map((p) => [String(p.id), p.name]))}
                  value={scannerId == null ? "" : String(scannerId)}
                  onChange={(e) => {
                    setScannerId(Number(e.target.value));
                    apply(read(), Number(e.target.value));
                  }}
                />
                {scanner && (
                  <p className="text-xs text-muted-foreground">
                    Delta {scanner.filters.delta_min}–{scanner.filters.delta_max}, {scanner.filters.min_dte}–{scanner.filters.max_dte} days
                  </p>
                )}
              </div>
            )}
            {maxContracts > 1 && (
              <div className="space-y-1">
                <Field label="Contracts to roll into" type="number" min={1} max={maxContracts} step={1} value={contracts}
                  aria-invalid={Boolean(contractsError)}
                  onChange={(e) => {
                    setContracts(e.target.value);
                    applySoon(read(), e.target.value);
                  }} />
                {contractsError && <p className="text-xs text-destructive">{contractsError}</p>}
              </div>
            )}
          </div>

          <details>
            <summary className="cursor-pointer text-sm text-muted-foreground hover:text-foreground">
              Adjust rules and manage profiles
            </summary>
            <div className="mt-3 space-y-4">
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {FIELDS.map((f) => {
                  const error = fieldError(f, inputs[f.key]);
                  return (
                    <div key={f.key} className="space-y-2 text-sm">
                      <div className="flex items-center justify-between gap-2">
                        <ExplainTitle label={f.label} unit={f.unit} explanation={f.explanation} className="text-muted-foreground" />
                        <Input type="number" min={0} max={f.limit} step={WHOLE.has(f.key) ? 1 : "any"} value={inputs[f.key]}
                          aria-label={f.label} aria-invalid={Boolean(error)} className="h-8 w-24 shrink-0 tabular-nums"
                          onChange={(e) => changeNumber(f.key, e.target.value)} />
                      </div>
                      <input type="range" min={0} max={f.max} step={f.step} value={Number(inputs[f.key]) || 0}
                        aria-label={`${f.label} slider`}
                        className="h-2 w-full cursor-pointer appearance-none rounded-full bg-muted accent-primary"
                        onChange={(e) => changeNumber(f.key, e.target.value)} />
                      {error && <p className="text-xs text-destructive">{error}</p>}
                    </div>
                  );
                })}
                <SelectField label="Earnings before new expiration" options={{ exclude: "Exclude", warn: "Warn only" }}
                  value={filters.earnings_mode}
                  onChange={(e) => change({ earnings_mode: e.target.value as RollFilters["earnings_mode"] })} />
              </div>
              <div className="flex flex-col gap-2 text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={filters.allow_roll_up} onChange={(e) => change({ allow_roll_up: e.target.checked })} />
                  Allow up and out (income rolls only)
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={filters.allow_debit} onChange={(e) => change({ allow_debit: e.target.checked })} />
                  Allow debit rolls up to 25% of the strike drop
                </label>
              </div>
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Profile name" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
                <Button type="button" variant="outline" disabled={!name.trim() || saveNew.isPending} onClick={withFilters(saveNew.mutate)}>
                  Save as new
                </Button>
                <Button type="button" variant="outline" disabled={!selected || update.isPending}
                  onClick={withFilters((f) => update.mutate({ filters: f }))}>
                  {update.isSuccess ? "Updated" : "Update"}
                </Button>
                <Button type="button" variant="outline" disabled={!selected || !name.trim() || update.isPending}
                  onClick={() => update.mutate({ name: name.trim() })}>
                  Rename
                </Button>
                <Button type="button" variant="outline" disabled={!selected || !name.trim() || saveNew.isPending}
                  onClick={() => selected && saveNew.mutate(selected.filters)}>
                  Duplicate
                </Button>
                <Button type="button" variant="ghost" disabled={!selected || remove.isPending} onClick={() => remove.mutate()}>
                  Delete
                </Button>
              </div>
              {profileError && <p className="text-sm text-destructive">{errorText(profileError)}</p>}
            </div>
          </details>

          <Button type="submit" disabled={busy}>{busy ? "Scanning…" : "Rescan"}</Button>
        </form>
      </CardContent>
    </Card>
  );
}
