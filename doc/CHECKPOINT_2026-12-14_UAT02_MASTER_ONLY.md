# UAT-02 — whole ERP master and configuration baseline

## 2026-Dec-14 WIB — Local clone confirmed

The owner confirmed that `uat-02` exists on DEV host `odoo19c`, cloned through Odoo Database Manager from `erp-yussyakmal-mrp-test-RO_SO`. Neutralize was selected in the owner screenshot. This is owner evidence of clone creation, with no reset applied or server audit output supplied yet.

Scope covers the entire existing YA ERP: Inventory, Purchasing, Sales, RO and production planning, Manufacturing, WIP, Premix, Packing and store delivery, POS, Accounting and reports as configured. Preserve master records, business settings, and installed addon versions. The DEV module list already supplied by the owner is the version baseline and includes 21 active YA custom addons. Historical operational documents, inventory quantities and reservations, and accounting balances must start at zero. The source DEV database remains the protected baseline.

## Read-only discovery before reset

Run `script/audit_uat02_clone_readonly_ya.sql` only against `uat-02` on `odoo19c`. It rejects other database names and uses a repeatable-read, read-only PostgreSQL transaction. It reports installed and queued module versions, exact row counts of public tables, foreign-key definitions, and columns that may carry polymorphic references. It does not export business record contents. Static checks passed; execution on DEV is pending. Marker `UAT02_CLONE_AUDIT_READONLY_COMPLETE`.

Use the report and active addon source to classify master, configuration, transactional records and mixed dependencies. A table name, row count, or foreign key alone does not authorize deletion. Preserve configuration in shared models and review references that are not foreign keys, including attachment ownership and custom transaction links.

Next milestone is review of the clone audit, then targeted reset design and verification limited to the clone. Prepare matching native/OCA/custom source before applying the clean ZIP to the internet UAT server through Odoo Database Manager. Installed modules are carried in the database restore. Verify Design B database guards for the new target before operator UAT.
