import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import { PositionsClient } from "@/components/options/rolls/positions-client";
import { Button } from "@/components/ui/button";

export const metadata = { title: "Covered call roll analyzer" };

export default async function RollsPage({
  searchParams,
}: {
  searchParams: Promise<{ setup?: string }>;
}) {
  const { setup } = await searchParams;
  const setupTradeId = Number(setup);
  return (
    <div className="space-y-6">
      <Button variant="ghost" size="sm" asChild>
        <Link href="/options">
          <ArrowLeft className="mr-1 size-4" />
          Back to journal
        </Link>
      </Button>
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Covered call roll analyzer</h1>
        <p className="text-sm text-muted-foreground">
          Review open covered calls and compare holding, closing, and rolling. This tool never places orders.
        </p>
      </div>
      <PositionsClient setupTradeId={setupTradeId > 0 ? setupTradeId : undefined} />
    </div>
  );
}
