-- Trading Competition (ranked, deposit-tier entry, prizes by position): the owner's switch and the runner's live
-- status (one row per tenant), the owner-editable prize table, the published rules text per window, the closed
-- windows and their winners. The ranking rules live in the runner (services/growth/scripts/competition); this is
-- only the state the Back Office controls and what the runner reports. Mirrors lot_rewards.
CREATE TABLE competitions (
    tenant            TEXT PRIMARY KEY,
    state             TEXT NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'closing', 'closed_now', 'closed')),
    changed_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by        TEXT NOT NULL DEFAULT 'system',
    closed_now_at     TIMESTAMPTZ,
    wnd               JSONB NOT NULL DEFAULT '{}'::jsonb,   -- the live window {n, start, end, rulesVersion, allowEarlyClose} ("window" is a reserved word)
    status            JSONB NOT NULL DEFAULT '{}'::jsonb,   -- the runner's feed (day, tiers[], leaderboard, paused, lastSuccessfulRun, ...)
    pause_cleared_at  TIMESTAMPTZ,
    pause_cleared_by  TEXT,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE competition_windows (
    tenant          TEXT NOT NULL,
    n               INT NOT NULL,
    starts_at       TIMESTAMPTZ NOT NULL,
    ends_at         TIMESTAMPTZ NOT NULL,
    rules_version   TEXT NOT NULL,
    entrants        INT NOT NULL DEFAULT 0,
    qualified       INT NOT NULL DEFAULT 0,
    paid_cash_usd   NUMERIC NOT NULL DEFAULT 0,
    revenue_fee_usd NUMERIC,
    prize_cost_usd  NUMERIC,
    closed_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    note            TEXT,
    PRIMARY KEY (tenant, n)
);

CREATE TABLE competition_rules (
    tenant        TEXT NOT NULL,
    n             INT NOT NULL,
    rules_md      TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    config_hash   TEXT NOT NULL,
    terms_version TEXT NOT NULL DEFAULT '',
    published_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, n)
);

-- the prize table: owner inputs (name, cost, image path, icon); a NULL cost means "cash alternative only" - the
-- runner never awards a physical prize without a cost on file
CREATE TABLE competition_prizes (
    id              BIGSERIAL PRIMARY KEY,
    tenant          TEXT NOT NULL,
    deposit_tier    INT NOT NULL CHECK (deposit_tier IN (100, 300, 1000)),
    position_from   INT NOT NULL CHECK (position_from >= 1),
    position_to     INT NOT NULL CHECK (position_to >= position_from),
    name            TEXT NOT NULL,
    prize_cost_usd  NUMERIC,
    image           TEXT,
    icon            TEXT,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by      TEXT NOT NULL DEFAULT 'system',
    UNIQUE (tenant, deposit_tier, position_from)
);

-- winners of a closed window (the runner reports them; the owner marks physical prizes dispatched)
CREATE TABLE competition_entries (
    tenant          TEXT NOT NULL,
    n               INT NOT NULL,
    deposit_tier    INT NOT NULL,
    position        INT NOT NULL,
    user_id         BIGINT NOT NULL,
    pseudonym       TEXT NOT NULL,
    lots            NUMERIC NOT NULL DEFAULT 0,
    prize_name      TEXT NOT NULL DEFAULT '',
    award_kind      TEXT NOT NULL CHECK (award_kind IN ('prize', 'cash', 'rolled')),
    cash_usd        NUMERIC NOT NULL DEFAULT 0,
    dispatch_status TEXT NOT NULL DEFAULT 'n/a' CHECK (dispatch_status IN ('pending', 'dispatched', 'n/a')),
    dispatched_at   TIMESTAMPTZ,
    dispatched_by   TEXT,
    note            TEXT,
    reported_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, n, deposit_tier, position)
);

INSERT INTO competitions (tenant) VALUES ('ezymex') ON CONFLICT (tenant) DO NOTHING;

-- launch placeholders (names from the brief; costs left for the owner: NULL = cash alternative only)
INSERT INTO competition_prizes (tenant, deposit_tier, position_from, position_to, name, icon) VALUES
    ('ezymex', 100, 1, 1, 'Royal Enfield Continental GT 650', 'bike'),
    ('ezymex', 100, 2, 10, 'Luxury cruise trip', 'ship'),
    ('ezymex', 300, 1, 1, 'Mahindra Thar', 'car'),
    ('ezymex', 300, 2, 2, 'MacBook Air', 'laptop'),
    ('ezymex', 300, 3, 3, 'PlayStation 5', 'gamepad'),
    ('ezymex', 300, 4, 4, 'Couple''s cruise trip', 'ship'),
    ('ezymex', 1000, 1, 1, 'Mercedes', 'car'),
    ('ezymex', 1000, 2, 2, 'Thailand trip + private jet experience', 'plane'),
    ('ezymex', 1000, 3, 3, 'Private jet experience', 'plane')
ON CONFLICT (tenant, deposit_tier, position_from) DO NOTHING;
