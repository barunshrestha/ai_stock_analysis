"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { rollApi, type AnalyzeRequest, type RollFilters, type RollProfile, type ScoringMode } from "@/lib/cc-roll-api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { errorText, Field, SelectField } from "./shared";

type NumberKey = Exclude<keyof RollFilters, "earnings_mode" | "allow_roll_down">;

const FIELDS: { key: NumberKey; label: string; min: number; max: number; step: number; incomeOnly?: boolean }[] = [
  { key: "max_days_added", label: "Max days added", min: 0, max: 730, step: 1 },
  { key: "max_dte", label: "Max days to new expiration", min: 0, max: 730, step: 1 },
  { key: "min_net_credit", label: "Min net credit per share ($)", min: -1000, max: 1000, step: 0.01 },
  { key: "max_debit_ratio_pct", label: "Max debit (% of strike increase)", min: 0, max: 1000, step: 1 },
  { key: "delta_min", label: "Target delta min", min: 0, max: 1, step: 0.01, incomeOnly: true },
  { key: "delta_max", label: "Target delta max", min: 0, max: 1, step: 0.01, incomeOnly: true },
  { key: "min_open_interest", label: "Min open interest", min: 0, max: 1_000_000, step: 1 },
  { key: "max_spread_pct", label: "Max spread (% of mid)", min: 0, max: 200, step: 0.5 },
  { key: "min_score", label: "Min roll score", min: 0, max: 100, step: 1 },
  { key: "fee_per_contract", label: "Fee per contract per leg ($)", min: 0, max: 100, step: 0.01 },
];

type Inputs = Record<NumberKey, string>;

function toInputs(filters: RollFilters): Inputs {
  return Object.fromEntries(FIELDS.map((f) => [f.key, String(filters[f.key])])) as Inputs;
}

export function RollFiltersCard({
  profiles,
  initialProfile,
  defaultMode,
  busy,
  onApply,
}: {
  profiles: RollProfile[];
  initialProfile: RollProfile;
  defaultMode: ScoringMode;
  busy: boolean;
  onApply: (request: AnalyzeRequest) => void;
}) {
  const qc = useQueryClient();
  const [profileId, setProfileId] = useState(initialProfile.id);
  const [filters, setFilters] = useState(initialProfile.filters);
  const [inputs, setInputs] = useState(() => toInputs(initialProfile.filters));
  const [mode, setMode] = useState<ScoringMode>(defaultMode);
  const [belowBasis, setBelowBasis] = useState(false);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const selected = profiles.find((p) => p.id === profileId);

  function read(): RollFilters | null {
    const next = { ...filters };
    for (const f of FIELDS) {
      const value = Number(inputs[f.key]);
      if (inputs[f.key].trim() === "" || !Number.isFinite(value) || value < f.min || value > f.max) {
        setProblem(`${f.label} must be between ${f.min} and ${f.max}.`);
        return null;
      }
      next[f.key] = f.step === 1 && f.key !== "max_debit_ratio_pct" && f.key !== "min_score" ? Math.round(value) : value;
    }
    if (next.delta_min > next.delta_max) {
      setProblem("Target delta min cannot be above the max.");
      return null;
    }
    setProblem(null);
    return next;
  }

  function apply(next = read(), nextMode = mode, nextBelow = belowBasis) {
    if (next) onApply({ filters: next, scoring_mode: nextMode, allow_below_cost_basis: nextBelow });
  }

  function choose(profile: RollProfile) {
    update.reset();
    setProfileId(profile.id);
    setFilters(profile.filters);
    setInputs(toInputs(profile.filters));
    setProblem(null);
    apply(profile.filters);
  }

  const refresh = () => qc.invalidateQueries({ queryKey: ["cc-roll-profiles"] });
  const saveNew = useMutation({
    mutationFn: (f: RollFilters) => rollApi.createProfile(name.trim(), f),
    onSuccess: (p) => {
      setProfileId(p.id);
      setName("");
      refresh();
    },
  });
  const update = useMutation({
    mutationFn: (f: RollFilters) => rollApi.updateProfile(profileId, { filters: f }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: () => rollApi.deleteProfile(profileId), onSuccess: refresh });
  const profileError = saveNew.error ?? update.error ?? remove.error;

  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle className="text-base">Roll filters</CardTitle>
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
          <div className="grid gap-3 sm:grid-cols-2">
            <SelectField
              label="Risk profile"
              options={Object.fromEntries(profiles.map((p) => [String(p.id), p.name]))}
              value={selected ? String(profileId) : ""}
              onChange={(e) => {
                const p = profiles.find((x) => String(x.id) === e.target.value);
                if (p) choose(p);
              }}
            />
            <SelectField
              label="Scoring"
              options={{ defensive: "Defensive (keep shares)", income: "Income" }}
              value={mode}
              onChange={(e) => {
                const next = e.target.value as ScoringMode;
                setMode(next);
                apply(read(), next);
              }}
            />
          </div>

          <details className="group">
            <summary className="cursor-pointer text-sm text-muted-foreground hover:text-foreground">
              Adjust filters and manage profiles
            </summary>
            <div className="mt-3 space-y-4">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {FIELDS.map((f) => (
                  <Field
                    key={f.key}
                    label={f.label}
                    type="number"
                    min={f.min}
                    max={f.max}
                    step={f.step}
                    value={inputs[f.key]}
                    disabled={f.incomeOnly && mode !== "income"}
                    hint={f.incomeOnly && mode !== "income" ? "Used for income rolls only" : undefined}
                    onChange={(e) => setInputs((i) => ({ ...i, [f.key]: e.target.value }))}
                  />
                ))}
                <SelectField
                  label="Earnings before new expiration"
                  options={{ exclude: "Exclude", warn: "Warn only" }}
                  value={filters.earnings_mode}
                  onChange={(e) => setFilters((f) => ({ ...f, earnings_mode: e.target.value as RollFilters["earnings_mode"] }))}
                />
              </div>
              <div className="flex flex-col gap-2 text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={filters.allow_roll_down}
                    onChange={(e) => setFilters((f) => ({ ...f, allow_roll_down: e.target.checked }))} />
                  Include rolls down and out
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={belowBasis} onChange={(e) => setBelowBasis(e.target.checked)} />
                  Allow strikes below cost basis (this analysis only)
                </label>
              </div>
              <div className="flex flex-wrap items-end gap-2">
                <Field label="New profile name" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
                <Button type="button" variant="outline" disabled={!name.trim() || saveNew.isPending}
                  onClick={() => { const f = read(); if (f) saveNew.mutate(f); }}>
                  Save as new
                </Button>
                <Button type="button" variant="outline" disabled={!selected || update.isPending}
                  onClick={() => { const f = read(); if (f) update.mutate(f); }}>
                  {update.isSuccess ? "Updated" : "Update profile"}
                </Button>
                <Button type="button" variant="ghost" disabled={!selected || remove.isPending} onClick={() => remove.mutate()}>
                  Delete profile
                </Button>
              </div>
              {profileError && <p className="text-sm text-destructive">{errorText(profileError)}</p>}
            </div>
          </details>

          {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
          <Button type="submit" disabled={busy}>{busy ? "Analyzing…" : "Run analysis"}</Button>
        </form>
      </CardContent>
    </Card>
  );
}
