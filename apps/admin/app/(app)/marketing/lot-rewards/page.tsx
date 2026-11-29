"use client";

import { Card, EmptyState, PageHeader } from "@ezymex/ui";
import { IS_DEMO } from "@ezymex/mock/mode";
import { LiveLotRewards } from "@/components/marketing/live/lot-rewards";

/** The owner's switch for Lot Rewards (growth service); the demo showcase has no mock for this page. */
export default function LotRewardsPage() {
  if (!IS_DEMO) return <LiveLotRewards />;
  return (
    <div className="pb-16">
      <PageHeader title="Lot Rewards" subtitle="A fixed wallet credit for qualifying lots closed in a 21-day cycle; cycles roll over while the switch is on." />
      <Card>
        <EmptyState illustration="coin" title="Available in live workspaces" text="This page reads the growth service." />
      </Card>
    </div>
  );
}
