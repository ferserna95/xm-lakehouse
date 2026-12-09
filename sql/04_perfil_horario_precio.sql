-- Perfil horario del precio de bolsa en los últimos 90 días (lee Silver)
SELECT
    hour                       AS hora,
    ROUND(AVG(value), 2)       AS precio_promedio_cop_kwh,
    ROUND(approx_percentile(value, 0.9), 2) AS p90_cop_kwh
FROM "{{silver}}"."hourly"
WHERE metric_id = 'PrecBolsNaci'
  AND entity = 'Sistema'
  AND date_local >= current_date - INTERVAL '90' DAY
  AND dq_flag = 'ok'
GROUP BY hour
ORDER BY hour;
