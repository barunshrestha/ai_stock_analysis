import { AnalyzerClient } from "@/components/options/put-rolls/analyzer-client";

export const metadata = { title: "Put roll analysis" };

export default async function RollAnalysisPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const tradeId = Number(id);
  if (!Number.isInteger(tradeId) || tradeId <= 0) {
    return <p className="text-destructive">Invalid trade id.</p>;
  }
  // Remount per trade so filters and dialogs reset after recording a roll.
  return <AnalyzerClient key={tradeId} tradeId={tradeId} />;
}
