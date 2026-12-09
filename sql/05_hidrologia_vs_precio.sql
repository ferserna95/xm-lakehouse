-- Relación entre aportes hídricos y precio de bolsa (correlación mensual)
SELECT
    anio,
    ROUND(corr(aportes_gwh, precio_ponderado_demanda_cop_kwh), 3)     AS corr_aportes_precio,
    ROUND(corr(volumen_util_fin_mes_gwh, precio_ponderado_demanda_cop_kwh), 3) AS corr_embalse_precio,
    COUNT(*) AS meses
FROM "{{gold}}"."resumen_mensual"
GROUP BY anio
ORDER BY anio;
