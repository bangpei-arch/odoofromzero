# UAT-02 — whole ERP master and configuration baseline

## 2026-Dec-14 WIB — Local clone confirmed

The owner confirmed that `uat-02` exists on DEV host `odoo19c`, cloned through Odoo Database Manager from `erp-yussyakmal-mrp-test-RO_SO`. Neutralize was selected in the owner screenshot. This is owner evidence of clone creation, with no reset applied or server audit output supplied yet.

Scope covers the entire existing YA ERP: Inventory, Purchasing, Sales, RO and production planning, Manufacturing, WIP, Premix, Packing and store delivery, POS, Accounting and reports as configured. Preserve master records, business settings, and installed addon versions. The DEV module list already supplied by the owner is the version baseline and includes 21 active YA custom addons. Historical operational documents, inventory quantities and reservations, and accounting balances must start at zero. The source DEV database remains the protected baseline.

## Read-only discovery before reset

Run `script/audit_uat02_clone_readonly_ya.sql` only against `uat-02` on `odoo19c`. It rejects other database names and uses a repeatable-read, read-only PostgreSQL transaction. It reports installed and queued module versions, exact row counts of public tables, foreign-key definitions, and columns that may carry polymorphic references. It does not export business record contents. Static checks passed; execution on DEV is pending. Marker `UAT02_CLONE_AUDIT_READONLY_COMPLETE`.

Use the report and active addon source to classify master, configuration, transactional records and mixed dependencies. A table name, row count, or foreign key alone does not authorize deletion. Preserve configuration in shared models and review references that are not foreign keys, including attachment ownership and custom transaction links.

Next milestone is review of the clone audit, then targeted reset design and verification limited to the clone. Prepare matching native/OCA/custom source before applying the clean ZIP to the internet UAT server through Odoo Database Manager. Installed modules are carried in the database restore. Verify Design B database guards for the new target before operator UAT.

## Initial audit received — mixed records require separation

Feri returned `UAT02_CLONE_AUDIT_READONLY_COMPLETE` on revision `ca81cb6`, and owner supplied the complete audit log. It confirms `uat-02` read-only, 117 installed modules including 21 YA addons, 704 public tables, 244 nonempty tables and 2,639 foreign keys. It shows 6 PO, 18 SO, 78 MO, 80 pickings, 1,605 stock moves, 386 stock quant rows, 11 accounting moves, 5 payments, 3 POS orders and 1 POS session. Quant row count alone does not prove nonzero stock or reservations. YA transactions include 101 production plans, 31 store RO, 12 consolidation closing records, 9 WIP plans and 2 Premix plans. Examples of master/configuration to preserve include 489 accounts, 10 journals, 18 taxes, 2,547 product records, 955 BoMs, 30 warehouses, 69 WIP Maximum Stock rows and 3,160 purchase UoM rules.

The payload shows 5,047 `product_value` rows with nullable product, lot and stock move references, 585 attachments and 12,971 messages. Odoo 19 uses `product.value` both for standard-cost history and stock move value adjustments. Its stock move FK uses ON DELETE SET NULL. Classify move-linked rows before deleting moves so they cannot lose their provenance, and preserve product-level costs. Attachment/chatter cleanup must use exact transactional model ownership. Opening accounting references and reconciliation also require mapping. Initial audit report is kept outside GitHub.

Run `script/audit_uat02_mixed_data_readonly_ya.sql` on the same clone to count stock and reservation rows, classify product value links, identify opening accounting moves, and inventory attachments, chatter, followers and External IDs by model. It contains no data mutation and returns aggregate counts only. Static preflight passed against the attached schema output; PostgreSQL execution pending. Marker `UAT02_MIXED_DATA_AUDIT_READONLY_COMPLETE`. No reset has been run.

## Mixed data evidence received — rollback-only rehearsal ready

Owner provided the complete mixed-data audit with marker `UAT02_MIXED_DATA_AUDIT_READONLY_COMPLETE`. All 5,047 Product Value rows reference products only. No rows reference a lot or stock move, and no rows are without a reference. Preserve the complete Product Value table. Of 386 quants, 378 have nonzero physical stock and 37 have reserved quantities. The 11 posted accounting moves comprise 5 journal entries, 4 vendor bills and 2 customer invoices, with no opening move. Attachments and chatter exist on both master and transaction models; preserve master-owned records and clean transaction-linked records by exact model rather than clearing shared tables.

`script/rehearse_uat02_reset_ya.sql` runs only on the `uat-02` clone on DEV. It deletes the explicitly reviewed transaction rows inside a single transaction, leaves normal FK enforcement enabled, compares fingerprints of protected master/configuration and retained rows, verifies zero rows in the transaction targets, and always rolls back on completion. Any error aborts the session and rolls back. It does not alter files, sequences, module versions or the source database. Expected marker `UAT02_RESET_REHEARSAL_PASS_ROLLED_BACK`. Local static verification covered all 88 target tables, ordering of restrictive FKs against the uploaded audit, database guard, protected master exclusions and explicit rollback. PostgreSQL execution and permanent reset are pending.

## First rehearsal stopped at reconciliation FK — order corrected

Feri ran `script/rehearse_uat02_reset_ya.sql` at revision `2761734`. PostgreSQL stopped because deleting `account_move` triggered a cascade into `account_move_line` while `account_partial_reconcile_debit_move_id_fkey` still referenced the line. The script used an uncommitted transaction and ON_ERROR_STOP. No successful rehearsal marker or permanent reset was reported.

The revised order places partial reconciliation before journal lines and journal lines before journal entries. The same child-first rule was checked for all 88 existing reset targets using 91 restrictive and cascade dependencies from the attached audit, with the same already-explicit MO/packing circular link cleared inside the rehearsal transaction. Static order checks passed. Target scope, master fingerprints and unconditional rollback are preserved. Repeat only the rehearsal on `uat-02` and review its marker and post-rollback row counts.

## Rollback rehearsal PASS — permanent reset prepared

Feri reported revision `55e1e1b` and `UAT02_RESET_REHEARSAL_PASS_ROLLED_BACK` from DEV `uat-02`. All 88 reviewed transaction tables were empty inside the rehearsal. Protected rows across 616 tables matched and all 5,047 Product Value rows were retained. After rollback, 1,605 stock moves and 11 journal moves remained in the clone.

`script/apply_uat02_reset_dev.sh --apply-uat-02` is the permanent apply entry point. It requires host `odoo19c`, targets only `uat-02`, checks key baseline counts against the successful rehearsal and commits the same deletion and protected-row checks. Direct execution of the SQL still defaults to rollback. Expected permanent marker `UAT02_PERMANENT_RESET_APPLIED`. Permanent apply awaits owner authorization.

Before GUI ZIP export, check the clone filestore using `script/prepare_uat02_filestore_ya.py` in the Odoo shell on DEV. Its default mode reports only aggregate counts. With explicit `YA_APPLY_UAT02_FILESTORE_GC=1`, it checks retained files under an attachment lock and uses Odoo's GC to discard unreferenced attachment payloads. This avoids exporting detached transaction files, since Odoo's GUI ZIP copies the filestore directory. Expected marker `UAT02_FILESTORE_CLEAN`. Local checks confirmed the apply branch reuses the successfully rehearsed SQL, the default rollback still works by design, and mock filestore cleanup preserves referenced blobs. Permanent reset and filestore operation have not been run on DEV.

## Owner authorization — DEV clone only

The owner authorized permanent transaction reset only for `uat-02` on `odoo19c` after the successful rollback rehearsal. Feri can run the prepared apply command on that clone. Execution, filestore verification and export/restore evidence are still pending. This authorization does not extend to other databases or hosts.

## Permanent DEV-clone reset committed

Feri reported `UAT02_PERMANENT_RESET_APPLIED` at revision `6f47ee4`. The production-style apply checks confirmed 88 transaction tables empty, retained rows checked across 616 tables, and 5,047 Product Value rows preserved. The post-commit query returned zero stock moves and zero journal moves. The reset targeted only `uat-02` on `odoo19c`. Do not repeat the permanent reset.

Next run the DEV filestore preview for retained and unreferenced files before generating the clean GUI ZIP. No filestore runtime, ZIP export, internet restore, or internet UAT smoke test evidence has been received yet.

## DEV filestore preview PASS

Feri reported `UAT02_FILESTORE_REFERENCED=500`, `UAT02_FILESTORE_ORPHANS=8` and `UAT02_FILESTORE_PREVIEW_COMPLETE` on reset clone `uat-02`. The preview found no missing retained file and did not delete any file. Run the guarded native filestore cleanup only on this clone and verify `UAT02_FILESTORE_CLEAN` before making the GUI ZIP. Internet UAT remains untouched.

## DEV filestore cleanup PASS — ready for GUI ZIP export

Feri reported `UAT02_FILESTORE_CLEAN` on `odoo19c` for clone `uat-02`. The operation validated 500 referenced files and cleared the 8 unreferenced blobs found before collection. The clean clone is ready to be exported as a ZIP including filestore through the DEV Database Manager. Export has not been reported yet.

Before any internet restore, identify the target Odoo service, configuration and active addon paths and compare native, OCA, and YA source versions with the 117-module DEV baseline. Restore to the isolated UAT-02 target only after matching code is available. Do not reinstall modules already installed in the restored database. Internet server runtime readiness and restore remain unverified.

## Internet GUI restore reported by owner — runtime audit ready

The owner reports the clean DEV ZIP was restored as `uat-02` on internet host `erp-19632`. Feri confirmed the active service is `odoo.service`, running as `odoo` with Python at `/opt/odoo/venv/bin/python3`, server code under `/opt/odoo/odoo`, and config `/etc/odoo.conf`. Active configured addon directories include native Community, OCA repositories, and `/opt/odoo/custom-addons`. The reported restore does not establish that the internet addon sources match DEV or that user workflows load.

`script/audit_uat02_addon_runtime_ya.sh` is read-only and runs on both the DEV clone and restored internet database. It reads the installed list with PostgreSQL read-only mode, resolves each addon using the host's configured Odoo runtime without loading the database registry, and prints installed versus manifest versions, availability, normalized source fingerprints, and YA Python files that mention the legacy RO_SO database by exact name. It also fingerprints the core package. Shell syntax and mocked matching, missing and mismatch behavior passed locally. DEV and internet output comparison remains pending. Do not update modules solely in response to a manifest mismatch; determine source parity first and protect other databases sharing the service.

## Internet runtime parity audit complete — source differences confirmed

Both audit CSVs list the same 117 installed modules and database versions. All 117 DEV source manifests match the installed database versions. On internet UAT, 111 source manifests match and 6 YA module directories are missing: `ya_capacity_reporting`, `ya_mo_component_consumption`, `ya_mo_scrap_navigation`, `ya_wip_management`, `ya_wip_material_preview`, and `ya_wip_planning`. Of present modules, 84 source fingerprints differ despite matching manifest versions (79 native addons, 2 OCA addons, 3 YA addons); the Odoo core fingerprint also differs.

YA source differences are `ya_finished_packing_transfer`, `ya_packing_store_delivery`, and `ya_sale_production_capacity`. OCA differences are `account_asset_management` and `account_usability`. Current DEV sources contain legacy RO_SO database checks in Sale/Production Capacity and Store RO, including a hard restriction in the capacity Sales Order confirmation entry point. Check those gates before Design B UAT under a new database name.

`script/pack_uat02_dev_runtime_ya.sh` prepares a private code-only archive from the audited DEV runtime. It verifies the selected core and 117 addon content fingerprints against the DEV CSV, includes the relevant native and external code plus Python package names and versions, and emits an archive path and SHA-256. It contains no database, filestore, or Odoo configuration. Mock archive layout and changed-source rejection passed. Operator archive creation is pending. Verify which databases share the internet Odoo service before choosing how to stage the matching runtime. No internet source, service, or database changes were made in this audit.

## Audited DEV runtime bundle created

Feri reported `UAT02_DEV_RUNTIME_BUNDLE_READY` on DEV revision `57881f0`. Archive: `/home/feri/uat02-dev-runtime.xYqhbs3V.tar.gz`. SHA-256: `a805bb9e936b753a341d85e45792dfaba321ab903fbd379b1718af9144100c3f`. This confirms successful code packaging and source verification against the DEV audit. Internet transfer/checksum verification and the target database/service scope check are pending. Keep the archive separate from the existing internet Odoo code until the deployment scope is known.

## Internet checksum verified — stage separately from the shared service

Feri reported `uat02-dev-runtime.xYqhbs3V.tar.gz: OK` on `erp-19632`. The PostgreSQL cluster lists `erp-yussyakmal`, `erp-yussyakmal-mrp-test-RO_SO`, and `uat-02`. Feri's config scan found no explicit db_name, dbfilter, or list_db setting in `/etc/odoo.conf`. The runtime for `uat-02` should therefore be staged under `/opt/odoo-uat02` independently of the existing `/opt/odoo` paths. Verify the staged CLI as the existing runtime user before attempting an isolated UAT registry check. Its final routing and service scope remain pending. No shared service configuration changes, restarts, or internet transaction tests have been reported.

## Isolated internet CLI startup PASS

Feri extracted the verified runtime bundle into `/opt/odoo-uat02` and, using `/opt/odoo/venv/bin/python3` as `odoo`, got `Odoo Server 19.0`. This proves the staged CLI starts, not that it can load the restored registry or all 117 installed modules.

Next run a one-off registry smoke limited to `uat-02`, using the staged addon paths, no HTTP, no cron, and no install or update flags. Odoo may perform its normal technical initialization while loading a registry. The verification queries then use a read-only transaction and check resolved addon paths, fully loaded modules, and zero core transaction rows. The shared internet service and routing are outside this smoke.

## Internet staged registry PASS

Feri reported `UAT02_REGISTRY_PASS: 117 modules, stock moves=0, quants=0, journal moves=0` on `erp-19632`. The smoke confirmed the full installed module set loaded, addon paths resolve under `/opt/odoo-uat02`, and manifest versions match the restored database. This is registry evidence. The log warned about missing not-null constraints on account journal reconcile mode and three purchasing discount fields. No schema repair was attempted.

Next verify the staged runtime can serve the UAT-02 web login via a short-lived localhost-only service with exact database filter, database list disabled, and cron disabled. Verify the shared service and public routing separately before enabling team access. The current database-name guards still require review prior to Design B operational UAT.

## Isolated web login PASS — 2026-Dec-15 WIB handover

Feri reported `UAT02_WEB_HTTP=200` at `http://127.0.0.1:8079/web/login?db=uat-02` from the temporary `odoo-uat02-smoke` unit on `erp-19632`. Early retries returned connection refused while the listener started. The command stopped the transient unit on exit. This verifies the local login page, and no login credentials or team access have been exercised.

Next set up a persistent, localhost-only `odoo-uat02.service` with the tested staged code, exact UAT-02 database filter, no database list, and cron disabled. Identify the current reverse proxy before configuring a separate HTTPS hostname. No change to the existing `odoo.service` or public routing was evidenced. Validate isolation from the legacy service and review RO_SO application guards before opening operational UAT.

## 2026-Dec-15 WIB — Design B database gate on UAT-02

The owner reported `Hanya Packing Admin di clone RO_SO.` while opening the P1/P2 queue in UAT-02. The queue's server action immediately calls the refresh method, which checked both the original database name and Packing Admin group. The same original database selector is also used by cutoff, PP1/PP2, MR, MO, final Packing, and the slot fence. A menu-only override would allow an inconsistent partial Design B flow.

The code now selects `uat-02` when `YA_DESIGN_B_UAT02=1` is explicitly set at process startup. The default selector remains the original RO_SO database. Only the dedicated `odoo-uat02.service` receives that environment variable; no shared service changes are included. Packing Admin, other ACLs, identity tokens, cutoff logic, and concurrency guards remain enforced. The queue now reports a database scope failure distinctly from a role failure.

`script/apply_uat02_design_b_ya.sh --apply` checks the host, dedicated service, and exact staged source fingerprints, backs up and patches only the nine staged Python files, and restarts only that unit. No module upgrade is needed. It checks localhost login after restart and attempts rollback if deployment fails. Local verification covered exact patch application, Python and Bash syntax, default DB scope and UAT opt-in, and retained role/token conditions. Internet deployment and opening the queue with a Packing Admin account are pending.

## 2026-Dec-15 WIB — Design B feature setting replaces fixed database names

Owner questioned authorizing Design B by database name, which changes across DEV, UAT and production. The prior temporary RO_SO/uat-02 service selector is superseded. Design B participation is now an explicit database-local Odoo parameter, `ya.design_b.enabled=1`. The helper uses the standard cached Odoo configuration API. Role/ACL checks, private tokens, cutoff logic, and the Packing slot fence still run independently. App code compares no fixed database name for these Design B gates. Odoo service binding and database filtering continue to handle routing. No role membership is changed by this setting.

The refreshed internet installer supports both the original source bundle and the previous temporary patch state, verifies exact known source baselines, patches the dedicated runtime, enables only the restored UAT-02 database, and restarts only `odoo-uat02.service`. It removes the known obsolete environment override if present and attempts to restore prior code and setting if deployment fails. No module update or schema migration is involved. If these new sources are later deployed onto the already-accepted DEV Design B database, enable its setting before switching that runtime to the new code. DEV deployment is outside this patch run.

Local checks applied both installer patches to their staged baselines and verified identical Python results, the feature setting default-off behavior, no fixed database selectors, and preserved role/token checks. Internet apply and operator queue validation remain pending.

## Persistent internet UAT-02 service active

The initial Design B apply exited at its service guard. Feri confirmed that `odoo.service` was active and `odoo-uat02.service` had not yet been installed. The apply did not reach any source or database mutation.

Feri installed and enabled `odoo-uat02.service` on `erp-19632` using the staged runtime and exact UAT database filter. Terminal evidence shows both services active and `UAT02_WEB_HTTP=200` at the dedicated 127.0.0.1:8079 login after startup retries. This is local service evidence. The per-database Design B patch has not yet been applied and public routing has not been verified. Next run the latest dedicated installer and verify the P1/P2 queue as Packing Admin.

## Internet HTTP access confirmed — Design B patch still pending

Owner chose direct network binding for UAT on port 8079 and confirmed browser access. HTTPS and reverse proxy setup are deferred by owner. The P1/P2 menu still displays the original `Hanya Packing Admin di clone RO_SO.` string. The replacement source does not contain that message. No successful `UAT02_DESIGN_B_DATABASE_SETTING_ENABLED` marker has been received. Apply the latest installer on the active dedicated UAT-02 service and verify the queue on port 8079.

## 2026-Dec-15 WIB — Design B import dependency corrected after rollback

Feri reported that the first configuration-based apply reached source patch and setting insert, but the updated registry returned HTTP 500 while importing `mo2_finished_goods_wave.py` at its import of `mo_scrap_native_source.py`. The installer restored the staged source and removed the inserted feature setting. Feri verified post-rollback HTTP 200.

Source inspection traced the failure to six indirectly loaded Design B helpers still importing the removed `DB` selector. Their checks now use the same database-local `design_b_enabled` function as callers. The revised installer packages 38 Python files, validates the two known starting baselines, and tests registry loading from a temporary copy of the candidate addons without restarting the dedicated service or changing the Design B setting. If that preflight succeeds it applies the candidate and reports the actual HTTP status after restart. Local patch replay of both baselines and Python/Bash syntax passed. Live registry preflight and the Packing Admin menu are pending.

## 2026-Dec-15 WIB — Candidate preflight caught remaining addon imports

The operator confirmed the pinned revised installer ran its candidate registry check and stopped at `ya_capacity_reporting/models/store_receipt_report.py` because it still imported `DB`. This failure occurred before changing active addon code or the feature setting. The follow-up enumerated 159 runtime Python files recursively across the init/import trees of all 21 active YA addons. Three report entry points, MO Component Consumption, and MO Scrap Navigation still imported the removed selector. All five now use the same database-local Design B policy and retain their existing role checks.

The package now includes 43 changed Python files. The preflight requires all 117 installed modules and asserts all five affected addon packages resolve under the temporary addon path. Both supported source baselines replayed to the exact expected sources locally. The runtime preflight and Antrean P1/P2 GUI test are still pending on `erp-19632`.

## 2026-Dec-15 WIB — UAT-02 module inventory increased to 122

The v3 candidate loaded YA addon imports successfully. Registry validation then stopped because UAT-02 now reports 122 installed modules, five more than the original 117-module bundle. The read-only audit confirmed `loyalty` (19.0.1.0), `pos_discount` (19.0.1.0), `pos_loyalty` (19.0.2.0), `pos_sale_loyalty` (19.0.1.0), and `sale_loyalty` (19.0.1.0) are installed, with no pending module states. The operator did not supply the time or cause of those installs. The v3 stop preceded any active patch.

Keep the five installed modules. Supply only their native source directories from the DEV Community tree to the isolated `/opt/odoo-uat02/odoo/addons`. The v4 installer now requires these staged manifests and preflights all 122 current installed modules, verifying versions, before changing the active Design B source or setting. The existing patch payload is byte-for-byte unchanged. Shell syntax and Python preflight checks passed locally; supplemental transfer, live preflight and GUI verification remain pending.

## 2026-Dec-15 WIB — Design B activated on internet UAT-02

Feri copied the five native Loyalty/POS source directories from the existing internet Odoo checkout into the isolated UAT-02 native addon path. The v4 installer completed its guarded 122-module registry preflight and applied the database-local Design B setting. Reported markers: `UAT02_DESIGN_B_HTTP=200` and `UAT02_DESIGN_B_DATABASE_SETTING_ENABLED HTTP=200`. Backup path on the internet host: `/root/uat02-design-b-baseline.ffScaXxS`. Early loopback connection refusals ended when the dedicated service finished restarting.

No module installation was part of this operation. It restarted the dedicated `odoo-uat02.service` only. The source path for the five supplemental native addons was the existing internet Odoo checkout; manifest-version and registry validation passed, with no comparison of those five source fingerprints against DEV. Next verify Antrean P1/P2 as Packing Admin at port 8079. Operational UAT evidence remains pending.

## 2026-Dec-15 WIB — Internet UAT-02 menus accepted

After the successful Design B activation on the dedicated internet runtime, the owner confirmed that all menus can be opened in UAT-02. This closes the menu-access check, including the previously reported P1/P2 issue at owner report level. No repeat deployment or menu test is needed. Transaction posting, role-by-role testing, and department sign-off have not been reported.

## 2026-Dec-15 WIB — PP1/PP2 menu visibility needs separate verification

The owner clarified that the earlier general menu acceptance did not include observing Antrean PP1/PP2. The menu is currently reported absent in UAT-02. The runtime activation and HTTP 200 evidence remain valid. The expected menu is under SEBELUM PRODUKSI and gated by YA Packing - Admin Konsolidasi. Verify the live menu and parent records, linked server action, and the operator's effective group in the UAT database before any change. Source status and menu visibility are separate. No new deployment or permission change has been performed.

## 2026-Dec-15 WIB — PP1/PP2 per-account access review on hold

The live query confirmed the PP1/PP2 queue and its immediate parent are active on UAT-02, and an active Administrator has effective Packing Admin membership. The owner confirmed Antrean PP1/PP2 opens with one account and is absent from the menu for other users. The owner deferred the access review to address a higher-priority issue. No roles were changed. Resume by identifying which accounts are intended to operate PP1/PP2 and verifying their group access.
