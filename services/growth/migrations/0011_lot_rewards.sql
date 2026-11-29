-- Lot Rewards: the owner's switch and the runner's live status, one row per tenant; and one row per closed cycle.
-- The qualifying rules themselves live in the runner (services/growth/scripts/lot_rewards, frozen per cycle tag);
-- this is only the state the Back Office controls and the numbers the runner reports.
CREATE TABLE lot_rewards (
    tenant         TEXT PRIMARY KEY,
    state          TEXT NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'closing', 'closed_now', 'closed')),
    changed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by     TEXT NOT NULL DEFAULT 'system',
    closed_now_at  TIMESTAMPTZ,
    cycle          JSONB NOT NULL DEFAULT '{}'::jsonb,   -- {n, start, end, rulesVersion, allowEarlyClose}
    status         JSONB NOT NULL DEFAULT '{}'::jsonb,   -- {day, enrolled, active, completers, poolUsed, poolCap, nextPayout, nextCycleStart, paused, pausedReason, realisedCoverLastCycle, updatedAt}
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE lot_reward_cycles (
    tenant          TEXT NOT NULL,
    n               INT NOT NULL,
    starts_at       TIMESTAMPTZ NOT NULL,
    ends_at         TIMESTAMPTZ NOT NULL,
    rules_version   TEXT NOT NULL,
    enrolled        INT NOT NULL DEFAULT 0,
    completers      INT NOT NULL DEFAULT 0,
    paid_usd        NUMERIC NOT NULL DEFAULT 0,
    revenue_fee_usd NUMERIC,
    realised_cover  NUMERIC,
    closed_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    note            TEXT,
    PRIMARY KEY (tenant, n)
);

-- the default: running, so the live cycle is not disturbed by the migration
INSERT INTO lot_rewards (tenant) VALUES ('ezymex') ON CONFLICT (tenant) DO NOTHING;
