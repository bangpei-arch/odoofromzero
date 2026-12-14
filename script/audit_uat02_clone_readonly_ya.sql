\set ON_ERROR_STOP on
\pset pager off

BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;

DO $guard$
BEGIN
    IF current_database() <> 'uat-02' THEN
        RAISE EXCEPTION 'Audit only supports the uat-02 clone, got %', current_database();
    END IF;
    IF to_regclass('public.ir_module_module') IS NULL THEN
        RAISE EXCEPTION 'Odoo schema not found in uat-02';
    END IF;
END;
$guard$;

\echo === DATABASE ===
SELECT current_database() AS database_name,
       current_setting('transaction_read_only') AS transaction_read_only;

\echo === INSTALLED AND QUEUED MODULES ===
SELECT name, state, latest_version
FROM public.ir_module_module
WHERE state IN ('installed', 'to install', 'to upgrade', 'to remove')
ORDER BY name;

\echo === EXACT TABLE COUNTS ===
\pset format csv
\pset tuples_only on
\echo table_name,row_count
SELECT format('SELECT %L AS table_name, count(*) FROM %I.%I',
              cls.relname, ns.nspname, cls.relname)
FROM pg_catalog.pg_class AS cls
JOIN pg_catalog.pg_namespace AS ns ON ns.oid = cls.relnamespace
WHERE ns.nspname = 'public'
  AND cls.relkind IN ('r', 'p')
  AND NOT cls.relispartition
ORDER BY cls.relname
\gexec
\pset tuples_only off

\echo === FOREIGN KEYS ===
SELECT child.relname AS child_table,
       parent.relname AS parent_table,
       con.conname AS constraint_name,
       pg_catalog.pg_get_constraintdef(con.oid) AS definition
FROM pg_catalog.pg_constraint AS con
JOIN pg_catalog.pg_class AS child ON child.oid = con.conrelid
JOIN pg_catalog.pg_class AS parent ON parent.oid = con.confrelid
JOIN pg_catalog.pg_namespace AS child_ns ON child_ns.oid = child.relnamespace
JOIN pg_catalog.pg_namespace AS parent_ns ON parent_ns.oid = parent.relnamespace
WHERE con.contype = 'f'
  AND child_ns.nspname = 'public'
  AND parent_ns.nspname = 'public'
ORDER BY child.relname, parent.relname, con.conname;

\echo === CANDIDATE POLYMORPHIC REFERENCES ===
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND column_name IN ('res_model', 'res_model_id', 'res_id', 'model', 'model_id')
ORDER BY table_name, column_name;

ROLLBACK;
\echo UAT02_CLONE_AUDIT_READONLY_COMPLETE
