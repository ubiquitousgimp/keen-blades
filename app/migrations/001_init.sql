CREATE TABLE blades (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  brand TEXT NOT NULL,
  name TEXT NOT NULL,
  origin TEXT NOT NULL DEFAULT '',
  wcs_item TEXT NOT NULL DEFAULT '',
  pack_size INTEGER NOT NULL DEFAULT 5,
  packs INTEGER NOT NULL DEFAULT 1,
  blades_owned INTEGER NOT NULL DEFAULT 5,
  image TEXT NOT NULL DEFAULT '',
  cost_per_blade REAL,
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE shaves (
  id INTEGER PRIMARY KEY,
  blade_id INTEGER NOT NULL REFERENCES blades(id) ON DELETE CASCADE,
  shaved_at TEXT NOT NULL,
  sharpness INTEGER CHECK (sharpness BETWEEN 1 AND 5),
  smoothness INTEGER CHECK (smoothness BETWEEN 1 AND 5),
  closeness INTEGER CHECK (closeness BETWEEN 1 AND 5),
  passes INTEGER CHECK (passes BETWEEN 1 AND 3),
  nicks INTEGER NOT NULL DEFAULT 0 CHECK (nicks >= 0),
  irritation INTEGER CHECK (irritation BETWEEN 0 AND 4),
  irritation_at TEXT,
  irritation_dismissed_at TEXT,
  note TEXT NOT NULL DEFAULT '',
  phase TEXT NOT NULL DEFAULT 'free',          -- sampler | bracket | free
  matchup_id INTEGER REFERENCES matchups(id) ON DELETE SET NULL,
  side TEXT CHECK (side IN ('a','b')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX shaves_blade ON shaves(blade_id);
CREATE INDEX shaves_at ON shaves(shaved_at);
CREATE TABLE seeding (                            -- the user's running order of tried blades (1 = best)
  blade_id INTEGER PRIMARY KEY REFERENCES blades(id) ON DELETE CASCADE,
  position INTEGER NOT NULL
);
CREATE TABLE tournaments (
  id INTEGER PRIMARY KEY,
  size INTEGER NOT NULL,                          -- 16 or 32 slots
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  champion_blade_id INTEGER REFERENCES blades(id),
  completed_at TEXT
);
CREATE TABLE entrants (
  tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
  blade_id INTEGER NOT NULL REFERENCES blades(id),
  seed INTEGER NOT NULL,
  PRIMARY KEY (tournament_id, blade_id)
);
CREATE TABLE regions (
  tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  name TEXT NOT NULL,
  PRIMARY KEY (tournament_id, idx)
);
CREATE TABLE matchups (
  id INTEGER PRIMARY KEY,
  tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
  round INTEGER NOT NULL,                         -- 1 = first round
  slot INTEGER NOT NULL,                          -- 0-based within the round, bracket order
  a_blade_id INTEGER REFERENCES blades(id),
  b_blade_id INTEGER REFERENCES blades(id),
  a_shave_id INTEGER REFERENCES shaves(id) ON DELETE SET NULL,
  b_shave_id INTEGER REFERENCES shaves(id) ON DELETE SET NULL,
  winner_blade_id INTEGER REFERENCES blades(id),
  decided_at TEXT,
  dismissed_at TEXT,
  note TEXT NOT NULL DEFAULT '',
  UNIQUE (tournament_id, round, slot)
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
