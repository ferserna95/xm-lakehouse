"""Glue job: Bronze (JSON crudo) -> Silver (tablas Iceberg tipadas y deduplicadas).

Argumentos:
  --LAKE_BUCKET    bucket del lakehouse
  --START_DATE     YYYY-MM-DD | auto | all
  --END_DATE       YYYY-MM-DD | auto | all
  --LOOKBACK_DAYS  días a reprocesar cuando START/END = auto
  --SILVER_DB      base de datos Glue de Silver
"""

import sys

import boto3
from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext

import xm_transforms as T

CATALOG = "glue_catalog"

DDL = {
    "hourly": """
        CREATE TABLE IF NOT EXISTS {t} (
            metric_id   string    COMMENT 'Id de la métrica en la API de XM',
            entity      string    COMMENT 'Cruce: Sistema, Recurso, Agente...',
            code        string    COMMENT 'Código del elemento (Sistema o código de recurso)',
            date_local  date      COMMENT 'Fecha operativa en Colombia',
            hour        int       COMMENT 'Hora 0-23 (Hour01 de XM = 0)',
            ts_local    timestamp_ntz COMMENT 'Inicio del periodo, hora de Colombia',
            ts_utc      timestamp COMMENT 'Inicio del periodo en UTC',
            value       double,
            unit        string,
            ingested_at timestamp COMMENT 'Momento de la ingesta en Bronze',
            dq_flag     string    COMMENT 'ok | null_value | negative'
        )
        USING iceberg
        PARTITIONED BY (metric_id, months(date_local))
        TBLPROPERTIES ('format-version'='2', 'write.parquet.compression-codec'='zstd')
    """,
    "daily": """
        CREATE TABLE IF NOT EXISTS {t} (
            metric_id   string,
            entity      string,
            code        string,
            date_local  date,
            value       double,
            unit        string,
            ingested_at timestamp,
            dq_flag     string
        )
        USING iceberg
        PARTITIONED BY (metric_id, years(date_local))
        TBLPROPERTIES ('format-version'='2', 'write.parquet.compression-codec'='zstd')
    """,
}

MERGE_KEYS = {"hourly": T.HOURLY_KEYS, "daily": T.DAILY_KEYS}
TRANSFORMS = {"hourly": T.bronze_to_silver_hourly, "daily": T.bronze_to_silver_daily}


def merge_into(spark, df, table, keys):
    df.createOrReplaceTempView("src")
    on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
    spark.sql(
        f"""
        MERGE INTO {table} t
        USING src s
        ON {on}
        WHEN MATCHED AND s.ingested_at >= t.ingested_at THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )


def main():
    args = getResolvedOptions(
        sys.argv, ["JOB_NAME", "LAKE_BUCKET", "START_DATE", "END_DATE", "LOOKBACK_DAYS", "SILVER_DB"]
    )
    sc = SparkContext.getOrCreate()
    glue = GlueContext(sc)
    spark = glue.spark_session
    job = Job(glue)
    job.init(args["JOB_NAME"], args)
    log = glue.get_logger()

    bucket = args["LAKE_BUCKET"]
    db = f"{CATALOG}.{args['SILVER_DB']}"
    start, end = T.resolve_window(args["START_DATE"], args["END_DATE"], int(args["LOOKBACK_DAYS"]))
    log.info(f"Ventana Silver: {start} .. {end}")
    s3 = boto3.client("s3")

    for gran in ("hourly", "daily"):
        paths = T.list_bronze_files(s3, bucket, gran, start, end)
        log.info(f"{gran}: {len(paths)} archivos de Bronze")
        if not paths:
            continue
        table = f"{db}.{gran}"
        spark.sql(DDL[gran].format(t=table))
        df = TRANSFORMS[gran](T.read_bronze(spark, paths)).cache()
        n = df.count()
        bad = df.where("dq_flag != 'ok'").count()
        log.info(f"{gran}: {n} filas ({bad} con dq_flag != ok)")
        if n == 0:
            raise RuntimeError(f"Se leyeron {len(paths)} archivos {gran} pero no se obtuvo ninguna fila")
        merge_into(spark, df, table, MERGE_KEYS[gran])
        df.unpersist()

    # Maestro de recursos: se reemplaza con la foto más reciente.
    list_paths = T.list_bronze_files(s3, bucket, "lists", None, None)
    if list_paths:
        dim = T.bronze_to_dim_recursos(T.read_bronze(spark, list_paths))
        log.info(f"dim_recursos: {dim.count()} recursos")
        (dim.writeTo(f"{db}.dim_recursos").using("iceberg").tableProperty("format-version", "2").createOrReplace())

    job.commit()


if __name__ == "__main__":
    main()
