-- Historial de versiones (snapshots) de una tabla Iceberg.
-- Para consultar una versión anterior:
--   SELECT * FROM "{{gold}}"."resumen_mensual" FOR TIMESTAMP AS OF (current_timestamp - INTERVAL '1' DAY);
SELECT made_current_at, snapshot_id, parent_id, is_current_ancestor
FROM "{{gold}}"."resumen_mensual$history"
ORDER BY made_current_at DESC;
