-- Lot Rewards, unattended: the published rules text per cycle (pushed by the runner from rules_text.py, never
-- hand-edited; the public endpoint serves the live cycle's) and the Back Office's "clear PAUSE" mark, which the
-- runner honours on its next run (it removes its PAUSE file when the mark is newer than the file).
CREATE TABLE lot_reward_rules (
    tenant        TEXT NOT NULL,
    n             INT NOT NULL,
    rules_md      TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    config_hash   TEXT NOT NULL,
    published_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, n)
);

ALTER TABLE lot_rewards
    ADD COLUMN pause_cleared_at TIMESTAMPTZ,
    ADD COLUMN pause_cleared_by TEXT;
