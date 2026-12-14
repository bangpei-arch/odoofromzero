\set ON_ERROR_STOP on
\pset pager off
\pset format csv

BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;

DO $guard$
BEGIN
    IF current_database() <> 'uat-02' THEN
        RAISE EXCEPTION 'Audit only supports the uat-02 clone, got %', current_database();
    END IF;
END;
$guard$;

\echo === DATABASE ===
SELECT current_database() AS database_name,
       current_setting('transaction_read_only') AS transaction_read_only;

\echo === PRODUCT VALUE BY ORIGIN ===
SELECT count(*) FILTER (WHERE move_id IS NOT NULL) AS linked_to_stock_move,
       count(*) FILTER (WHERE move_id IS NULL AND lot_id IS NOT NULL) AS linked_to_lot_only,
       count(*) FILTER (WHERE move_id IS NULL AND lot_id IS NULL AND product_id IS NOT NULL)
           AS linked_to_product_only,
       count(*) FILTER (WHERE move_id IS NULL AND lot_id IS NULL AND product_id IS NULL)
           AS without_reference
FROM public.product_value;

\echo === STOCK QUANT ROWS ===
SELECT count(*) AS total_rows,
       count(*) FILTER (WHERE quantity <> 0) AS rows_with_physical_stock,
       count(*) FILTER (WHERE reserved_quantity <> 0) AS rows_with_reservations
FROM public.stock_quant;

\echo === ACCOUNTING MOVES BY TYPE AND STATE ===
SELECT move.move_type, move.state,
       EXISTS (SELECT 1 FROM public.res_company AS company
               WHERE company.account_opening_move_id = move.id) AS is_opening_move,
       count(*) AS row_count
FROM public.account_move AS move
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

\echo === ATTACHMENTS AND CHATTER BY LINKED MODEL ===
SELECT 'attachment' AS record_type, COALESCE(res_model, '') AS linked_model,
       count(*) AS row_count,
       count(*) FILTER (WHERE COALESCE(res_id, 0) <> 0) AS with_record_link
FROM public.ir_attachment
GROUP BY 2
UNION ALL
SELECT 'mail_message', COALESCE(model, ''), count(*),
       count(*) FILTER (WHERE COALESCE(res_id, 0) <> 0)
FROM public.mail_message
GROUP BY 2
UNION ALL
SELECT 'mail_follower', COALESCE(res_model, ''), count(*),
       count(*) FILTER (WHERE COALESCE(res_id, 0) <> 0)
FROM public.mail_followers
GROUP BY 2
ORDER BY 1, 2;

\echo === EXTERNAL IDS BY LINKED MODEL ===
SELECT model, count(*) AS row_count
FROM public.ir_model_data
GROUP BY model
ORDER BY model;

ROLLBACK;
\echo UAT02_MIXED_DATA_AUDIT_READONLY_COMPLETE
