"""Ingesta de la API pública de XM hacia la capa Bronze.

Se ejecuta de dos formas:

* AWS Lambda (handler ``lambda_handler``), invocada a diario por Step Functions.
* CLI local para cargas históricas (backfill)::

    python src/ingestion/xm_ingest.py --start 2024-01-01 --end 2024-12-31 \
        --sink s3://MI-BUCKET
    python src/ingestion/xm_ingest.py --start 2024-11-01 --end 2024-11-03 \
        --sink ./data   # escribe en disco, útil para probar sin AWS

Diseño de Bronze: un objeto JSON por (granularidad, métrica, entidad, fecha).
La respuesta de XM se guarda sin transformar dentro de un sobre con metadatos.
Volver a ingerir una fecha sobreescribe el mismo objeto, por lo que la
ingesta es idempotente y absorbe las reliquidaciones que publica XM.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

LOG = logging.getLogger("xm_ingest")
LOG.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

API_BASE_URL = os.environ.get("XM_API_BASE_URL", "https://servapibi.xm.com.co")
MAX_DAYS_PER_CALL = 30  # límite documentado por XM para series horarias y diarias
BOGOTA_TZ = timezone(timedelta(hours=-5))  # Colombia no usa horario de verano
BRONZE_PREFIX = "bronze/xm"
USER_AGENT = "xm-lakehouse/1.0 (+https://github.com)"


def build_ssl_context() -> ssl.SSLContext:
    """Contexto TLS con verificación de certificados SIEMPRE activa.

    Orden de preferencia:
    1. ``XM_CA_BUNDLE``: archivo PEM explícito (p. ej. cadena intermedia de XM o CA corporativa).
    2. ``truststore``: usa el almacén de certificados del sistema operativo (Windows/macOS),
       que completa cadenas intermedias y reconoce CAs de antivirus o proxies corporativos.
    3. ``certifi`` o el almacén por defecto de Python.
    """
    bundle = os.environ.get("XM_CA_BUNDLE")
    if bundle:
        return ssl.create_default_context(cafile=bundle)
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


# --------------------------------------------------------------------------- #
# Configuración
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MetricSpec:
    metric_id: str
    entity: str
    granularity: str  # hourly | daily | monthly | lists
    unit: str | None = None
    description: str = ""

    @property
    def endpoint(self) -> str:
        return f"{API_BASE_URL}/{self.granularity}"


def default_config_path() -> Path:
    env = os.environ.get("METRICS_CONFIG")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent
    bundled = here / "metrics.json"  # así lo empaqueta Terraform en la Lambda
    if bundled.exists():
        return bundled
    return here.parents[1] / "config" / "metrics.json"


def load_metrics(path: Path | None = None) -> list[MetricSpec]:
    raw = json.loads(Path(path or default_config_path()).read_text(encoding="utf-8"))
    specs = []
    for m in raw["metrics"]:
        specs.append(
            MetricSpec(
                metric_id=m["metric_id"],
                entity=m["entity"],
                granularity=m["granularity"],
                unit=m.get("unit"),
                description=m.get("description", ""),
            )
        )
    return specs


# --------------------------------------------------------------------------- #
# Fechas
# --------------------------------------------------------------------------- #
def today_bogota() -> date:
    return datetime.now(BOGOTA_TZ).date()


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def date_chunks(start: date, end: date, max_days: int = MAX_DAYS_PER_CALL) -> Iterator[tuple[date, date]]:
    """Divide [start, end] (inclusivo) en ventanas de máximo ``max_days`` días."""
    if end < start:
        raise ValueError(f"end_date {end} es anterior a start_date {start}")
    cursor = start
    while cursor <= end:
        chunk_end = min(cursor + timedelta(days=max_days - 1), end)
        yield cursor, chunk_end
        cursor = chunk_end + timedelta(days=1)


def resolve_window(event: dict) -> tuple[date, date]:
    """Ventana de ingesta: explícita en el evento o los últimos N días hasta ayer."""
    if event.get("start_date") and event.get("end_date"):
        return parse_date(event["start_date"]), parse_date(event["end_date"])
    lookback = int(event.get("lookback_days") or os.environ.get("LOOKBACK_DAYS", "7"))
    end = today_bogota() - timedelta(days=1)
    return end - timedelta(days=lookback - 1), end


# --------------------------------------------------------------------------- #
# Cliente HTTP
# --------------------------------------------------------------------------- #
HttpPost = Callable[[str, dict], dict]


def http_post_json(url: str, body: dict, timeout: int = 90, attempts: int = 4) -> dict:
    """POST JSON con reintentos y backoff exponencial ante errores transitorios."""
    payload = json.dumps(body).encode("utf-8")
    context = build_ssl_context()
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                raise  # error del cliente: reintentar no sirve
            last_exc = exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                raise RuntimeError(
                    f"No se pudo verificar el certificado TLS de {url}: {exc.reason}. "
                    "Instale 'truststore' (pip install truststore) o defina XM_CA_BUNDLE con un archivo PEM."
                ) from exc
            last_exc = exc
        except (TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
        wait = 2**attempt
        LOG.warning("Fallo %s/%s en %s (%s). Reintento en %ss", attempt, attempts, url, last_exc, wait)
        time.sleep(wait)
    raise RuntimeError(f"La API de XM no respondió tras {attempts} intentos: {last_exc}")


def fetch_metric(spec: MetricSpec, start: date, end: date, post: HttpPost = http_post_json) -> list[dict]:
    body = {
        "MetricId": spec.metric_id,
        "StartDate": start.isoformat(),
        "EndDate": end.isoformat(),
        "Entity": spec.entity,
    }
    response = post(spec.endpoint, body) or {}
    return response.get("Items") or []


# --------------------------------------------------------------------------- #
# Destinos (S3 o disco local)
# --------------------------------------------------------------------------- #
class Sink:
    def put(self, key: str, data: bytes) -> str:  # pragma: no cover - interfaz
        raise NotImplementedError


class S3Sink(Sink):
    def __init__(self, bucket: str, client=None):
        if client is None:
            import boto3  # import diferido: no se necesita para pruebas locales

            client = boto3.client("s3")
        self.bucket = bucket
        self.client = client

    def put(self, key: str, data: bytes) -> str:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType="application/json",
        )
        return f"s3://{self.bucket}/{key}"


class LocalSink(Sink):
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def put(self, key: str, data: bytes) -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)


def sink_from_uri(uri: str) -> Sink:
    if uri.startswith("s3://"):
        return S3Sink(uri[len("s3://") :].strip("/").split("/")[0])
    return LocalSink(uri)


# --------------------------------------------------------------------------- #
# Escritura en Bronze
# --------------------------------------------------------------------------- #
def bronze_key(spec: MetricSpec, day: str) -> str:
    return (
        f"{BRONZE_PREFIX}/granularity={spec.granularity}/metric_id={spec.metric_id}"
        f"/entity={spec.entity}/date={day}/data.json"
    )


def group_items_by_date(items: Iterable[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for item in items:
        raw_date = str(item.get("Date") or "")[:10]
        grouped.setdefault(raw_date, []).append(item)
    return grouped


def envelope(spec: MetricSpec, day: str, items: list[dict], ingested_at: str) -> bytes:
    doc = {
        "metric_id": spec.metric_id,
        "entity": spec.entity,
        "granularity": spec.granularity,
        "unit": spec.unit,
        "date": day,
        "ingested_at": ingested_at,
        "source_url": spec.endpoint,
        "items": items,
    }
    # Una sola línea: Spark lee JSON Lines sin necesidad de multiLine.
    return (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def ingest(
    specs: list[MetricSpec],
    start: date,
    end: date,
    sink: Sink,
    post: HttpPost = http_post_json,
    now: datetime | None = None,
) -> dict:
    ingested_at = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    written: list[str] = []
    empty: list[str] = []

    for spec in specs:
        if spec.granularity == "lists":
            # Maestros: una foto por ejecución, fechada con el día de ejecución.
            snapshot_day = today_bogota().isoformat()
            items = fetch_metric(spec, end, end, post)
            if not items:
                empty.append(f"{spec.metric_id}/{spec.entity}")
                continue
            written.append(sink.put(bronze_key(spec, snapshot_day), envelope(spec, snapshot_day, items, ingested_at)))
            continue

        for chunk_start, chunk_end in date_chunks(start, end):
            items = fetch_metric(spec, chunk_start, chunk_end, post)
            if not items:
                empty.append(f"{spec.metric_id}/{spec.entity} {chunk_start}..{chunk_end}")
                continue
            for day, day_items in sorted(group_items_by_date(items).items()):
                if not day:
                    LOG.warning("Item sin fecha en %s/%s; se omite", spec.metric_id, spec.entity)
                    continue
                written.append(sink.put(bronze_key(spec, day), envelope(spec, day, day_items, ingested_at)))
            LOG.info("%s/%s %s..%s -> %s items", spec.metric_id, spec.entity, chunk_start, chunk_end, len(items))

    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "objects_written": len(written),
        "empty_requests": empty,
        "ingested_at": ingested_at,
    }


def filter_specs(specs: list[MetricSpec], wanted: Iterable[str] | None) -> list[MetricSpec]:
    if not wanted:
        return specs
    wanted_set = set(wanted)
    selected = [s for s in specs if s.metric_id in wanted_set or f"{s.metric_id}/{s.entity}" in wanted_set]
    if not selected:
        raise ValueError(f"Ninguna métrica coincide con {sorted(wanted_set)}")
    return selected


# --------------------------------------------------------------------------- #
# Entradas: Lambda y CLI
# --------------------------------------------------------------------------- #
def lambda_handler(event, context):  # noqa: ARG001 - firma estándar de Lambda
    event = event or {}
    start, end = resolve_window(event)
    specs = filter_specs(load_metrics(), event.get("metrics"))
    sink = S3Sink(os.environ["LAKE_BUCKET"])
    result = ingest(specs, start, end, sink)
    LOG.info(json.dumps(result))
    if result["objects_written"] == 0:
        raise RuntimeError(f"No se escribió ningún objeto en Bronze: {result}")
    return result


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Ingesta XM -> Bronze")
    parser.add_argument("--start", required=True, help="YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD")
    parser.add_argument("--sink", required=True, help="s3://bucket o carpeta local")
    parser.add_argument("--metrics", nargs="*", help="Filtrar: PrecBolsNaci o Gene/Recurso")
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)

    specs = filter_specs(load_metrics(args.config), args.metrics)
    result = ingest(specs, parse_date(args.start), parse_date(args.end), sink_from_uri(args.sink))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
