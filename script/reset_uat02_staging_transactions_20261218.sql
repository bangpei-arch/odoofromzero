-- Historical record of the 18 Dec 2026 staging reset. Do not rerun without a new audit.
-- The apply baseline reflects the pre-reset database and intentionally fails on current staging.
\set ON_ERROR_STOP on
\pset pager off
\if :{?uat02_apply}
\else
\set uat02_apply off
\endif
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL lock_timeout = '5s';

-- Staging only. Rehearsal is the default; explicit apply opts into commit.
-- Closing the session on any error before commit rolls the transaction back.
DO $guard$
BEGIN
    IF current_database() <> 'uat-02' OR current_schema() <> 'public' OR current_user <> 'odoo_staging' THEN
        RAISE EXCEPTION 'Expected public schema of uat-02, got % / %', current_database(), current_schema();
    END IF;
    IF EXISTS (SELECT 1 FROM public.product_value
               WHERE move_id IS NOT NULL OR lot_id IS NOT NULL OR product_id IS NULL)
       OR EXISTS (SELECT 1 FROM public.res_company WHERE account_opening_move_id IS NOT NULL)
    THEN
        RAISE EXCEPTION 'Mixed-data baseline changed; recheck Product Value and opening moves.';
    END IF;
END;
$guard$;

\if :uat02_apply
DO $baseline$
BEGIN
    IF (SELECT count(*) FROM public.stock_move) <> 125
       OR (SELECT count(*) FROM public.account_move) <> 0
       OR (SELECT count(*) FROM public.product_value) <> 5051
       OR (SELECT count(*) FROM public.ir_module_module WHERE state = 'installed') <> 125
       OR EXISTS (SELECT 1 FROM public.ir_module_module WHERE state IN ('to install', 'to upgrade', 'to remove'))
    THEN
        RAISE EXCEPTION 'Clone baseline differs from the successful rehearsal; review before apply.';
    END IF;
END;
$baseline$;
\endif

-- Delete children before their parents, including CASCADE links. Otherwise a parent
-- delete could remove a child before its own RESTRICT references are cleared.
CREATE TEMP TABLE uat_reset_targets (
    seq bigint PRIMARY KEY,
    table_name text UNIQUE NOT NULL
) ON COMMIT DROP;

INSERT INTO uat_reset_targets (seq, table_name)
SELECT ordinality, name FROM unnest(ARRAY[
    'account_analytic_line', 'account_bank_statement', 'account_bank_statement_line', 'account_full_reconcile',
    'account_move__account_payment', 'account_move_line_account_tax_rel', 'account_move_purchase_order_rel', 'account_partial_reconcile',
    'account_payment', 'account_tax_pos_order_line_rel', 'account_tax_purchase_order_line_rel', 'account_tax_sale_order_line_rel',
    'mrp_account_wip_accounting', 'mrp_account_wip_accounting_line', 'mrp_production_group', 'mrp_workorder',
    'pos_order_line', 'pos_pack_operation_lot', 'pos_payment', 'pos_order',
    'pos_session', 'purchase_order_line', 'purchase_order_stock_picking_rel', 'sale_order_line_invoice_rel',
    'sale_order_line', 'stock_move_line_consume_rel', 'stock_move_line', 'stock_package_history',
    'stock_quant', 'stock_reference_move_rel', 'stock_reference_production_rel', 'stock_reference_purchase_rel',
    'purchase_order', 'stock_reference_sale_rel', 'stock_reference', 'stock_scrap_stock_scrap_reason_tag_rel',
    'stock_scrap', 'ya_cdc_pick_confirmation_line', 'ya_cdc_pick_confirmation', 'ya_consolidation_closing',
    'ya_consolidation_slot_fence', 'ya_p3_line', 'ya_p3_release', 'ya_p3_review', 'ya_packing_surplus_line', 'ya_packing_surplus', 'ya_kitchen_buffer_line', 'ya_kitchen_buffer', 'ya_delivery_proof', 'ya_consolidation_timer_queue', 'ya_final_distribution_customer_rel', 'ya_final_distribution_dispatch_rel',
    'ya_final_packing_distribution', 'ya_final_packing_review_line', 'ya_final_packing_supply_line', 'ya_material_requirement_snapshot_line',
    'ya_mr_stage_decision', 'ya_package_ro_qty_audit', 'ya_packing_batch_allocation', 'ya_packing_batch_ya_store_ro_rel',
    'ya_packing_package_component', 'ya_packing_qty_correction', 'ya_planning_revision_audit', 'ya_premix_planning_line',
    'ya_premix_planning_lock', 'ya_receipt_unit_line', 'stock_move', 'ya_sale_capacity_reservation',
    'ya_scrap_batch_line', 'ya_store_receipt_difference', 'ya_store_ro_qty_audit', 'ya_wip_planning_line',
    'account_move_line', 'account_move', 'sale_order', 'stock_picking',
    'ya_final_packing_release', 'ya_package_store_ro_line', 'ya_packing_batch_line', 'ya_packing_package_demand',
    'ya_scrap_batch', 'ya_store_ro_line', 'ya_store_ro', 'ya_final_packing_review',
    'ya_package_store_ro', 'ya_sale_mo2_release_line', 'mrp_production', 'ya_production_planning_line',
    'ya_production_planning', 'ya_sale_mo2_finalization', 'ya_packing_batch',  'ya_premix_planning', 'ya_wip_planning'
]::text[]) WITH ORDINALITY AS tables(name, ordinality);

CREATE TEMP TABLE uat_reset_models ON COMMIT DROP AS
SELECT model.model
FROM public.ir_model AS model
JOIN uat_reset_targets AS target ON target.table_name = replace(model.model, '.', '_');

-- Record links for selectively removed chatter and attachments.
CREATE TEMP TABLE uat_reset_messages ON COMMIT DROP AS
SELECT id FROM public.mail_message
WHERE model IN (SELECT model FROM uat_reset_models) AND res_id > 0;

CREATE TEMP TABLE uat_reset_followers ON COMMIT DROP AS
SELECT id FROM public.mail_followers
WHERE res_model IN (SELECT model FROM uat_reset_models) AND res_id > 0;

CREATE TEMP TABLE uat_reset_activity ON COMMIT DROP AS
SELECT id FROM public.mail_activity
WHERE res_model IN (SELECT model FROM uat_reset_models) AND res_id > 0;

CREATE TEMP TABLE uat_reset_attachments ON COMMIT DROP AS
WITH RECURSIVE related(id) AS (
    SELECT id FROM public.ir_attachment
    WHERE res_model IN (SELECT model FROM uat_reset_models) AND res_id > 0
    UNION
    SELECT attachment.id FROM public.ir_attachment AS attachment
    JOIN related ON attachment.res_model = 'ir.attachment' AND attachment.res_id = related.id
)
SELECT id FROM related;

DO $shared$
BEGIN
    IF EXISTS (
        SELECT 1 FROM public.message_attachment_rel AS link
        JOIN uat_reset_attachments AS attachment ON attachment.id = link.attachment_id
        WHERE NOT EXISTS (SELECT 1 FROM uat_reset_messages WHERE id = link.message_id)
    ) THEN
        RAISE EXCEPTION 'A transaction attachment is shared with retained chatter; review this link.';
    END IF;
END;
$shared$;

-- Fingerprint rows retained in public tables, including masters and installed modules.
CREATE TEMP TABLE uat_reset_protect (
    table_name text PRIMARY KEY,
    keep_filter text NOT NULL,
    checksum_before text
) ON COMMIT DROP;

INSERT INTO uat_reset_protect (table_name, keep_filter)
SELECT cls.relname, COALESCE(mixed.filter, 'TRUE')
FROM pg_catalog.pg_class AS cls
JOIN pg_catalog.pg_namespace AS ns ON ns.oid = cls.relnamespace
LEFT JOIN (
    VALUES
        ('mail_message', 'id NOT IN (SELECT id FROM uat_reset_messages)'),
        ('mail_followers', 'id NOT IN (SELECT id FROM uat_reset_followers)'),
        ('mail_activity', 'id NOT IN (SELECT id FROM uat_reset_activity)'),
        ('ir_attachment', 'id NOT IN (SELECT id FROM uat_reset_attachments)'),
        ('mail_tracking_value', 'NOT EXISTS (SELECT 1 FROM uat_reset_messages AS x WHERE x.id = t.mail_message_id)'),
        ('mail_message_res_partner_rel', 'NOT EXISTS (SELECT 1 FROM uat_reset_messages AS x WHERE x.id = t.mail_message_id)'),
        ('mail_followers_mail_message_subtype_rel', 'NOT EXISTS (SELECT 1 FROM uat_reset_followers AS x WHERE x.id = t.mail_followers_id)'),
        ('message_attachment_rel', 'NOT EXISTS (SELECT 1 FROM uat_reset_messages AS x WHERE x.id = t.message_id) AND NOT EXISTS (SELECT 1 FROM uat_reset_attachments AS x WHERE x.id = t.attachment_id)'),
        ('ir_model_data', 'model NOT IN (SELECT model FROM uat_reset_models) AND NOT (model = ''ir.attachment'' AND res_id IN (SELECT id FROM uat_reset_attachments))')
) AS mixed(name, filter) ON mixed.name = cls.relname
WHERE ns.nspname = 'public' AND cls.relkind IN ('r', 'p') AND NOT cls.relispartition
  AND NOT EXISTS (SELECT 1 FROM uat_reset_targets WHERE table_name = cls.relname);

CREATE FUNCTION pg_temp.uat_reset_checksum(table_name text, keep_filter text)
RETURNS text LANGUAGE plpgsql AS $checksum$
DECLARE
    result text;
BEGIN
    EXECUTE format(
        'SELECT md5(COALESCE(string_agg(row_digest, '''' ORDER BY row_digest), '''')) '
        'FROM (SELECT md5(to_jsonb(t)::text) AS row_digest FROM public.%I AS t WHERE %s) AS rows',
        table_name, keep_filter
    ) INTO result;
    RETURN result;
END;
$checksum$;

UPDATE uat_reset_protect SET checksum_before = pg_temp.uat_reset_checksum(table_name, keep_filter);

\echo === SELECTIVE TRANSACTION RECORDS ===
DELETE FROM public.ir_model_data
WHERE model IN (SELECT model FROM uat_reset_models)
   OR (model = 'ir.attachment' AND res_id IN (SELECT id FROM uat_reset_attachments));
DELETE FROM public.mail_activity WHERE id IN (SELECT id FROM uat_reset_activity);
DELETE FROM public.mail_followers WHERE id IN (SELECT id FROM uat_reset_followers);
DELETE FROM public.mail_message WHERE id IN (SELECT id FROM uat_reset_messages);
DELETE FROM public.ir_attachment WHERE id IN (SELECT id FROM uat_reset_attachments);

\echo === TRANSACTION TABLE RESET CHECK ===
-- Break only the reciprocal MO-to-packing-line link before both sets are removed.
UPDATE public.mrp_production SET ya_packing_batch_line_id = NULL
WHERE ya_packing_batch_line_id IS NOT NULL;

SELECT format('DELETE FROM public.%I', table_name)
FROM uat_reset_targets ORDER BY seq
\gexec

SET CONSTRAINTS ALL IMMEDIATE;

DO $check$
DECLARE
    target record;
    populated boolean;
    changed text;
BEGIN
    FOR target IN SELECT table_name FROM uat_reset_targets ORDER BY seq LOOP
        EXECUTE format('SELECT EXISTS (SELECT 1 FROM public.%I)', target.table_name) INTO populated;
        IF populated THEN
            RAISE EXCEPTION 'Transaction table still populated: %', target.table_name;
        END IF;
    END LOOP;
    SELECT string_agg(table_name, ', ' ORDER BY table_name) INTO changed
    FROM uat_reset_protect
    WHERE checksum_before IS DISTINCT FROM pg_temp.uat_reset_checksum(table_name, keep_filter);
    IF changed IS NOT NULL THEN
        RAISE EXCEPTION 'Rows outside the reset scope changed: %', changed;
    END IF;
END;
$check$;

SELECT (SELECT count(*) FROM uat_reset_targets) AS emptied_transaction_tables,
       (SELECT count(*) FROM uat_reset_protect) AS checked_protected_tables,
       (SELECT count(*) FROM public.product_value) AS preserved_product_value_rows;

\if :uat02_apply
COMMIT;
SELECT (SELECT count(*) FROM public.stock_move) AS stock_moves,
       (SELECT count(*) FROM public.account_move) AS journal_moves;
\echo UAT02_PERMANENT_RESET_APPLIED
\else
ROLLBACK;

-- Evidence from outside the rehearsal transaction.
SELECT (SELECT count(*) FROM public.stock_move) AS stock_moves_after_rollback,
       (SELECT count(*) FROM public.account_move) AS journal_moves_after_rollback;
\echo UAT02_RESET_REHEARSAL_PASS_ROLLED_BACK
\endif
