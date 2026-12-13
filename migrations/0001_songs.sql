CREATE TABLE songs (
  id TEXT PRIMARY KEY,          -- the banana's id
  title TEXT NOT NULL,
  artist TEXT NOT NULL,
  duration REAL NOT NULL,
  lyrics TEXT NOT NULL,         -- how the lyrics were timed: aligned, lines or none
  stats TEXT NOT NULL,          -- JSON: seconds per step, model, timing checks
  made_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
