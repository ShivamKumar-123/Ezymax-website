-- Trading Competition, full owner control: prize costs with their source, the prize set per window (the open
-- window's published set never changes), the next window's settings, the entrants of the open window (with the
-- owner's disqualifications) and the fulfilment state of each winner.

-- ── prizes ────────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE competition_prizes
    ADD COLUMN window_from INT NOT NULL DEFAULT 1,                  -- the window this set takes effect from
    ADD COLUMN cost_source TEXT NOT NULL DEFAULT 'estimate' CHECK (cost_source IN ('estimate', 'owner')),
    ADD COLUMN active BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN sort INT NOT NULL DEFAULT 0,
    ADD COLUMN media_id TEXT;                                       -- an uploaded image (growth_media), beside `image`

ALTER TABLE competition_prizes DROP CONSTRAINT IF EXISTS competition_prizes_tenant_deposit_tier_position_from_key;
CREATE UNIQUE INDEX IF NOT EXISTS competition_prizes_set_uq ON competition_prizes (tenant, window_from, deposit_tier, position_from);

-- Conservative (high-side) landed-cost estimates so physical awards can work from today; the owner confirms or
-- changes each one in the Back Office, which sets cost_source = 'owner'. Idempotent: a row the owner has already
-- priced (cost_source = 'owner') or that already carries a cost is never touched.
UPDATE competition_prizes p SET prize_cost_usd = v.cost
FROM (VALUES
    (100,  1, 'Royal Enfield Continental GT 650',       4500::numeric),
    (100,  2, 'Luxury cruise trip',                     1500::numeric),   -- per position (2nd-10th = 9 x 1,500)
    (300,  1, 'Mahindra Thar',                         20000::numeric),
    (300,  2, 'MacBook Air',                            1300::numeric),
    (300,  3, 'PlayStation 5',                           650::numeric),
    (300,  4, 'Couple''s cruise trip',                  3500::numeric),
    (1000, 1, 'Mercedes',                              75000::numeric),
    (1000, 2, 'Thailand trip + private jet experience',  7000::numeric),
    (1000, 3, 'Private jet experience',                 3500::numeric)
) AS v(tier, pos, name, cost)
WHERE p.deposit_tier = v.tier AND p.position_from = v.pos AND p.name = v.name
  AND p.prize_cost_usd IS NULL AND p.cost_source = 'estimate';

-- ── the next window's settings (applied by the runner when it rolls; never to the open window) ────────────────
CREATE TABLE competition_settings (
    tenant      TEXT PRIMARY KEY,
    next        JSONB NOT NULL DEFAULT '{}'::jsonb,   -- {depositTiers, windowDays, minQualifiedEntrants, coverMultiple, cashShare, positionShares}
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  TEXT NOT NULL DEFAULT 'system'
);
INSERT INTO competition_settings (tenant) VALUES ('ezymex') ON CONFLICT (tenant) DO NOTHING;

-- ── the entrants of a window (the runner reports them every run; the owner may disqualify) ────────────────────
CREATE TABLE competition_entrants (
    tenant            TEXT NOT NULL,
    n                 INT NOT NULL,
    user_id           BIGINT NOT NULL,
    pseudonym         TEXT NOT NULL,
    deposit_tier      INT NOT NULL,
    entered_at        TIMESTAMPTZ,
    first_deposit_usd NUMERIC NOT NULL DEFAULT 0,
    qualifying_lots   NUMERIC NOT NULL DEFAULT 0,
    raw_lots          NUMERIC NOT NULL DEFAULT 0,
    qualifying_trades INT NOT NULL DEFAULT 0,
    rank              INT,
    state             TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'equity_paused', 'disqualified')),
    fee_revenue_usd   NUMERIC NOT NULL DEFAULT 0,
    disqualified      BOOLEAN NOT NULL DEFAULT false,
    dq_reason         TEXT,
    dq_by             TEXT,
    dq_at             TIMESTAMPTZ,
    note              TEXT,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, n, user_id)
);
CREATE INDEX competition_entrants_window_idx ON competition_entrants (tenant, n, deposit_tier, rank);

-- ── fulfilment of a winner (physical prizes are never fulfilled by software) ──────────────────────────────────
ALTER TABLE competition_entries DROP CONSTRAINT IF EXISTS competition_entries_dispatch_status_check;
ALTER TABLE competition_entries
    ADD CONSTRAINT competition_entries_dispatch_status_check CHECK (dispatch_status IN ('pending', 'contacted', 'dispatched', 'delivered', 'n/a'));
ALTER TABLE competition_entries
    ADD COLUMN tracking   TEXT,
    ADD COLUMN wallet_txn TEXT,
    ADD COLUMN replayed   BOOLEAN NOT NULL DEFAULT false;
