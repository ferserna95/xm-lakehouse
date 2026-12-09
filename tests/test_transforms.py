"""Pruebas de las transformaciones PySpark con Spark local (sin Glue ni Iceberg)."""

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import pytest

pyspark = pytest.importorskip("pyspark")
# PySpark convierte los timestamp al huso del proceso Python al hacer collect().
os.environ["TZ"] = "UTC"
time.tzset()
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "glue" / "lib"))

from pyspark.sql import SparkSession  # noqa: E402

import xm_transforms as T  # noqa: E402


@pytest.fixture(scope="session")
def spark():
    s = (
        SparkSession.builder.master("local[1]")
        .appName("xm-tests")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "1")
        .getOrCreate()
    )
    yield s
    s.stop()


def _hourly_doc(metric, day, values, entity="Sistema", code="Sistema", ingested="2024-01-02T10:00:00Z"):
    return {
        "metric_id": metric,
        "entity": entity,
        "granularity": "hourly",
        "unit": "x",
        "date": day,
        "ingested_at": ingested,
        "source_url": "u",
        "items": [
            {
                "Date": day,
                "HourlyEntities": [
                    {
                        "Id": entity,
                        "Values": {"code": code, **{f"Hour{h:02d}": v for h, v in enumerate(values, start=1)}},
                    }
                ],
            }
        ],
    }


def _daily_doc(metric, day, value):
    return {
        "metric_id": metric,
        "entity": "Sistema",
        "granularity": "daily",
        "unit": "kWh",
        "date": day,
        "ingested_at": "2024-01-02T10:00:00Z",
        "source_url": "u",
        "items": [{"Date": day, "DailyEntities": [{"Id": "Sistema", "Value": value}]}],  # formato real de XM
    }


def _write(tmp_path, docs, name):
    p = tmp_path / f"{name}.json"
    p.write_text("\n".join(json.dumps(d) for d in docs))
    return str(p)


def test_hourly_unpivot_and_timestamps(spark, tmp_path):
    vals = [str(100 + h) for h in range(24)]
    vals[5] = ""  # dato faltante
    path = _write(tmp_path, [_hourly_doc("PrecBolsNaci", "2024-01-01", vals)], "h")
    out = T.bronze_to_silver_hourly(T.read_bronze(spark, [path]))
    rows = {r["hour"]: r for r in out.collect()}
    assert len(rows) == 24
    assert rows[0]["value"] == 100.0
    assert str(rows[0]["ts_local"]) == "2024-01-01 00:00:00"
    assert str(rows[0]["ts_utc"]) == "2024-01-01 05:00:00"
    assert rows[23]["value"] == 123.0
    assert rows[5]["value"] is None and rows[5]["dq_flag"] == "null_value"


def test_hourly_dedup_keeps_latest_ingestion(spark, tmp_path):
    old = _hourly_doc("DemaReal", "2024-01-01", ["1"] * 24, ingested="2024-01-02T00:00:00Z")
    new = _hourly_doc("DemaReal", "2024-01-01", ["2"] * 24, ingested="2024-01-05T00:00:00Z")
    out = T.bronze_to_silver_hourly(T.read_bronze(spark, [_write(tmp_path, [old, new], "d")]))
    assert out.count() == 24
    assert {r["value"] for r in out.collect()} == {2.0}


def test_daily(spark, tmp_path):
    path = _write(tmp_path, [_daily_doc("AporEner", "2024-01-01", "250000000.5")], "dd")
    r = T.bronze_to_silver_daily(T.read_bronze(spark, [path])).collect()[0]
    assert r["value"] == 250000000.5 and r["date_local"] == date(2024, 1, 1)


def test_dim_recursos(spark, tmp_path):
    doc = {
        "metric_id": "ListadoRecursos",
        "entity": "Sistema",
        "granularity": "lists",
        "date": "2024-06-10",
        "ingested_at": "2024-06-10T10:00:00Z",
        "items": [
            {
                "ListEntities": [
                    {
                        "Values": {
                            "Code": "gvio",
                            "Name": "Guavio",
                            "Type": "HIDRAULICA",
                            "EnerSource": "AGUA",
                            "OperStartdate": "1992-01-01",
                        }
                    },
                    {"Values": {"Code": "TBST", "Name": "Termo X", "Type": "TERMICA", "EnerSource": "GAS"}},
                ]
            }
        ],
    }
    dim = T.bronze_to_dim_recursos(T.read_bronze(spark, [_write(tmp_path, [doc], "l")]))
    got = {r["codigo_recurso"]: r for r in dim.collect()}
    assert set(got) == {"GVIO", "TBST"}
    assert got["GVIO"]["fuente_energia"] == "AGUA"


def test_gold_tables(spark, tmp_path):
    docs = [
        _hourly_doc("PrecBolsNaci", "2024-01-01", [str(100 + h) for h in range(24)]),
        _hourly_doc("DemaReal", "2024-01-01", ["1000000"] * 24),
        _hourly_doc("Gene", "2024-01-01", ["1100000"] * 24),
        _hourly_doc("Gene", "2024-01-01", ["600000"] * 24, entity="Recurso", code="GVIO"),
        _hourly_doc("Gene", "2024-01-01", ["400000"] * 24, entity="Recurso", code="TBST"),
    ]
    hourly = T.bronze_to_silver_hourly(T.read_bronze(spark, [_write(tmp_path, docs, "g")]))
    daily = T.bronze_to_silver_daily(
        T.read_bronze(spark, [_write(tmp_path, [_daily_doc("AporEner", "2024-01-01", "200000000")], "gd")])
    )
    dim = spark.createDataFrame(
        [("GVIO", "AGUA", "HIDRAULICA"), ("TBST", "GAS", "TERMICA")],
        "codigo_recurso string, fuente_energia string, tipo_generacion string",
    )

    precio = T.gold_precio_bolsa_diario(hourly)
    p = precio.collect()[0]
    assert p["precio_promedio_cop_kwh"] == pytest.approx(111.5)
    assert p["precio_ponderado_demanda_cop_kwh"] == pytest.approx(111.5)  # demanda plana
    assert p["hora_precio_max"] == 23 and p["horas_con_dato"] == 24

    balance = T.gold_balance_diario(hourly, daily, precio)
    b = balance.collect()[0]
    assert b["demanda_gwh"] == pytest.approx(24.0)
    assert b["generacion_gwh"] == pytest.approx(26.4)
    assert b["aportes_gwh"] == pytest.approx(200.0)

    gen = T.gold_generacion_diaria_fuente(hourly, dim)
    agua = [r for r in gen.collect() if r["fuente_energia"] == "AGUA"][0]
    assert agua["participacion_pct"] == pytest.approx(60.0)

    m = T.gold_resumen_mensual(hourly, balance, gen).collect()[0]
    assert (m["anio"], m["mes_num"]) == (2024, 1)
    assert m["participacion_hidraulica_pct"] == pytest.approx(60.0)


class _FakePaginator:
    def __init__(self, keys):
        self.keys = keys

    def paginate(self, **kw):
        yield {"Contents": [{"Key": k} for k in self.keys if k.startswith(kw["Prefix"])]}


class _FakeS3:
    def __init__(self, keys):
        self.keys = keys

    def get_paginator(self, name):
        return _FakePaginator(self.keys)


def test_list_bronze_files_window_and_latest_snapshot():
    keys = [
        f"bronze/xm/granularity=hourly/metric_id=A/entity=Sistema/date=2024-01-0{d}/data.json" for d in range(1, 6)
    ] + [
        "bronze/xm/granularity=lists/metric_id=ListadoRecursos/entity=Sistema/date=2024-01-01/data.json",
        "bronze/xm/granularity=lists/metric_id=ListadoRecursos/entity=Sistema/date=2024-03-01/data.json",
    ]
    s3 = _FakeS3(keys)
    got = T.list_bronze_files(s3, "b", "hourly", date(2024, 1, 2), date(2024, 1, 4))
    assert len(got) == 3 and got[0].endswith("date=2024-01-02/data.json")
    assert len(T.list_bronze_files(s3, "b", "hourly", None, None)) == 5
    lists = T.list_bronze_files(s3, "b", "lists", None, None)
    assert lists == [
        "s3://b/bronze/xm/granularity=lists/metric_id=ListadoRecursos/entity=Sistema/date=2024-03-01/data.json"
    ]


def test_resolve_window():
    assert T.resolve_window("all", "all", 7) == (None, None)
    assert T.resolve_window("auto", "auto", 3, today=date(2024, 1, 10)) == (date(2024, 1, 7), date(2024, 1, 9))
    assert T.resolve_window("2024-01-01", "2024-01-31", 7) == (date(2024, 1, 1), date(2024, 1, 31))


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_real_xm_responses(spark):
    """Respuestas reales de la API de XM (1-nov-2024) guardadas tal como llegan a Bronze."""
    hourly = T.bronze_to_silver_hourly(
        T.read_bronze(spark, [str(FIXTURES / "xm_hourly_PrecBolsNaci_2024-11-01.json")])
    )
    assert hourly.count() == 24
    assert hourly.where("dq_flag = 'ok'").count() == 24

    daily = T.bronze_to_silver_daily(
        T.read_bronze(spark, [str(FIXTURES / "xm_daily_VoluUtilDiarEner_2024-11-01.json")])
    ).collect()
    assert len(daily) == 1
    assert daily[0]["value"] == pytest.approx(9606651500.0)
    assert daily[0]["code"] == "Sistema"
