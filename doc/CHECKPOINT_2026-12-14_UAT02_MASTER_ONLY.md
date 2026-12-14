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
