-- Lot Rewards: the published *text* of a cycle has its own label (terms-v1 = cycle 1's exact wording, terms-v2 =
-- with the early-termination clause), separate from the frozen rules version + config hash, which do not change
-- between cycles. Written by the runner with the text; shown on the public page's version line.
ALTER TABLE lot_reward_rules ADD COLUMN terms_version TEXT NOT NULL DEFAULT '';
