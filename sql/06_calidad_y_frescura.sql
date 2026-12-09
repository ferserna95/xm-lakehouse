-- Frescura y calidad de datos por métrica en Silver
SELECT
    metric_id,
    entity,
    MIN(date_local)                                   AS primera_fecha,
    MAX(date_local)                                   AS ultima_fecha,
    date_diff('day', MAX(date_local), current_date)   AS dias_de_rezago,
    COUNT(*)                                          AS filas,
    SUM(CASE WHEN dq_flag <> 'ok' THEN 1 ELSE 0 END)  AS filas_con_alerta,
    MAX(ingested_at)                                  AS ultima_ingesta
FROM "{{silver}}"."hourly"
GROUP BY metric_id, entity
ORDER BY metric_id, entity;
