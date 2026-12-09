-- Participación de cada fuente de energía en la generación, por mes
SELECT
    date_trunc('month', fecha)                       AS mes,
    fuente_energia,
    ROUND(SUM(generacion_gwh), 1)                    AS generacion_gwh,
    ROUND(100 * SUM(generacion_gwh)
          / SUM(SUM(generacion_gwh)) OVER (PARTITION BY date_trunc('month', fecha)), 2) AS participacion_pct
FROM "{{gold}}"."generacion_diaria_fuente"
GROUP BY 1, 2
ORDER BY mes DESC, generacion_gwh DESC;
