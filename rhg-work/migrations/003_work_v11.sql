-- RHG Work v1.1. The task table is built again (SQLite cannot change a CHECK), every row is kept.
-- db.migrate runs this with foreign keys off and checks them before it commits.
CREATE TABLE tasks_new (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('task','request','routine','corrective','incident')),
  title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  owner TEXT REFERENCES people(username),         -- NULL only for a request not yet accepted, or a routine's open shift
  team_id INTEGER REFERENCES units(id),  -- who does it; NULL only for a private task
  context_id INTEGER REFERENCES units(id),  -- the location or department it is about
  requester TEXT NOT NULL REFERENCES people(username),
  project_id INTEGER REFERENCES projects(id), phase_id INTEGER REFERENCES phases(id),
  priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high','urgent')),
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','doing','waiting','blocked','review','done','cancelled')),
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
  -- v1.1
  private INTEGER NOT NULL DEFAULT 0,              -- seen by its owner and the people named on it
  start_on TEXT,
  original_due TEXT, due_changes INTEGER NOT NULL DEFAULT 0,   -- the first deadline never changes: lateness is measured against it too
  delegated_by TEXT REFERENCES people(username), delegated_at TEXT, owner_accepted_at TEXT, update_asked_at TEXT,
  subtask_of INTEGER REFERENCES tasks(id), free_close INTEGER NOT NULL DEFAULT 0,  -- 1: may close with open subtasks
  repeat TEXT, repeat_of INTEGER UNIQUE REFERENCES tasks(id),                  -- the task this one follows in a series
  activity_at TEXT,
  source TEXT, source_ref TEXT, source_url TEXT,
  search TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1, demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT,
  CHECK (private=1 OR (team_id IS NOT NULL AND context_id IS NOT NULL))
);
INSERT INTO tasks_new (id,code,kind,title,description,owner,team_id,context_id,requester,project_id,phase_id,priority,status,due_at,waiting_reason,waiting_user,waiting_unit,waiting_text,waiting_since,needs_approval,approver,approved_by,approved_at,proof_required,restricted,request_type,form,respond_by,accepted_at,accepted_by,resolution,resolved_at,confirmed_at,confirmed_by,reopened,routine_id,run_day,shift,starts_at,run_key,parent_id,parent_item,source,source_ref,source_url,search,version,demo,created_at,updated_at,completed_at) SELECT id,code,kind,title,description,owner,team_id,context_id,requester,project_id,phase_id,priority,status,due_at,waiting_reason,waiting_user,waiting_unit,waiting_text,waiting_since,needs_approval,approver,approved_by,approved_at,proof_required,restricted,request_type,form,respond_by,accepted_at,accepted_by,resolution,resolved_at,confirmed_at,confirmed_by,reopened,routine_id,run_day,shift,starts_at,run_key,parent_id,parent_item,source,source_ref,source_url,search,version,demo,created_at,updated_at,completed_at FROM tasks;

-- what v1 already knew, from its audit trail: the first deadline, how often it moved, who gave the task to whom
UPDATE tasks_new SET
  original_due = COALESCE((SELECT json_extract(a.before,'$.due_at') FROM audit a WHERE a.task_id=tasks_new.id AND a.object='task' AND a.action='edited'
                           AND json_extract(a.before,'$.due_at') IS NOT NULL ORDER BY a.id LIMIT 1), due_at),
  due_changes = (SELECT COUNT(*) FROM audit a WHERE a.task_id=tasks_new.id AND a.object='task' AND a.action='edited' AND json_extract(a.before,'$.due_at') IS NOT NULL),
  activity_at = COALESCE((SELECT MAX(at) FROM audit a WHERE a.task_id=tasks_new.id), updated_at),
  delegated_by = CASE WHEN owner IS NULL OR kind='routine' THEN NULL ELSE NULLIF(COALESCE((SELECT a.actor FROM audit a WHERE a.task_id=tasks_new.id AND a.object='task'
                           AND a.action IN ('reassigned','accepted') AND a.actor IN (SELECT username FROM people) ORDER BY a.id DESC LIMIT 1), requester), owner) END;
UPDATE tasks_new SET delegated_at = COALESCE((SELECT a.at FROM audit a WHERE a.task_id=tasks_new.id AND a.object='task' AND a.action IN ('reassigned','accepted')
                           ORDER BY a.id DESC LIMIT 1), created_at) WHERE delegated_by IS NOT NULL;
UPDATE tasks_new SET owner_accepted_at = updated_at WHERE owner IS NOT NULL AND status<>'new';
DROP TABLE tasks;
ALTER TABLE tasks_new RENAME TO tasks;
CREATE INDEX ix_tasks_team ON tasks(team_id, status);
CREATE INDEX ix_tasks_context ON tasks(context_id, status);
CREATE INDEX ix_tasks_owner ON tasks(owner, status);
CREATE INDEX ix_tasks_project ON tasks(project_id);
CREATE INDEX ix_tasks_delegated ON tasks(delegated_by, status);
CREATE INDEX ix_tasks_subtask ON tasks(subtask_of);

-- collaborators help with a task (checklist, proof, comments); its owner stays one
CREATE TABLE task_people_new (task_id INTEGER NOT NULL REFERENCES tasks(id), username TEXT NOT NULL REFERENCES people(username),
  role TEXT NOT NULL CHECK (role IN ('follower','participant','collaborator')), PRIMARY KEY (task_id, username, role));
INSERT INTO task_people_new SELECT * FROM task_people;
DROP TABLE task_people;
ALTER TABLE task_people_new RENAME TO task_people;
CREATE INDEX ix_task_people_user ON task_people(username);

CREATE TABLE task_labels (task_id INTEGER NOT NULL REFERENCES tasks(id), label TEXT NOT NULL, PRIMARY KEY (task_id, label));
ALTER TABLE comments ADD COLUMN reply_to INTEGER REFERENCES comments(id);
ALTER TABLE comments ADD COLUMN mentions TEXT NOT NULL DEFAULT '[]';
ALTER TABLE notifications ADD COLUMN archived_at TEXT;
ALTER TABLE notifications ADD COLUMN snoozed_until TEXT;

-- My Day is a layer over the tasks, one person's and one day's: it copies nothing and changes no deadline
CREATE TABLE my_day (username TEXT NOT NULL, day TEXT NOT NULL, task_id INTEGER NOT NULL REFERENCES tasks(id),
  hidden INTEGER NOT NULL DEFAULT 0, pos REAL, PRIMARY KEY (username, day, task_id));
-- a person's own choices: columns, density, saved views, pinned projects, muted notifications
CREATE TABLE prefs (username TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (username, key));
