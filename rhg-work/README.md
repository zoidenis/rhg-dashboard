# RHG Work

Detyrat, kërkesat, rutinat e turnit dhe projektet e Revo Hospitality Group. Shërbim më vete në repo-n e Pulse: Python (vetëm bibliotekë standarde) dhe SQLite, porta 8768, te `dashboard.rhg.al/work/`.

## Provoje në kompjuter

`start-demo.bat` (Windows) ose `python server.py --demo`, pastaj <http://localhost:8768>. Zgjidh një person demo dhe ndërroje nga shiriti lart. Njerëzit dhe puna janë të shpikura, Teams dhe Outlook janë simulim, dhe asgjë nuk del nga kompjuteri. Për të nisur nga e para, fshi dosjen `data`.

Testet: `cd tests` dhe `python -m unittest test_v11 test_scenarios test_rules test_with_pulse`. Testet në shfletues: `pip install playwright`, `playwright install chromium`, pastaj `python -m unittest test_screens`.

Versioni 1.1 (auditi, mungesat, rezultatet e testeve): `docs/rhg-work-v1.1.md`.

## Çfarë vjen nga Pulse dhe çfarë është e vetja

| Nga Pulse | E RHG Work |
|---|---|
| Hyrja, llogaritë, sesionet (`rhg-identity`, përgjigjja mbahet 20 sekonda) | Baza e të dhënave (`data/work.db`), migrimet (`migrations/`) |
| E drejta `work.use` (hapja) dhe `work.admin` (konfigurimi) | Anëtarësitë: kush, ku, me çfarë roli, nga cila datë deri më cilën |
| Kufizimi i llogarisë në lokacione: vlen edhe këtu | Puna, historiku, njoftimet, radha e mesazheve |

## Lejet (`policy.py`)

| Roli | Çfarë sheh | Çfarë bën |
|---|---|---|
| Punonjës (`staff`) | Punën e vet, rutinat dhe incidentet e ekipit, kërkesat drejt ekipit | Punën e vet, rutinat |
| Përgjegjës (`lead`) | Gjithë punën e njësisë | Edhe cakton, pranon kërkesa |
| Menaxher (`manager`) | E njëjta | Edhe miraton, ndryshon modelet e rutinave |
| Drejtues (`executive`) | Lexon njësinë dhe çdo gjë nën të | Komenton; hap projekte, cakton detyra dhe menaxhon ato që ka dhënë vetë |

- Puna e kufizuar shihet vetëm nga njerëzit e emërtuar në të. Asnjë rol nuk e hap, as `work.admin`.
- Ekrani, kërkimi, përmbledhja, eksporti, njoftimet dhe MCP lexojnë me të njëjtin kusht: `Access.visible()`.
- Detyra private shihet vetëm nga pronari dhe nga njerëzit që ai emërton. Nuk hyn në asnjë numër, raport ose kërkim të të tjerëve.
- Pa anëtarësi aktive ose kur Pulse nuk përgjigjet, aksesi refuzohet.
- Historiku (`audit`) nuk ndryshohet dhe nuk fshihet: e ndalon vetë baza.

## Aktivizimi në server

Merge në `main` nuk e ndez RHG Work. Shtohen vetëm dy të drejta te Roles & permissions; pjesa tjetër pret hapat më poshtë.

1. **Serveri.** Te `/opt/rhg/deploy/.env` shto:
   ```
   WORK_URL=http://work:8768
   WORK_SHAREPOINT_SITES=sites/RHG-Mirembajtje,sites/RHG-PROJEKTE
   ```
   `SERVICE_TOKEN` është aty. Kontrollo `free -m`: serveri ka 1 GB RAM. RHG Work zuri rreth 30 MB në provë, me kufi 96 MB.
2. **GitHub.** Te repo-ja që bën deploy: Settings → Secrets and variables → Actions → Variables → `WORK_ENABLED` = `true`. Pastaj Actions → Deploy → Run workflow. Hapi "RHG Work" kalon testet, dërgon imazhin, e nis dhe rikrijon nginx-in një herë për adresën `/work/`.
3. **Struktura.** Kontrollo `org_rhg.json` (lokacionet dhe kodet BC janë nga regjistri i Pulse, me `verified: false`; struktura u miratua më 23 dhjetor 2026; vendet pa kod BC plotësohen te Konfigurimi). Pastaj:
   ```
   docker compose --profile work exec work python server.py --load-org org_rhg.json
   ```
4. **Të drejtat.** Pulse → Admin → Roles & permissions: jepi `work.use` roleve që do ta përdorin. Administratori e merr vetë.
5. **Anëtarësitë.** RHG Work → Konfigurimi: shto njerëzit nga Pulse, me rolin dhe datat. Pa anëtarësi nuk shihet asnjë punë.
6. **Rutinat.** Turni im → Modelet e rutinave. Një lokacion pa përgjegjës nuk hap rutina; Konfigurimi e thotë.
7. **Kontrolli.** `docker compose --profile work ps work` duhet të thotë `healthy`; pastaj një kërkesë prove nga telefoni deri te konfirmimi.

**Kalimi nga 1.0 në 1.1.** Migrimi 003 zbatohet vetë kur niset kontejneri, në një transaksion. Para tij shërbimi ruan vetë një kopje të plotë, `data/work.db.before-003`: kthimi te 1.0 bëhet vetëm me atë kopje.

Fikja: `WORK_ENABLED` = `false`, hiq `WORK_URL`, `docker compose --profile work stop work` dhe `docker compose up -d identity`. Të dhënat mbeten te volumi `work-data`, që hyn në `backup.sh`.

## Integrimet

Gjendja e gjallë, suksesi dhe gabimi i fundit janë te Konfigurimi → Integrimet.

| Integrimi | Gjendja më 23 dhjetor 2026 | Kufijtë | Çfarë duhet | Pronari | Si verifikohet |
|---|---|---|---|---|---|
| Hyrja me Pulse | Provuar me `rhg-identity` të vërtetë, në kompjuter | Sesioni i personit | – | – | `tests/test_with_pulse.py` |
| Microsoft Entra ID | Content required | – | SSO në `rhg-identity`, llogaria e lidhur me `oid` | Fabian Kuka | Hyrje me llogari rhg.al pa fjalëkalim të Pulse |
| SharePoint | Lidhje dokumentesh: kontrolli i adresës u provua, pa lidhje reale. Zgjedhësi i skedarëve: Content required | Vetëm site-t te `WORK_SHAREPOINT_SITES`; skedarin e hap SharePoint me lejet e personit | Lista e site-ve. Për zgjedhësin: hyrje e deleguar me `Files.Read` | Geri Kuka, Fabian Kuka | Hap një lidhje me një llogari pa akses: SharePoint e refuzon |
| Outlook | Provuar me simulim | RHG Work nuk hyn në kuti postare. Unicorn e lexon email-in me llogarinë e personit dhe sjell subjektin, dërguesin, lidhjen | Për kuti të miratuar: `Application Mail.Read` me RBAC for Applications, vetëm për atë kuti | Fabian Kuka | `Test-ServicePrincipalAuthorization`: `True` për kutinë, `False` për një tjetër |
| Teams | Provuar me simulim | Mesazhi ka kodin, vendin dhe lidhjen, kurrë titullin. Puna e kufizuar nuk dërgohet | Webhook "Workflows" për çdo kanal, te `WORK_TEAMS_WEBHOOKS='{"MIREMBAJTJE":"https://…"}'` | Pronari i çdo ekipi në Teams | Kërkesë prove: një mesazh në kanal; gjendja bëhet "I verifikuar me lidhje reale" |
| Planner dhe To Do | Nuk u verifikuan dot: konektori nuk ka `Tasks.Read` | Pa sinkronizim në v1 | Leja e leximit dhe vendimi për pronësinë | Geri Kuka | Numri i planeve aktive në 90 ditët e fundit |
| MCP për Unicorn | Provuar me `rhg-identity` të vërtetë; biseda me modelin jo | Vepron si personi që pyet. Shkrimet të fikura | `WORK_URL`; për shkrimet `WORK_MCP_WRITES=on` | Geri Kuka | Pyetje te Unicorn për punën e bllokuar të një lokacioni |

Një mesazh që dështon mbetet në radhë dhe riprovohet. Kur përgjigjja e Teams humbet, mesazhi shënohet "i pasigurt" dhe e dërgon përsëri vetëm një njeri, sepse mund të ketë mbërritur.

### Regjistrat që ekzistojnë sot

- **RHG-Mirembajtje → ASR** dhe **RHG-Blerje → Kerkesa PRO** (Microsoft Lists, pilot) mbulojnë të njëjtat kërkesa si RHG Work. Kalimi te RHG Work u miratua, por u la për më vonë (Geri, 23 dhjetor 2026): listat mbeten siç janë. Kur të bëhet, duhet eksporti i tyre në Excel. Fushat `source` dhe `source_ref` ruajnë identifikuesin burimor.
- **Action Center i Pulse** mban përjashtimet që gjejnë kontrollet. RHG Work mban punën që caktojnë njerëzit. Në v1 nuk sinkronizohen.
- **Planner.** Vlerë do të kishte një import i njëhershëm i planeve aktive, me lidhjen burimore. Sinkronizimi dykahësh pret vendimin kush fiton kur ndryshojnë të dyja dhe çfarë ndodh kur njëra anë fshin.

## MCP

`POST /work/mcp`, me çelës personal (Profili im → Çelësat) ose, brenda Pulse, me sesionin e personit që pyet Unicorn-in (`rhg-identity/work_mcp.py`).

- **Lexim:** `get_my_day`, `list_delegated_tasks`, `list_waiting_for`, `get_pending_approvals`, `list_my_tasks`, `list_team_tasks`, `get_task`, `get_location_work_summary`, `get_overdue_and_blocked_work`
- **Draft:** `draft_task_from_email`, `draft_task`
- **Shkrim** (vetëm me `WORK_MCP_WRITES=on`): `create_task`, `add_task_comment`, `update_task_status`

Asnjë mjet nuk ndryshon gjë vetë. Përgatit ndryshimin, dhe personi e konfirmon te Draftet me sesionin e vet; leja rivlerësohet në atë çast. I njëjti `idempotency_key` kthen të njëjtin veprim. Çelësat skadojnë pas 90 ditësh dhe ndalen bashkë me llogarinë në Pulse. `dashboard.rhg.al` hapet vetëm me VPN, ndaj një agjent jashtë rrjetit nuk e arrin.

## Kodi

| Skedari | Çfarë mban |
|---|---|
| `policy.py`, `auth.py` | Kush është personi dhe çfarë lejohet |
| `service.py` | Detyrat, kërkesat, projektet, përmbledhja, historiku |
| `personal.py` | Dita ime, zgjedhjet e personit, kujtesat, ndryshimet në grup |
| `routines.py` | Rutinat, dorëzimi i turnit, provat |
| `proposals.py`, `mcp.py` | Draftet, konfirmimi, mjetet e Unicorn |
| `integrations.py`, `notify.py` | Teams, SharePoint, radha, njoftimet |
| `server.py` | HTTP |
| `static/` | `work.js` baza dhe format, `lists.js` tabela, kanban, kalendari dhe ekranet, `panel.js` detyra e hapur, `app.js` menuja dhe nisja; fjalët te `static/i18n/sq.json` dhe `en.json` |
| `seed_demo.py` | Të dhënat demo, vetëm për mjedisin e testimit |
