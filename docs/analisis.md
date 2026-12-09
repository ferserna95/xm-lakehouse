# Análisis: hidrología y precio de la energía en Colombia (2024–2026)

Datos: API pública de XM procesada por este lakehouse (tablas Gold), de enero de 2024 a noviembre de 2026 (solo meses completos).
Las gráficas y tablas se regeneran con `python analysis/generate_charts.py`; los datos exactos de cada gráfica están en [`docs/data/`](data/).

## Resumen

| Año | Precio de bolsa promedio* | Aportes hídricos totales | Demanda total |
|---|---|---|---|
| 2024 | **684 COP/kWh** | 61.626 GWh | 82.181 GWh |
| 2025 | **248 COP/kWh** | 90.744 GWh | 83.296 GWh |
| 2026 (ene–nov) | **505 COP/kWh** | 60.665 GWh | 80.273 GWh |

\* Promedio de los precios mensuales ponderados por demanda.

En 2025 llegaron **47 % más aportes hídricos** que en 2024 y la demanda fue casi igual, pero el precio promedio fue **64 % menor**. En un sistema donde la mayor parte de la energía es hidráulica, el agua disponible pesa más en el precio que la cantidad de energía que se consume.

## 1. El precio sigue a la hidrología

![Precio, aportes y embalses](img/precio_hidrologia.png)

- **El Niño 2023-24 (ene–abr 2024):** los aportes cayeron a 2.200–4.000 GWh al mes y los embalses bajaron hasta **5.470 GWh en marzo**, el mínimo de la serie. El precio subió de 564 a **764 COP/kWh** en abril.
- **Octubre de 2024:** el máximo de la serie, **1.560 COP/kWh**, con aportes de solo 4.791 GWh.
- **2025, año húmedo:** los aportes alcanzaron **12.536 GWh en mayo** y los embalses superaron los 14.000 GWh. El precio tocó su mínimo en **junio de 2025: 113 COP/kWh**, es decir, casi 14 veces menos que en octubre de 2024.
- **Segundo semestre de 2026:** los aportes volvieron a caer (3.648 GWh en noviembre) y el precio subió hasta **948 COP/kWh en agosto**.

## 2. La variable que mejor acompaña al precio: cuánta generación es hidráulica

![Participación hidráulica vs precio](img/hidraulica_vs_precio.png)

Correlación de Pearson con el precio mensual (35 meses):

| Variable | r |
|---|---|
| Participación hidráulica en la generación | **−0,81** |
| Aportes hídricos del mes | −0,52 |
| Volumen útil de embalses al cierre del mes | −0,24 |
| Demanda del mes | 0,18 |

El nivel de los embalses por sí solo explica poco. En el segundo semestre de 2026 los embalses estuvieron entre 13.200 y 14.000 GWh, cerca de sus máximos, y aun así el precio osciló entre 586 y 948 COP/kWh, mientras la participación hidráulica bajaba del 66 % al 52 %.

Una hipótesis consistente con estos datos, que este análisis no demuestra, es que con aportes en descenso los generadores hidráulicos guardan agua y cubren más demanda con térmicas, que son más costosas. La correlación muestra asociación, no causalidad.

## 3. Cuando falta agua, entran el gas y el carbón; la solar crece sin pausa

![Mezcla de generación](img/mix_generacion.png)

- En **abril de 2024** la generación hidráulica cayó al **48,4 %**; el gas subió al **25,0 %** y el carbón al 14,3 %.
- En los meses húmedos de 2025 la hidráulica superó el **80 %** y el carbón bajó hasta el **1,2 %** (julio de 2025).
- La **solar** pasó del **3,3 %** de la generación (enero de 2024) al **8,2 %** (noviembre de 2026): se multiplicó por 2,5 en menos de tres años.
- La eólica aún es marginal (alrededor del 0,2 %) y aparece dentro de "Otros".

## 4. A qué hora es más cara la energía

![Perfil horario del precio](img/perfil_horario.png)

- En los tres años, la hora más cara es la **19 (19:00–20:00)**: 824 COP/kWh en 2024, 468 en 2025 y 754 en 2026. Coincide con el pico de consumo residencial, cuando la generación solar ya terminó.
- En 2024 y 2025 la hora más barata fue la madrugada (hora 3). En **2026 la hora más barata pasó a las 9:00–10:00** (405 COP/kWh). Es un cambio coherente con el crecimiento de la generación solar de día, aunque harían falta más datos para confirmarlo.
- La diferencia entre la hora más cara y la más barata fue de 1,5 veces en 2024, 2,5 en 2025 y 1,9 en 2026.

## Validación

El precio mensual calculado por el lakehouse coincide con las cifras publicadas por XM: **622,0 COP/kWh en marzo de 2024 y 763,7 en abril de 2024**, frente a 622,31 y 763,48 del balance mensual de XM citado por La República. Las diferencias se explican por el redondeo y la ponderación por demanda horaria.

## Limitaciones

- La mezcla por fuente usa la generación real por planta (`Gene/Recurso`) clasificada con el maestro `ListadoRecursos`. Las plantas pequeñas que no reportan por recurso pueden quedar subrepresentadas.
- Los precios son nominales (no están ajustados por inflación).
- La granularidad es mensual; un análisis diario u horario permitiría separar mejor los efectos.
- XM publica con unos 2 días de rezago y corrige datos recientes; el pipeline los vuelve a descargar durante 7 días para absorber esas correcciones.
