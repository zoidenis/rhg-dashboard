# RHG Work 1.1: audit, gap analysis and results of Phase 1

23 December 2026. Branch `feature/rhg-work-1.1`, from the live version (`bc1f8d9`). Not merged and not deployed.
The Microsoft Planner screenshots named in the specification did not arrive with it; the work follows the written text.

## 1. Audit of version 1.0

| Area | Found | Done in 1.1 |
|---|---|---|
| Architecture | Python standard library + SQLite, one service, no front-end library. Sound; nothing calls for a rewrite | Kept. Screens split from one file into four |
| Permissions | One SQL rule (`policy.Access.visible`) for screens, search, export, notifications and MCP | Kept, extended to private tasks, delegation and collaborators |
| Task model | No private tasks, start date, labels, subtasks, repeats, "blocked", nor who delegated | Added by migration 003 |
| Deadlines | A new date replaced the old one; the first date was only in the history | First deadline, number of changes and lateness against both dates |
| Lists | Tall lines, no grid, inline edit, sorting, columns or bulk change | One shared list component |
| Task panel | Every edit opened a dialog | Fields edited in place, saved by themselves |
| Inbox | A dialog with the last 50 | Its own screen, with categories, snooze, archive and choices |
| Language | Most errors came in Albanian on the English screens | Translated |
| Administrator without membership | Told to "ask the administrator" | Sent to Configuration |
| Mock data | Only with `WORK_ENV=test`, marked as demo | Unchanged |

## 2. Gap analysis

Classes: **Verified** = built and tested on demo data. **Incomplete** = part of the request is missing. **Missing** = not built. **Blocked** = needs configuration outside the code.

| Module | In 1.0 | Source files | Works now | Missing | Recommended next | Database | Depends on | Priority | Accepted when | Class |
|---|---|---|---|---|---|---|---|---|---|---|
| Navigation | Flat menu | `static/app.js` | Three groups, collapsible, favourite and recent projects, counters, breadcrumb, search | Portfolios and Goals are left out until they exist | Add them with Phase 2 | `prefs` | – | P1 | Every entry opens for every role | Verified |
| Quick create | Dialog, team required | `lists.js`, `service.check_new` | Private task by title; Enter keeps going; failed lines wait with Retry | Adding inside a board column | Small addition | `tasks.private` | – | P1 | Tests 1, 2 | Verified |
| My Day | – | `personal.py` | Today, overdue, suggestions, completed, shift routines; List and Board; own order; day starts 05:00 at restaurants | Calendar meetings | Phase 2 | `my_day` | Outlook calendar | P1 | Test 6 | Verified |
| My Tasks | Grouped list | `lists.js` | Nine filters, List, Board, Calendar, nine groupings, saved views, default view | "From emails" shows only tasks made from an email | Mailbox permission | – | Mailbox | P1 | Tests 4, 8 | Verified |
| Assigned by Me | – | `personal.py`, `lists.js` | Eleven filters, first and current deadline, days late, changes, reminder, update request, escalation | – | – | `delegated_*`, `original_due`, `due_changes` | – | P1 | Tests 3, 5, 7 | Verified |
| Grid | – | `lists.js` | Inline edit, resize, reorder, hide, multi-sort, multi-select, bulk change, subtasks, keyboard, context menu | Shows 500 rows at most; no bulk selection on a phone | Virtual scrolling if lists grow | `prefs` | – | P1 | Tests 8, 10 | Incomplete |
| Task panel | Read view + dialogs | `panel.js` | Autosave, conflict choice, subtasks, promotion, mentions, replies, history by kind, full screen | Task favourites; file upload (links to SharePoint only) | Upload with SharePoint sign-in | `task_labels`, `comments` | SharePoint | P1 | Tests 9, 11, 16, 17 | Incomplete |
| Board | Status only | `lists.js` | By status, priority, owner, date, project, phase; drag and drop | Drag by touch (the menu does it) | – | – | – | P1 | Test 9 | Verified |
| Inbox | Dialog | `notify.py`, `lists.js` | Categories, unread, archive, snooze, choices | Email or phone push | Decide the channel | `notifications` | Teams, email | P1 | Opens the right task | Verified |
| Search and filters | One field | `personal.lookup` | Suggestions while typing; place, owner, status, date, project, priority, label | Search inside comments and files | On demand | – | – | P1 | Private work never appears | Verified |
| Phone | 390 px | `work.css` | 360, 390 and 430 px | Work without a connection; real iPhone and Android | Try on real phones | – | – | P1 | Test 15 | Incomplete |
| Microsoft 365 | Links, simulated Teams | `integrations.py` | As in 1.0 | Flagged emails, real Teams, SSO, file picker | Section 5 | – | Fabian Kuka | P1 | A real message arrives once | Blocked |
| Projects | Phases, progress | `service.py` | Grid, board, calendar, favourites | Timeline, dependencies, milestones, custom fields | Phase 2 | New tables | – | P2 | – | Incomplete |
| Portfolios, goals, workload | – | – | – | All | Phase 2 | New tables | Projects | P2 | – | Missing |
| One task for many locations | – | – | – | All | Phase 3; useful for openings and compliance | New tables | – | P2 | – | Missing |
| Requests and approvals | Full request cycle, one approver | `service.py` | Unchanged | Several approvers, form builder | Phase 3 | New tables | – | P3 | – | Incomplete |
| Recurring tasks | Shift routines | `service.next_due` | Day, weekday, week, month, quarter, year; one next task per completion | Rules and triggers | Phase 3 | `repeat`, `repeat_of` | – | P2 | One next task only | Verified |
| Reporting | Summary | `service.py` | Subtasks and private tasks do not change the figures | Trends, comparison by location | Phase 3 | – | – | P3 | – | Incomplete |
| Unicorn and MCP | 5 read, 2 draft, 3 write tools | `mcp.py` | Four more read tools: my day, delegated, waiting, approvals | Flagged emails; portfolio tools | After the mailbox | – | – | P2 | Test 20 | Verified |

No module was classed as needing a rewrite.

## 3. Code and database

New: `personal.py`, `migrations/003_work_v11.sql`, `static/lists.js`, `static/panel.js`, `static/app.js`, `tests/test_v11.py`, `tests/test_screens.py`, this document.
Changed: `db.py`, `integrations.py`, `mcp.py`, `notify.py`, `policy.py`, `proposals.py`, `routines.py`, `server.py`, `service.py`, `static/work.js`, `static/work.css`, `static/index.html`, both language files, `README.md`, `tests/test_rules.py`, `tests/test_scenarios.py`. No file of Pulse, Finance or Purchasing changed.

**Migration 003** runs once, when the container starts, in one transaction: if anything fails, the database stays as it was. It rebuilds `tasks`, `task_people` with every row, adds the new columns and tables, and works out the first deadline, the number of changes and who assigned the task from the history.
Going back to 1.0 after it has run means restoring the copy of `work.db` taken before the deploy.

## 4. Test results

63 of 63 passed: 47 on the server side (also on Python 3.12, the version of the container) and 16 in Chromium.

| # | Acceptance test | Result | Where |
|---|---|---|---|
| 1 | Private task by title only | Passed | `test_01`, `test_a01` |
| 2 | Five in a row by keyboard | Passed; repeated sends made no duplicates | `test_02`, `test_a01` |
| 3 | Delegate a task | Passed | `test_a03` |
| 4 | Seen in the employee's My Tasks | Passed | `test_a03` |
| 5 | Seen in the manager's Assigned by Me | Passed | `test_a03` |
| 6 | My Day without duplication | Passed | `test_06`, `test_a06` |
| 7 | New date keeps the original | Passed | `test_07`, `test_a07` |
| 8 | Edit in the grid | Passed | `test_a07` |
| 9 | Same change on board and panel | Passed | `test_a07` |
| 10 | Filters, scroll and selection stay | Passed | `test_a09` |
| 11 | Subtask moves the parent | Passed | `test_10`, `test_a10` |
| 12 | Review reaches the approver | Passed | `test_11`, `test_a11` |
| 13 | Private stays private | Passed: address, list, search, labels, export, figures, MCP; also for the administrator and the COO | `test_12` |
| 14 | Task from an email, once | Passed **with a simulated mailbox only** | `test_a13`, `test_scenarios` |
| 15 | Complete and add evidence on a phone | Passed in emulation with a note; the camera needs a real phone | `test_a14` |
| 16 | A failed save can be recovered | Passed, also after reloading the page | `test_a15` |
| 17 | Two editors | Passed: different fields are both kept, the same field asks | `test_16`, `test_a16` |
| 18 | Existing data stays readable | Passed on a 1.0 demo database (35 tasks, 24 tables, no row changed); **not on a copy of the live one** | `test_18` |
| 19 | Every menu entry works | Passed for five roles | `test_a19` |
| 20 | MCP follows the person's permissions | Passed; the conversation with the model was not run | `test_20`, `test_scenarios` |

Speed with 20,000 extra tasks on the test computer: list 30 ms, menu counters 120 ms, My Day 25 ms for a manager and about 0.5 s for one person with thousands of open tasks.

Not verified: the live server, the Docker image, Safari, real iPhone and Android, a screen reader.

## 5. Integration readiness

| Integration | State | Needed | Who |
|---|---|---|---|
| Pulse sign-in | Tested with the real `rhg-identity` code, locally | – | – |
| Unicorn (MCP) | Tested locally without the model; writing is off | `WORK_URL` on the server | Denis Zoi |
| Teams channels | Simulated | A Workflows address for each channel | Owner of each team |
| Outlook to task | Simulated | – | – |
| Flagged emails | Blocked. Old flags will not be imported as active work | Mail read permission for one approved mailbox, or sign-in by each person | Fabian Kuka |
| SharePoint | Links only | Approved sites; `Files.Read` for a file picker | Geri Kuka, Fabian Kuka |
| Microsoft sign-in | Blocked | Entra application | Fabian Kuka |
| Planner and To Do | Blocked, no sync | `Tasks.Read`, and a decision on which side wins | Geri Kuka |
| Outlook calendar | Planned, Phase 2 | `Calendars.Read` | Fabian Kuka |
| Business Central | Not used by RHG Work | – | – |

## 6. Backlog, in order

1. A copy of `work.db` before the deploy; load the structure and memberships if they are still empty.
2. Try it on two real phones, one at a restaurant.
3. Real Teams messages for one team.
4. Project timeline, milestones and dependencies.
5. One task for many locations, with progress by location.
6. Flagged emails, once the mailbox is approved.
7. Outlook calendar in My Day.
8. Portfolios, goals, workload, custom fields.
9. File upload, drag by touch, task favourites.
10. Several approvers, automation rules, reports by location.

## 7. Recommended next phase

Two weeks of real use by one restaurant and one department, then Phase 2 starting with the timeline and dependencies. I would bring "one task for many locations" forward from Phase 3: Sogni and La Galerie open in January and March, and an opening list is that kind of work.
