"""Glue job: Silver -> Gold (tablas resumen listas para análisis en Athena).

Las tablas Gold son pequeñas, así que se reconstruyen completas en cada
ejecución (CREATE OR REPLACE). Iceberg conserva los snapshots anteriores,
lo que permite consultar versiones previas con time travel en Athena.

Argumentos:
  --SILVER_DB  base de datos Glue de Silver
  --GOLD_DB    base de datos Glue de Gold
"""

import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

import xm_transforms as T

CATALOG = "glue_catalog"


def write(df, table, log):
    n = df.count()
    log.info(f"{table}: {n} filas")
    df.writeTo(table).using("iceberg").tableProperty("format-version", "2").createOrReplace()


def main():
    args = getResolvedOptions(sys.argv, ["JOB_NAME", "SILVER_DB", "GOLD_DB"])
    sc = SparkContext.getOrCreate()
    glue = GlueContext(sc)
    spark = glue.spark_session
    job = Job(glue)
    job.init(args["JOB_NAME"], args)
    log = glue.get_logger()

    silver = f"{CATALOG}.{args['SILVER_DB']}"
    gold = f"{CATALOG}.{args['GOLD_DB']}"

    hourly = spark.table(f"{silver}.hourly").where("dq_flag = 'ok'").cache()
    daily = spark.table(f"{silver}.daily").where("dq_flag = 'ok'")
    if spark.catalog.tableExists(f"{silver}.dim_recursos"):
        dim = spark.table(f"{silver}.dim_recursos")
    else:
        log.warn("dim_recursos no existe aún; la generación por fuente quedará SIN_CLASIFICAR")
        dim = spark.createDataFrame([], "codigo_recurso string, fuente_energia string, tipo_generacion string")

    precio = T.gold_precio_bolsa_diario(hourly).cache()
    balance = T.gold_balance_diario(hourly, daily, precio).cache()
    gen_fuente = T.gold_generacion_diaria_fuente(hourly, dim).cache()
    mensual = T.gold_resumen_mensual(hourly, balance, gen_fuente)

    write(precio, f"{gold}.precio_bolsa_diario", log)
    write(balance, f"{gold}.balance_diario", log)
    write(gen_fuente, f"{gold}.generacion_diaria_fuente", log)
    write(mensual, f"{gold}.resumen_mensual", log)

    job.commit()


if __name__ == "__main__":
    main()
