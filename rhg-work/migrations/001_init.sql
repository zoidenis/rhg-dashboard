-- RHG Work v1. Times are UTC (2026-12-23T13:00:00Z); local days are computed in the time zone of the place.

-- RHG Group → department → team, and RHG Group → brand → location → team, in one tree
CREATE TABLE units (
  id          INTEGER PRIMARY KEY,
  parent_id   INTEGER REFERENCES units(id),
  kind        TEXT NOT NULL CHECK (kind IN ('group','department','brand','location','team')),
  code        TEXT NOT NULL UNIQUE,
  name        TEXT NOT NULL,
  company     TEXT,                 -- Business Central company and location: only once verified
  bc_code     TEXT,
  timezone    TEXT NOT NULL DEFAULT 'Europe/Tirane',
  seasonal    INTEGER NOT NULL DEFAULT 0,
  active_from TEXT, active_to TEXT, -- the season, or the life of the place (YYYY-MM-DD, inclusive)
  verified    INTEGER NOT NULL DEFAULT 0,
  demo        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX ix_units_parent ON units(parent_id);

-- people come from Pulse (rhg-identity): username is the key there and here
CREATE TABLE people (
  username  TEXT PRIMARY KEY,
  name      TEXT NOT NULL,
  email     TEXT,
  active    INTEGER NOT NULL DEFAULT 1,
  lang      TEXT NOT NULL DEFAULT 'sq',
  demo      INTEGER NOT NULL DEFAULT 0,
  seen_at   TEXT
);

-- one person, several roles, several places, each with its dates
CREATE TABLE memberships (
  id        INTEGER PRIMARY KEY,
  username  TEXT NOT NULL REFERENCES people(username),
  unit_id   INTEGER NOT NULL REFERENCES units(id),
  role      TEXT NOT NULL CHECK (role IN ('staff','lead','manager','executive')),
  starts_on TEXT, ends_on TEXT,     -- YYYY-MM-DD, inclusive; NULL = open
  created_at TEXT NOT NULL, created_by TEXT NOT NULL
);
CREATE INDEX ix_memberships_user ON memberships(username);

CREATE TABLE projects (
  id          INTEGER PRIMARY KEY,
  code        TEXT UNIQUE,
  name        TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  owner       TEXT NOT NULL REFERENCES people(username),
  unit_id     INTEGER NOT NULL REFERENCES units(id),
  restricted  INTEGER NOT NULL DEFAULT 0,
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','done','cancelled')),
  due_on      TEXT,
  version     INTEGER NOT NULL DEFAULT 1,
  demo        INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL, created_by TEXT NOT NULL
);
CREATE TABLE project_units (project_id INTEGER NOT NULL REFERENCES projects(id), unit_id INTEGER NOT NULL REFERENCES units(id),
  PRIMARY KEY (project_id, unit_id));
CREATE TABLE project_people (project_id INTEGER NOT NULL REFERENCES projects(id), username TEXT NOT NULL REFERENCES people(username),
  role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('member','manager')), PRIMARY KEY (project_id, username));
CREATE TABLE phases (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), pos INTEGER NOT NULL,
  name TEXT NOT NULL, due_on TEXT);

CREATE TABLE request_types (
  key TEXT PRIMARY KEY, label_sq TEXT NOT NULL, label_en TEXT NOT NULL,
  fields TEXT NOT NULL              -- JSON: [{key, sq, en, type, options, required}]
);
-- where a request goes: by type, and by location when a line for the location (or its brand) exists
CREATE TABLE request_routes (
  id INTEGER PRIMARY KEY, type_key TEXT NOT NULL REFERENCES request_types(key), unit_id INTEGER REFERENCES units(id),
  team_id INTEGER NOT NULL REFERENCES units(id), respond_hours INTEGER NOT NULL DEFAULT 24,
  UNIQUE (type_key, unit_id)
);

CREATE TABLE routines (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('opening','closing','followup')),
  unit_id INTEGER NOT NULL REFERENCES units(id), team_id INTEGER NOT NULL REFERENCES units(id), shift TEXT NOT NULL,
  weekdays TEXT NOT NULL DEFAULT '1234567',       -- ISO weekdays it runs on
  closed_days TEXT NOT NULL DEFAULT '[]',         -- JSON dates the place does not work
  start_time TEXT NOT NULL, due_time TEXT NOT NULL,  -- local; a due time before the start is the next day
  timezone TEXT NOT NULL, items TEXT NOT NULL,    -- JSON: [{text, proof}]
  proof_required INTEGER NOT NULL DEFAULT 0,
  external_system TEXT, external_url TEXT,        -- the Zenput / CrunchTime record it follows
  starts_on TEXT, ends_on TEXT, active INTEGER NOT NULL DEFAULT 1, demo INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE tasks (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('task','request','routine','corrective','incident')),
  title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  owner TEXT REFERENCES people(username),         -- NULL only for a request not yet accepted, or a routine's open shift
  team_id INTEGER NOT NULL REFERENCES units(id),  -- who does it
  context_id INTEGER NOT NULL REFERENCES units(id),  -- the location or department it is about
  requester TEXT NOT NULL REFERENCES people(username),
  project_id INTEGER REFERENCES projects(id), phase_id INTEGER REFERENCES phases(id),
  priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high','urgent')),
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','doing','waiting','review','done','cancelled')),
  due_at TEXT,
  waiting_reason TEXT, waiting_user TEXT, waiting_unit INTEGER, waiting_text TEXT, waiting_since TEXT,
  needs_approval INTEGER NOT NULL DEFAULT 0, approver TEXT, approved_by TEXT, approved_at TEXT,
  proof_required INTEGER NOT NULL DEFAULT 0,
  restricted INTEGER NOT NULL DEFAULT 0,
  -- requests
  request_type TEXT, form TEXT NOT NULL DEFAULT '{}', respond_by TEXT, accepted_at TEXT, accepted_by TEXT,
  resolution TEXT, resolved_at TEXT, confirmed_at TEXT, confirmed_by TEXT, reopened INTEGER NOT NULL DEFAULT 0,
  -- routines: one run per routine, location, day and shift; corrective: one per checklist item
  routine_id INTEGER REFERENCES routines(id), run_day TEXT, shift TEXT, starts_at TEXT, run_key TEXT UNIQUE,
  parent_id INTEGER REFERENCES tasks(id), parent_item INTEGER UNIQUE,
  source TEXT, source_ref TEXT, source_url TEXT,
  search TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1, demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT
);
CREATE INDEX ix_tasks_team ON tasks(team_id, status);
CREATE INDEX ix_tasks_context ON tasks(context_id, status);
CREATE INDEX ix_tasks_owner ON tasks(owner, status);
CREATE INDEX ix_tasks_project ON tasks(project_id);

-- followers, and the people expressly allowed on a restricted task
CREATE TABLE task_people (task_id INTEGER NOT NULL REFERENCES tasks(id), username TEXT NOT NULL REFERENCES people(username),
  role TEXT NOT NULL CHECK (role IN ('follower','participant')), PRIMARY KEY (task_id, username, role));
CREATE TABLE checklist (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), pos INTEGER NOT NULL,
  text TEXT NOT NULL, proof INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','done','problem')),
  note TEXT, by_user TEXT, at TEXT);
CREATE INDEX ix_checklist_task ON checklist(task_id);
CREATE TABLE comments (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), author TEXT NOT NULL, at TEXT NOT NULL,
  text TEXT NOT NULL, via TEXT NOT NULL DEFAULT 'web');
CREATE INDEX ix_comments_task ON comments(task_id);
-- documents stay in SharePoint: only the address, the identifier and the least metadata are kept
CREATE TABLE links (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), kind TEXT NOT NULL CHECK (kind IN ('document','source')),
  title TEXT NOT NULL, url TEXT NOT NULL, site TEXT, external_id TEXT, added_by TEXT NOT NULL, at TEXT NOT NULL, UNIQUE (task_id, url));
CREATE TABLE proofs (id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id), item_id INTEGER REFERENCES checklist(id),
  kind TEXT NOT NULL CHECK (kind IN ('photo','note')), file TEXT, mime TEXT, note TEXT, by_user TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX ix_proofs_task ON proofs(task_id);

CREATE TABLE handovers (id INTEGER PRIMARY KEY, unit_id INTEGER NOT NULL REFERENCES units(id), day TEXT NOT NULL, shift TEXT NOT NULL,
  note TEXT NOT NULL, open_tasks TEXT NOT NULL DEFAULT '[]', author TEXT NOT NULL, at TEXT NOT NULL,
  received_by TEXT, received_at TEXT, UNIQUE (unit_id, day, shift));

-- append-only (triggers below)
CREATE TABLE audit (id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, via TEXT NOT NULL, action TEXT NOT NULL,
  object TEXT NOT NULL, object_id INTEGER, task_id INTEGER, before TEXT, after TEXT, note TEXT);
CREATE INDEX ix_audit_task ON audit(task_id);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;

-- a repeated request answers with what the first one did
CREATE TABLE idempotency (username TEXT NOT NULL, key TEXT NOT NULL, fingerprint TEXT NOT NULL, answer TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (username, key));

CREATE TABLE notifications (id INTEGER PRIMARY KEY, username TEXT NOT NULL, task_id INTEGER REFERENCES tasks(id), kind TEXT NOT NULL,
  actor TEXT, dedupe TEXT NOT NULL, at TEXT NOT NULL, read_at TEXT, UNIQUE (username, dedupe));

-- what waits to leave for another system. uncertain = it may have arrived: a person decides, it is never sent again alone
CREATE TABLE outbox (id INTEGER PRIMARY KEY, channel TEXT NOT NULL, destination TEXT NOT NULL, dedupe TEXT NOT NULL UNIQUE,
  task_id INTEGER REFERENCES tasks(id), payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sending','sent','failed','uncertain')),
  attempts INTEGER NOT NULL DEFAULT 0, next_at TEXT NOT NULL, sent_at TEXT, error TEXT, simulated INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE TABLE integrations (name TEXT PRIMARY KEY, last_ok TEXT, last_error TEXT, last_error_at TEXT);

-- drafts and changes proposed by Unicorn: carried out only when the person confirms them in RHG Work
CREATE TABLE proposals (id INTEGER PRIMARY KEY, username TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('create_task','comment','status')),
  task_id INTEGER REFERENCES tasks(id), payload TEXT NOT NULL, verify TEXT NOT NULL DEFAULT '[]', source TEXT, source_ref TEXT, source_url TEXT,
  source_note TEXT, via TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','rejected','expired')),
  dedupe TEXT NOT NULL, result_task INTEGER, created_at TEXT NOT NULL, decided_at TEXT, UNIQUE (username, dedupe));

-- personal keys for MCP: only the hash is kept
CREATE TABLE mcp_keys (id INTEGER PRIMARY KEY, username TEXT NOT NULL, label TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT, last_used TEXT);
