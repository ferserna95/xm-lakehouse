"""Exporta las tablas Gold (dbt) a JSON para el tablero estático de GitHub Pages.

Uso:
    python analysis/export_dashboard_data.py --out site/data

Lo ejecuta a diario el workflow de dbt después de `dbt build`, con el rol OIDC de dbt
(solo lectura sobre Silver/Gold). También funciona en local con `aws login`.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import boto3

DBT_DB = "xm_lakehouse_dev_dbt"

QUERIES = {
    # Serie diaria: precio + energía + hidrología (una fila por día)
    "diario": f"""
        SELECT CAST(b.fecha AS varchar)                     AS fecha,
               ROUND(p.precio_ponderado_demanda_cop_kwh, 1) AS precio,
               ROUND(p.precio_min_cop_kwh, 1)               AS precio_min,
               ROUND(p.precio_max_cop_kwh, 1)               AS precio_max,
               ROUND(b.demanda_gwh, 2)                      AS demanda_gwh,
               ROUND(b.generacion_gwh, 2)                   AS generacion_gwh,
               ROUND(b.aportes_gwh, 2)                      AS aportes_gwh,
               ROUND(b.volumen_util_gwh, 1)                 AS embalse_gwh
        FROM {DBT_DB}.balance_diario b
        LEFT JOIN {DBT_DB}.precio_bolsa_diario p ON b.fecha = p.fecha
        ORDER BY b.fecha""",
    # Resumen mensual
    "mensual": f"""
        SELECT CAST(mes_inicio AS varchar)                AS mes,
               ROUND(precio_ponderado_demanda_cop_kwh, 1) AS precio,
               ROUND(demanda_gwh, 1)                      AS demanda_gwh,
               ROUND(aportes_gwh, 1)                      AS aportes_gwh,
               ROUND(volumen_util_fin_mes_gwh, 1)         AS embalse_gwh,
               ROUND(participacion_hidraulica_pct, 1)     AS hidraulica_pct,
               dias_con_dato
        FROM {DBT_DB}.resumen_mensual
        ORDER BY mes_inicio""",
    # Mezcla mensual de generación por fuente (eólica y otras menores en "OTROS")
    "mezcla": f"""
        SELECT CAST(date_trunc('month', fecha) AS varchar) AS mes,
               CASE WHEN fuente_energia IN ('AGUA', 'GAS', 'CARBON', 'RAD SOLAR')
                    THEN fuente_energia ELSE 'OTROS' END    AS fuente,
               ROUND(SUM(generacion_gwh), 2)               AS gwh
        FROM {DBT_DB}.generacion_diaria_fuente
        GROUP BY 1, 2
        ORDER BY 1, 2""",
    # Perfil horario del precio por año
    "perfil": f"""
        SELECT year(date_local)                AS anio,
               hour                            AS hora,
               ROUND(AVG(precio_cop_kwh), 1)   AS precio
        FROM {DBT_DB}.stg_precio_bolsa_horario
        GROUP BY 1, 2
        ORDER BY 1, 2""",
}


def run_query(client, sql: str, workgroup: str) -> list[dict]:
    qid = client.start_query_execution(QueryString=sql, WorkGroup=workgroup)["QueryExecutionId"]
    while True:
        status = client.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        if status["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(1)
    if status["State"] != "SUCCEEDED":
        raise RuntimeError(f"La consulta falló: {status.get('StateChangeReason')}")

    rows: list[list[str | None]] = []
    for page in client.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        for r in page["ResultSet"]["Rows"]:
            rows.append([c.get("VarCharValue") for c in r["Data"]])
    header, data = rows[0], rows[1:]
    return [dict(zip(header, (_typed(v) for v in r), strict=False)) for r in data]


def _typed(v: str | None):
    """Convierte números a float/int; deja fechas y textos como texto."""
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() and "." not in v else f


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="site/data")
    ap.add_argument("--workgroup", default="xm-lakehouse-dev")
    ap.add_argument("--region", default="us-east-1")
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    athena = boto3.client("athena", region_name=a.region)

    result: dict[str, list[dict]] = {}
    for name, sql in QUERIES.items():
        print(f"Consultando {name}...")
        result[name] = run_query(athena, sql, a.workgroup)

    diario = result["diario"]
    con_precio = [d for d in diario if d["precio"] is not None]
    result["meta"] = {
        "generado_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "primera_fecha": diario[0]["fecha"] if diario else None,
        "ultima_fecha": con_precio[-1]["fecha"] if con_precio else None,
        "fuente": "API pública de XM, tablas Gold construidas con dbt sobre Athena",
    }

    path = out / "tablero.json"
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Listo: {path} ({path.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
