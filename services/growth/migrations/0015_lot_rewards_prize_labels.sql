-- Trade to Win: an owner-editable product label per Lot Rewards tier (cycle 2 on). Stored on the switch row as
-- the owner's setting and copied into each cycle's published rules text by the runner (a new terms version when
-- any label is set); cycle 1's text is never regenerated with labels.
ALTER TABLE lot_rewards ADD COLUMN prize_labels JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE lot_reward_rules ADD COLUMN prize_labels JSONB NOT NULL DEFAULT '{}'::jsonb;
