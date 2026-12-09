"""Genera las gráficas y tablas del análisis a partir de las tablas Gold/Silver en Athena.

Uso (desde la raíz del repositorio, con `aws configure` hecho):

    python analysis/generate_charts.py

Salidas:
    docs/data/*.csv   tablas con los datos exactos de cada gráfica (vista tabular)
    docs/img/*.png    gráficas que se muestran en el README y en docs/analisis.md
"""

from __future__ import annotations

import argparse
import csv
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import boto3
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# --------------------------------------------------------------------------- #
# Estilo: paleta categórica validada (orden fijo, nunca cíclico) y tintas de texto
# --------------------------------------------------------------------------- #
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"
SURFACE = "#ffffff"
SHADE = "#f2f2f2"

FUENTES = [  # el orden fija el color de cada fuente en todas las gráficas
    ("AGUA", "Hidráulica"),
    ("GAS", "Gas"),
    ("CARBON", "Carbón"),
    ("RAD SOLAR", "Solar"),
    ("OTROS", "Otros"),  # eólica (~0,2 %), biomasa, combustibles líquidos...
]

plt.rcParams.update(
    {
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "axes.edgecolor": GRID,
        "axes.labelcolor": TEXT_2,
        "axes.titlecolor": TEXT,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "xtick.color": TEXT_2,
        "ytick.color": TEXT_2,
        "xtick.major.size": 0,
        "ytick.major.size": 0,
        "font.family": "DejaVu Sans",  # incluida en matplotlib: mismo resultado en cualquier PC
        "font.size": 10,
        "legend.frameon": False,
        "legend.labelcolor": TEXT,
        "savefig.dpi": 160,
        "savefig.bbox": "tight",
    }
)

thousands = FuncFormatter(lambda v, _: f"{v:,.0f}".replace(",", "."))
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def mes_txt(d: date) -> str:
    return f"{MESES[d.month - 1]} {d.year}"


# --------------------------------------------------------------------------- #
# Athena
# --------------------------------------------------------------------------- #
def run_query(client, sql: str, workgroup: str) -> list[dict]:
    qid = client.start_query_execution(QueryString=sql, WorkGroup=workgroup)["QueryExecutionId"]
    while True:
        state = client.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        if state["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(1)
    if state["State"] != "SUCCEEDED":
        raise RuntimeError(f"La consulta falló: {state.get('StateChangeReason')}\n{sql}")

    rows: list[list[str]] = []
    for page in client.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        for r in page["ResultSet"]["Rows"]:
            rows.append([c.get("VarCharValue") for c in r["Data"]])
    header, data = rows[0], rows[1:]
    return [dict(zip(header, r, strict=False)) for r in data]


def save_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def num(v) -> float | None:
    return None if v in (None, "") else float(v)


def month(v: str) -> date:
    return date.fromisoformat(v[:10])


# --------------------------------------------------------------------------- #
# Gráficas
# --------------------------------------------------------------------------- #
def shade_el_nino(ax) -> None:
    ax.axvspan(date(2024, 1, 1), date(2024, 5, 1), color=SHADE, zorder=0, lw=0)


def style_time_axis(ax) -> None:
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 7]))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: mes_txt(mdates.num2date(v).date())))


def chart_precio_hidrologia(mensual: list[dict], out: Path) -> None:
    """Tres paneles con el mismo eje de tiempo (nunca doble eje Y)."""
    x = [month(r["mes_inicio"]) for r in mensual]
    precio = [num(r["precio_ponderado_demanda_cop_kwh"]) for r in mensual]
    aportes = [num(r["aportes_gwh"]) for r in mensual]
    embalse = [num(r["volumen_util_fin_mes_gwh"]) for r in mensual]

    fig, axes = plt.subplots(3, 1, figsize=(10, 8.4), sharex=True, gridspec_kw={"hspace": 0.38})
    color = SERIES[0]

    ax = axes[0]
    shade_el_nino(ax)
    ax.plot(x, precio, color=color, lw=2, marker="o", ms=3.5)
    ax.set_title("Precio de bolsa (ponderado por demanda), COP/kWh", pad=14)
    ax.set_ylim(0, max(v for v in precio if v) * 1.18)
    ax.yaxis.set_major_formatter(thousands)
    i_max = max(range(len(precio)), key=lambda i: precio[i] or 0)
    i_min = min(range(len(precio)), key=lambda i: precio[i] or 1e9)
    # Máximo: a la derecha del punto. Mínimo: encima, en el hueco que deja el valle.
    for i, offset, ha, va in ((i_max, (8, 0), "left", "center"), (i_min, (0, 12), "center", "bottom")):
        ax.annotate(
            f"{mes_txt(x[i])}: " + f"{precio[i]:,.0f}".replace(",", "."),
            (x[i], precio[i]),
            xytext=offset,
            textcoords="offset points",
            ha=ha,
            va=va,
            color=TEXT,
            fontsize=9,
        )
    ax.text(date(2024, 1, 8), 25, "El Niño\n2023-24", color=TEXT_2, fontsize=8.5, va="bottom")

    ax = axes[1]
    shade_el_nino(ax)
    ax.bar(x, aportes, width=22, color=color, edgecolor=SURFACE, linewidth=1)
    ax.set_title("Aportes hídricos del mes, GWh")
    ax.yaxis.set_major_formatter(thousands)

    ax = axes[2]
    shade_el_nino(ax)
    ax.plot(x, embalse, color=color, lw=2, marker="o", ms=3.5)
    ax.set_title("Volumen útil de embalses al cierre del mes, GWh")
    ax.yaxis.set_major_formatter(thousands)
    style_time_axis(ax)

    fig.text(
        0.01,
        0.005,
        "Fuente: API pública de XM, tablas Gold del lakehouse. Solo meses completos.",
        color=TEXT_2,
        fontsize=8,
    )
    fig.savefig(out)
    plt.close(fig)


def pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys, strict=True))
    vx = sum((a - mx) ** 2 for a in xs) ** 0.5
    vy = sum((b - my) ** 2 for b in ys) ** 0.5
    return cov / (vx * vy)


def chart_hidraulica_vs_precio(mensual: list[dict], out: Path) -> None:
    fig, ax = plt.subplots(figsize=(8, 5.2))
    ax.grid(axis="both")
    all_x = [num(r["participacion_hidraulica_pct"]) for r in mensual]
    all_y = [num(r["precio_ponderado_demanda_cop_kwh"]) for r in mensual]
    r = pearson(all_x, all_y)
    years = sorted({r["anio"] for r in mensual})
    for i, y in enumerate(years[:3]):  # máximo 3 series en dispersión (paleta validada all-pairs)
        pts = [row for row in mensual if row["anio"] == y]
        xs = [num(row["participacion_hidraulica_pct"]) for row in pts]
        ys = [num(row["precio_ponderado_demanda_cop_kwh"]) for row in pts]
        ax.scatter(xs, ys, s=64, color=SERIES[i], edgecolor=SURFACE, linewidth=2, label=y, zorder=3)
    ax.set_title(f"Más generación hidráulica, menor precio de bolsa (r = {r:.2f})".replace(".", ","))
    ax.set_xlabel("Participación hidráulica en la generación del mes (%)")
    ax.set_ylabel("Precio de bolsa (COP/kWh)")
    ax.yaxis.set_major_formatter(thousands)
    ax.legend(loc="upper right")
    fig.text(
        0.01,
        -0.02,
        "Cada punto es un mes completo. r = correlación de Pearson (asociación, no causalidad). "
        "Fuente: API pública de XM.",
        color=TEXT_2,
        fontsize=8,
    )
    fig.savefig(out)
    plt.close(fig)


def chart_mix(mix: list[dict], complete_months: set[date], out: Path) -> None:
    by_month: dict[date, dict[str, float]] = defaultdict(dict)
    for r in mix:
        m = month(r["mes"])
        if m in complete_months:
            by_month[m][r["fuente"]] = num(r["gwh"]) or 0.0
    months = sorted(by_month)
    totals = [sum(by_month[m].values()) for m in months]

    fig, ax = plt.subplots(figsize=(10, 5.2))
    bottom = [0.0] * len(months)
    for i, (code, label) in enumerate(FUENTES):
        share = [100 * by_month[m].get(code, 0.0) / t if t else 0 for m, t in zip(months, totals, strict=True)]
        ax.bar(months, share, bottom=bottom, width=24, color=SERIES[i], edgecolor=SURFACE, linewidth=1.5, label=label)
        bottom = [b + s for b, s in zip(bottom, share, strict=True)]
    ax.set_ylim(0, 100)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f} %"))
    ax.set_title("Participación de cada fuente en la generación mensual")
    style_time_axis(ax)
    ax.legend(ncol=5, loc="upper left", bbox_to_anchor=(0, -0.08))
    fig.text(
        0.01,
        -0.08,
        "Generación real por planta (Gene/Recurso) clasificada con el maestro ListadoRecursos. "
        "Otros incluye eólica, biomasa y combustibles líquidos. Fuente: API pública de XM.",
        color=TEXT_2,
        fontsize=8,
    )
    fig.savefig(out)
    plt.close(fig)


def chart_perfil_horario(perfil: list[dict], out: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 5))
    years = sorted({r["anio"] for r in perfil})
    ends = []
    for i, y in enumerate(years[:3]):
        pts = sorted((int(r["hora"]), num(r["precio"])) for r in perfil if r["anio"] == y)
        hs, ps = zip(*pts, strict=True)
        ax.plot(hs, ps, color=SERIES[i], lw=2, label=y)
        ends.append([ps[-1], y, hs[-1]])
    # Etiquetas al final de cada línea, separadas para que no se superpongan
    lo, hi = ax.get_ylim()
    gap = (hi - lo) * 0.06
    ends.sort()
    for k in range(1, len(ends)):
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + gap)
    for yv, y, hx in ends:
        ax.text(hx + 0.3, yv, y, va="center", color=TEXT)
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlim(0, 24.5)
    ax.set_xlabel("Hora del día (0 = 00:00–01:00, hora de Colombia)")
    ax.set_title("Precio de bolsa promedio por hora del día, COP/kWh")
    ax.yaxis.set_major_formatter(thousands)
    ax.legend(loc="upper left")
    fig.text(
        0.01,
        -0.03,
        "Promedio de cada año (2026 hasta la última fecha cargada). Fuente: API pública de XM.",
        color=TEXT_2,
        fontsize=8,
    )
    fig.savefig(out)
    plt.close(fig)


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--workgroup", default="xm-lakehouse-dev")
    p.add_argument("--gold", default="xm_lakehouse_dev_gold")
    p.add_argument("--silver", default="xm_lakehouse_dev_silver")
    p.add_argument("--region", default="us-east-1")
    a = p.parse_args()

    athena = boto3.client("athena", region_name=a.region)
    data_dir, img_dir = ROOT / "docs" / "data", ROOT / "docs" / "img"
    img_dir.mkdir(parents=True, exist_ok=True)

    print("Consultando resumen mensual...")
    mensual = run_query(
        athena,
        f"""SELECT CAST(anio AS varchar) AS anio, mes_num, CAST(mes_inicio AS varchar) AS mes_inicio,
                   ROUND(precio_ponderado_demanda_cop_kwh, 1) AS precio_ponderado_demanda_cop_kwh,
                   ROUND(demanda_gwh, 1) AS demanda_gwh, ROUND(aportes_gwh, 1) AS aportes_gwh,
                   ROUND(volumen_util_fin_mes_gwh, 1) AS volumen_util_fin_mes_gwh,
                   ROUND(participacion_hidraulica_pct, 1) AS participacion_hidraulica_pct, dias_con_dato
            FROM {a.gold}.resumen_mensual
            WHERE dias_con_dato >= 28
            ORDER BY mes_inicio""",
        a.workgroup,
    )
    save_csv(mensual, data_dir / "resumen_mensual.csv")
    complete = {month(r["mes_inicio"]) for r in mensual}

    print("Consultando mezcla de generación...")
    mix = run_query(
        athena,
        f"""SELECT CAST(date_trunc('month', fecha) AS varchar) AS mes,
                   CASE WHEN fuente_energia IN ('AGUA','GAS','CARBON','RAD SOLAR')
                        THEN fuente_energia ELSE 'OTROS' END AS fuente,
                   ROUND(SUM(generacion_gwh), 2) AS gwh
            FROM {a.gold}.generacion_diaria_fuente
            GROUP BY 1, 2 ORDER BY 1, 2""",
        a.workgroup,
    )
    save_csv([r for r in mix if month(r["mes"]) in complete], data_dir / "generacion_mensual_fuente.csv")

    print("Consultando perfil horario...")
    perfil = run_query(
        athena,
        f"""SELECT CAST(year(date_local) AS varchar) AS anio, hour AS hora, ROUND(AVG(value), 1) AS precio
            FROM {a.silver}.hourly
            WHERE metric_id = 'PrecBolsNaci' AND entity = 'Sistema' AND dq_flag = 'ok'
            GROUP BY 1, 2 ORDER BY 1, 2""",
        a.workgroup,
    )
    save_csv(perfil, data_dir / "perfil_horario_precio.csv")

    print("Dibujando gráficas...")
    chart_precio_hidrologia(mensual, img_dir / "precio_hidrologia.png")
    chart_hidraulica_vs_precio(mensual, img_dir / "hidraulica_vs_precio.png")
    chart_mix(mix, complete, img_dir / "mix_generacion.png")
    chart_perfil_horario(perfil, img_dir / "perfil_horario.png")
    print(f"Listo: {img_dir} y {data_dir}")


if __name__ == "__main__":
    main()
