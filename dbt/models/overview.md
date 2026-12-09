{% docs __overview__ %}
# XM Lakehouse: capa Gold en dbt

Documentación generada automáticamente de la capa **Gold** del lakehouse del mercado eléctrico colombiano, construido con datos públicos de [XM](https://www.xm.com.co).

**Repositorio:** [github.com/ferserna95/xm-lakehouse](https://github.com/ferserna95/xm-lakehouse)

## Flujo de datos

1. **Bronze:** una Lambda descarga a diario la API pública de XM a S3 (JSON sin transformar).
2. **Silver:** un job de AWS Glue (PySpark) limpia, tipa y deduplica las series en tablas Apache Iceberg (`xm_lakehouse_dev_silver`).
3. **Gold (este proyecto):** dbt construye en Athena las tablas resumen (`xm_lakehouse_dev_dbt`) y las valida con tests.

dbt se ejecuta todos los días a las 9:00 a. m. (hora de Colombia) desde GitHub Actions, con credenciales temporales (OIDC).

## Modelos

| Modelo | Qué contiene |
|---|---|
| `precio_bolsa_diario` | Precio de bolsa por día: promedio, ponderado por demanda, mínimo, máximo y hora pico |
| `balance_diario` | Demanda, generación, aportes hídricos, embalses y precio por día (GWh) |
| `generacion_diaria_fuente` | Generación por fuente (agua, gas, carbón, sol…) y su participación |
| `resumen_mensual` | Resumen del mercado por mes: la tabla principal del análisis |

## Calidad

19 tests de datos: claves únicas, rangos válidos, 24 horas por día, participación que suma 100 %, datos al día y una **validación cruzada** (`assert_migracion_igual_a_glue`) que comprueba que el resultado coincide con la implementación original en PySpark.

## Cómo explorar

- Pestaña **Project**, a la izquierda: modelos y tests por carpeta.
- **Botón azul abajo a la derecha:** grafo de linaje, desde Silver hasta cada tabla Gold.
{% enddocs %}
