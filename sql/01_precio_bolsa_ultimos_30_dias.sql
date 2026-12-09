-- Precio de bolsa diario de los últimos 30 días con datos
SELECT
    fecha,
    ROUND(precio_promedio_cop_kwh, 2)          AS precio_promedio,
    ROUND(precio_ponderado_demanda_cop_kwh, 2) AS precio_ponderado,
    ROUND(precio_min_cop_kwh, 2)               AS precio_min,
    ROUND(precio_max_cop_kwh, 2)               AS precio_max,
    hora_precio_max
FROM "{{gold}}"."precio_bolsa_diario"
WHERE fecha >= (SELECT MAX(fecha) FROM "{{gold}}"."precio_bolsa_diario") - INTERVAL '29' DAY
ORDER BY fecha DESC;
