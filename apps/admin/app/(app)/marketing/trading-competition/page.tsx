"use client";

import { Card, EmptyState, PageHeader } from "@ezymex/ui";
import { IS_DEMO } from "@ezymex/mock/mode";
import { LiveTradingCompetition } from "@/components/marketing/live/trading-competition";

/** The owner's switch, prize table and cover gate for the Trading Competition (growth service); no demo mock. */
export default function TradingCompetitionPage() {
  if (!IS_DEMO) return <LiveTradingCompetition />;
  return (
    <div className="pb-16">
      <PageHeader title="Trading Competition" subtitle="Ranked by qualifying lots in a 30-day window, entry by first-time deposit tier, prizes by position; windows roll over while the switch is on." />
      <Card>
        <EmptyState illustration="coin" title="Available in live workspaces" text="This page reads the growth service." />
      </Card>
    </div>
  );
}
