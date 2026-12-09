"""Transformaciones PySpark del lakehouse XM.

Este módulo no depende de ``awsglue`` para poder probarse con PySpark local.
Los jobs de Glue lo reciben vía ``--extra-py-files``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, timedelta

from pyspark.sql import Column, DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

BRONZE_PREFIX = "bronze/xm"
GWH = 1_000_000.0  # kWh -> GWh

# --------------------------------------------------------------------------- #
# Esquema de Bronze
# --------------------------------------------------------------------------- #
# Formatos reales de la API de XM (verificados con respuestas de nov-2024):
#   horario:  {"Id": "Sistema", "Values": {"code": "Sistema", "Hour01": "...", ...}}
#   diario:   {"Id": "Sistema", "Value": "9606651500.00000"}            <- sin "Values"
#   listados: {"Id": "Sistema", "Values": {"Code": "2QBW", "Name": ..., "EnerSource": ...}}
# ``Values`` se lee como mapa string->string: absorbe columnas nuevas o
# faltantes sin romper el job.
_ENTITY = T.ArrayType(
    T.StructType(
        [
            T.StructField("Id", T.StringType()),
            T.StructField("Value", T.StringType()),
            T.StructField("Values", T.MapType(T.StringType(), T.StringType())),
        ]
    )
)

BRONZE_SCHEMA = T.StructType(
    [
        T.StructField("metric_id", T.StringType()),
        T.StructField("entity", T.StringType()),
        T.StructField("granularity", T.StringType()),
        T.StructField("unit", T.StringType()),
        T.StructField("date", T.StringType()),
        T.StructField("ingested_at", T.StringType()),
        T.StructField("source_url", T.StringType()),
        T.StructField(
            "items",
            T.ArrayType(
                T.StructType(
                    [
                        T.StructField("Date", T.StringType()),
                        T.StructField("HourlyEntities", _ENTITY),
                        T.StructField("DailyEntities", _ENTITY),
                        T.StructField("MonthlyEntities", _ENTITY),
                        T.StructField("ListEntities", _ENTITY),
                    ]
                )
            ),
        ),
    ]
)

_DATE_RE = re.compile(r"/date=(\d{4}-\d{2}-\d{2})/")


# --------------------------------------------------------------------------- #
# Selección de archivos de Bronze
# --------------------------------------------------------------------------- #
def resolve_window(
    start: str, end: str, lookback_days: int, today: date | None = None
) -> tuple[date | None, date | None]:
    """``auto`` = últimos N días hasta ayer; ``all`` = todo el histórico (None, None)."""
    if start == "all" or end == "all":
        return None, None
    if start == "auto" or end == "auto":
        today = today or date.today()
        end_d = today - timedelta(days=1)
        return end_d - timedelta(days=lookback_days - 1), end_d
    return date.fromisoformat(start), date.fromisoformat(end)


def list_bronze_files(
    s3_client,
    bucket: str,
    granularity: str,
    start: date | None,
    end: date | None,
) -> list[str]:
    """Lista objetos de Bronze cuya partición ``date=`` cae en la ventana.

    Para ``lists`` (maestros) devuelve sólo la foto más reciente de cada métrica.
    """
    prefix = f"{BRONZE_PREFIX}/granularity={granularity}/"
    paginator = s3_client.get_paginator("list_objects_v2")
    found: list[tuple[str, str]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            m = _DATE_RE.search(key)
            if not m or not key.endswith(".json"):
                continue
            found.append((m.group(1), key))

    if granularity == "lists":
        latest: dict[str, tuple[str, str]] = {}
        for d, key in found:
            series = key.split("/date=")[0]
            if series not in latest or d > latest[series][0]:
                latest[series] = (d, key)
        return sorted(f"s3://{bucket}/{key}" for _, key in latest.values())

    selected = []
    for d, key in found:
        day = date.fromisoformat(d)
        if (start is None or day >= start) and (end is None or day <= end):
            selected.append(f"s3://{bucket}/{key}")
    return sorted(selected)


def read_bronze(spark: SparkSession, paths: Iterable[str]) -> DataFrame:
    paths = list(paths)
    if not paths:
        return spark.createDataFrame([], BRONZE_SCHEMA)
    return (
        spark.read.schema(BRONZE_SCHEMA)
        .option("recursiveFileLookup", "true")  # evita inferir particiones del path
        .option("mode", "PERMISSIVE")
        .json(paths)
    )


# --------------------------------------------------------------------------- #
# Bronze -> Silver
# --------------------------------------------------------------------------- #
def _entities(df: DataFrame) -> DataFrame:
    """Una fila por entidad (Sistema, recurso, agente...) y fecha."""
    items = df.select(
        "metric_id",
        "entity",
        "unit",
        F.col("date").alias("file_date"),
        F.to_timestamp("ingested_at", "yyyy-MM-dd'T'HH:mm:ss'Z'").alias("ingested_at"),
        F.explode_outer("items").alias("item"),
    )
    ents = items.select(
        "*",
        F.explode_outer(
            F.coalesce(
                F.col("item.HourlyEntities"),
                F.col("item.DailyEntities"),
                F.col("item.MonthlyEntities"),
                F.col("item.ListEntities"),
            )
        ).alias("e"),
    )
    return ents.select(
        "metric_id",
        "entity",
        "unit",
        "ingested_at",
        F.to_date(F.substring(F.coalesce(F.col("item.Date"), F.col("file_date")), 1, 10)).alias("date_local"),
        F.col("e.Id").alias("entity_id"),
        _values_map(F.col("e")).alias("v"),
    ).where(F.col("v").isNotNull())


def _values_map(e: Column) -> Column:
    """Une ``Values`` (llaves en minúscula) y ``Value`` plano en un solo mapa."""
    nested = F.transform_keys(e["Values"], lambda k, v: F.lower(k))
    flat = F.create_map(F.lit("value"), e["Value"])
    return (
        F.when(e["Value"].isNull(), nested)
        .when(nested.isNull(), flat)
        .otherwise(F.map_concat(F.map_filter(nested, lambda k, v: k != "value"), flat))
    )


def _to_double(c: Column) -> Column:
    # XM usa punto decimal; se limpian espacios y cadenas vacías.
    cleaned = F.trim(c)
    return F.when((cleaned == "") | cleaned.isNull(), F.lit(None)).otherwise(cleaned.cast("double"))


def _dq_flag(value: Column) -> Column:
    return F.when(value.isNull(), "null_value").when(value < 0, "negative").otherwise("ok")


def _latest_per_key(df: DataFrame, keys: list[str]) -> DataFrame:
    w = Window.partitionBy(*keys).orderBy(F.col("ingested_at").desc_nulls_last())
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


HOURLY_KEYS = ["metric_id", "entity", "code", "ts_local"]
DAILY_KEYS = ["metric_id", "entity", "code", "date_local"]


def bronze_to_silver_hourly(df: DataFrame) -> DataFrame:
    """Despivota Hour01..Hour24 a filas con timestamp local (America/Bogota) y UTC.

    Hour01 corresponde al periodo 00:00-01:00, por eso ``hour = n - 1``.
    """
    ents = _entities(df)
    long = ents.select(
        "*",
        F.coalesce(F.col("v")["code"], F.col("entity_id")).alias("code"),
        F.explode(F.col("v")).alias("k", "raw_value"),
    ).where(F.col("k").rlike(r"^hour\d{2}$"))

    hour = (F.substring("k", 5, 2).cast("int") - 1).alias("hour")
    out = long.select(
        "metric_id",
        "entity",
        "code",
        "date_local",
        hour,
        _to_double(F.col("raw_value")).alias("value"),
        "unit",
        "ingested_at",
    ).where(F.col("hour").between(0, 23))

    # ts_local: hora de reloj en Colombia (sin zona). ts_utc: instante absoluto.
    local_str = F.format_string("%s %02d:00:00", F.col("date_local").cast("string"), F.col("hour"))
    out = out.withColumn("ts_local", F.to_timestamp_ntz(local_str))
    out = out.withColumn("ts_utc", F.to_utc_timestamp(F.to_timestamp(local_str), "America/Bogota"))
    out = out.withColumn("dq_flag", _dq_flag(F.col("value")))
    out = _latest_per_key(out, HOURLY_KEYS)
    return out.select(
        "metric_id",
        "entity",
        "code",
        "date_local",
        "hour",
        "ts_local",
        "ts_utc",
        "value",
        "unit",
        "ingested_at",
        "dq_flag",
    )


def bronze_to_silver_daily(df: DataFrame) -> DataFrame:
    ents = _entities(df)
    out = ents.select(
        "metric_id",
        "entity",
        F.coalesce(F.col("v")["code"], F.col("entity_id")).alias("code"),
        "date_local",
        _to_double(F.col("v")["value"]).alias("value"),
        "unit",
        "ingested_at",
    ).where(F.col("date_local").isNotNull())
    out = out.withColumn("dq_flag", _dq_flag(F.col("value")))
    return _latest_per_key(out, DAILY_KEYS)


def bronze_to_dim_recursos(df: DataFrame) -> DataFrame:
    """Maestro de recursos de generación a partir de ``ListadoRecursos``."""
    ents = _entities(df.where(F.col("metric_id") == "ListadoRecursos"))
    v = F.col("v")
    out = ents.select(
        F.upper(F.trim(v["code"])).alias("codigo_recurso"),
        F.trim(v["name"]).alias("nombre"),
        F.upper(F.trim(v["type"])).alias("tipo_generacion"),
        F.upper(F.trim(v["disp"])).alias("tipo_despacho"),
        F.upper(F.trim(v["rectype"])).alias("clasificacion"),
        F.upper(F.trim(v["companycode"])).alias("codigo_agente"),
        F.upper(F.trim(v["enersource"])).alias("fuente_energia"),
        F.to_date(F.substring(v["operstartdate"], 1, 10)).alias("fecha_inicio_operacion"),
        F.upper(F.trim(v["state"])).alias("estado"),
        F.col("date_local").alias("fecha_snapshot"),
        "ingested_at",
    ).where(F.col("codigo_recurso").isNotNull())
    return _latest_per_key(out, ["codigo_recurso"])


# --------------------------------------------------------------------------- #
# Silver -> Gold
# --------------------------------------------------------------------------- #
def _hourly_metric(hourly: DataFrame, metric_id: str, entity: str = "Sistema") -> DataFrame:
    return hourly.where((F.col("metric_id") == metric_id) & (F.col("entity") == entity))


def gold_precio_bolsa_diario(hourly: DataFrame) -> DataFrame:
    precio = _hourly_metric(hourly, "PrecBolsNaci").select(
        "ts_local", "date_local", "hour", F.col("value").alias("precio")
    )
    demanda = _hourly_metric(hourly, "DemaReal").select("ts_local", F.col("value").alias("demanda_kwh"))
    j = precio.join(demanda, "ts_local", "left")
    w_max = Window.partitionBy("date_local").orderBy(F.col("precio").desc_nulls_last(), "hour")
    hora_max = (
        j.withColumn("_rn", F.row_number().over(w_max))
        .where("_rn = 1")
        .select("date_local", F.col("hour").alias("hora_precio_max"))
    )
    agg = j.groupBy("date_local").agg(
        F.avg("precio").alias("precio_promedio_cop_kwh"),
        (
            F.sum(F.col("precio") * F.col("demanda_kwh"))
            / F.sum(F.when(F.col("precio").isNotNull(), F.col("demanda_kwh")))
        ).alias("precio_ponderado_demanda_cop_kwh"),
        F.min("precio").alias("precio_min_cop_kwh"),
        F.max("precio").alias("precio_max_cop_kwh"),
        F.stddev_samp("precio").alias("precio_desv_cop_kwh"),
        F.count("precio").alias("horas_con_dato"),
    )
    return agg.join(hora_max, "date_local", "left").withColumnRenamed("date_local", "fecha").orderBy("fecha")


def gold_balance_diario(hourly: DataFrame, daily: DataFrame, precio_diario: DataFrame) -> DataFrame:
    def daily_hourly_sum(metric_id: str, alias: str) -> DataFrame:
        return _hourly_metric(hourly, metric_id).groupBy("date_local").agg((F.sum("value") / GWH).alias(alias))

    def daily_value(metric_id: str, alias: str) -> DataFrame:
        return (
            daily.where((F.col("metric_id") == metric_id) & (F.col("entity") == "Sistema"))
            .groupBy("date_local")
            .agg((F.sum("value") / GWH).alias(alias))
        )

    out = (
        daily_hourly_sum("DemaReal", "demanda_gwh")
        .join(daily_hourly_sum("Gene", "generacion_gwh"), "date_local", "full")
        .join(daily_value("AporEner", "aportes_gwh"), "date_local", "full")
        .join(daily_value("VoluUtilDiarEner", "volumen_util_gwh"), "date_local", "full")
        .withColumnRenamed("date_local", "fecha")
        .join(
            precio_diario.select("fecha", "precio_promedio_cop_kwh", "precio_ponderado_demanda_cop_kwh"),
            "fecha",
            "left",
        )
    )
    return out.withColumn("generacion_menos_demanda_gwh", F.col("generacion_gwh") - F.col("demanda_gwh")).orderBy(
        "fecha"
    )


def gold_generacion_diaria_fuente(hourly: DataFrame, dim_recursos: DataFrame) -> DataFrame:
    gene = _hourly_metric(hourly, "Gene", "Recurso").select(
        "date_local", F.upper(F.trim("code")).alias("codigo_recurso"), "value"
    )
    dim = dim_recursos.select("codigo_recurso", "fuente_energia", "tipo_generacion")
    j = gene.join(dim, "codigo_recurso", "left").fillna(
        {"fuente_energia": "SIN_CLASIFICAR", "tipo_generacion": "SIN_CLASIFICAR"}
    )
    agg = j.groupBy("date_local", "fuente_energia", "tipo_generacion").agg(
        (F.sum("value") / GWH).alias("generacion_gwh"),
        F.countDistinct("codigo_recurso").alias("recursos_activos"),
    )
    w = Window.partitionBy("date_local")
    return (
        agg.withColumn("participacion_pct", F.round(100 * F.col("generacion_gwh") / F.sum("generacion_gwh").over(w), 3))
        .withColumnRenamed("date_local", "fecha")
        .orderBy("fecha", F.desc("generacion_gwh"))
    )


def gold_resumen_mensual(hourly: DataFrame, balance: DataFrame, gen_fuente: DataFrame) -> DataFrame:
    precio = _hourly_metric(hourly, "PrecBolsNaci").select("ts_local", "date_local", F.col("value").alias("precio"))
    demanda = _hourly_metric(hourly, "DemaReal").select("ts_local", F.col("value").alias("demanda_kwh"))
    ph = precio.join(demanda, "ts_local", "left").withColumn("mes", F.trunc("date_local", "month"))
    precio_mes = ph.groupBy("mes").agg(
        F.avg("precio").alias("precio_promedio_cop_kwh"),
        (
            F.sum(F.col("precio") * F.col("demanda_kwh"))
            / F.sum(F.when(F.col("precio").isNotNull(), F.col("demanda_kwh")))
        ).alias("precio_ponderado_demanda_cop_kwh"),
        F.max("precio").alias("precio_max_cop_kwh"),
    )

    b = balance.withColumn("mes", F.trunc("fecha", "month"))
    w_last = Window.partitionBy("mes").orderBy(F.desc("fecha"))
    vol_fin = (
        b.where(F.col("volumen_util_gwh").isNotNull())
        .withColumn("_rn", F.row_number().over(w_last))
        .where("_rn = 1")
        .select("mes", F.col("volumen_util_gwh").alias("volumen_util_fin_mes_gwh"))
    )
    bal_mes = b.groupBy("mes").agg(
        F.sum("demanda_gwh").alias("demanda_gwh"),
        F.sum("generacion_gwh").alias("generacion_gwh"),
        F.sum("aportes_gwh").alias("aportes_gwh"),
        F.countDistinct("fecha").alias("dias_con_dato"),
    )

    g = gen_fuente.withColumn("mes", F.trunc("fecha", "month"))
    hidro = g.groupBy("mes").agg(
        (
            100
            * F.sum(F.when(F.col("fuente_energia") == "AGUA", F.col("generacion_gwh")).otherwise(0))
            / F.sum("generacion_gwh")
        ).alias("participacion_hidraulica_pct")
    )

    out = (
        bal_mes.join(precio_mes, "mes", "full")
        .join(vol_fin, "mes", "left")
        .join(hidro, "mes", "left")
        .withColumn("anio", F.year("mes"))
        .withColumn("mes_num", F.month("mes"))
    )
    return out.select(
        "anio",
        "mes_num",
        F.col("mes").alias("mes_inicio"),
        "precio_promedio_cop_kwh",
        "precio_ponderado_demanda_cop_kwh",
        "precio_max_cop_kwh",
        "demanda_gwh",
        "generacion_gwh",
        "aportes_gwh",
        "volumen_util_fin_mes_gwh",
        "participacion_hidraulica_pct",
        "dias_con_dato",
    ).orderBy("mes_inicio")
