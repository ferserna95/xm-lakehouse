-- Resumen mensual del mercado: precio, demanda, generación e hidrología
SELECT
    anio,
    mes_num,
    ROUND(precio_ponderado_demanda_cop_kwh, 1) AS precio_ponderado_cop_kwh,
    ROUND(demanda_gwh, 1)                      AS demanda_gwh,
    ROUND(generacion_gwh, 1)                   AS generacion_gwh,
    ROUND(aportes_gwh, 1)                      AS aportes_gwh,
    ROUND(volumen_util_fin_mes_gwh, 1)         AS volumen_util_fin_mes_gwh,
    ROUND(participacion_hidraulica_pct, 1)     AS participacion_hidraulica_pct,
    dias_con_dato
FROM "{{gold}}"."resumen_mensual"
ORDER BY anio DESC, mes_num DESC;
