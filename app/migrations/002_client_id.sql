ALTER TABLE shaves ADD COLUMN client_id TEXT;
CREATE UNIQUE INDEX shaves_client_id ON shaves(client_id) WHERE client_id IS NOT NULL;
CREATE INDEX shaves_matchup ON shaves(matchup_id);
