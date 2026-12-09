import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "ingestion"))

import xm_ingest as xi  # noqa: E402


def test_date_chunks_respects_30_day_limit():
    chunks = list(xi.date_chunks(date(2024, 1, 1), date(2024, 3, 1)))
    assert chunks[0] == (date(2024, 1, 1), date(2024, 1, 30))
    assert chunks[-1][1] == date(2024, 3, 1)
    for a, b in chunks:
        assert (b - a).days + 1 <= 30
    # sin huecos ni solapes
    for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:], strict=False):
        assert (next_start - prev_end).days == 1


def test_date_chunks_rejects_inverted_range():
    with pytest.raises(ValueError):
        list(xi.date_chunks(date(2024, 2, 1), date(2024, 1, 1)))


def test_resolve_window_explicit():
    assert xi.resolve_window({"start_date": "2024-05-01", "end_date": "2024-05-03"}) == (
        date(2024, 5, 1),
        date(2024, 5, 3),
    )


def test_resolve_window_lookback(monkeypatch):
    monkeypatch.setattr(xi, "today_bogota", lambda: date(2024, 6, 10))
    assert xi.resolve_window({"lookback_days": 3}) == (date(2024, 6, 7), date(2024, 6, 9))


def test_bronze_key_layout():
    spec = xi.MetricSpec("PrecBolsNaci", "Sistema", "hourly")
    assert xi.bronze_key(spec, "2024-01-05") == (
        "bronze/xm/granularity=hourly/metric_id=PrecBolsNaci/entity=Sistema/date=2024-01-05/data.json"
    )


def test_config_file_is_valid():
    specs = xi.load_metrics(Path(__file__).resolve().parents[1] / "config" / "metrics.json")
    assert {s.granularity for s in specs} <= {"hourly", "daily", "monthly", "lists"}
    assert len({(s.metric_id, s.entity) for s in specs}) == len(specs)


def test_filter_specs():
    specs = [xi.MetricSpec("Gene", "Sistema", "hourly"), xi.MetricSpec("Gene", "Recurso", "hourly")]
    assert len(xi.filter_specs(specs, ["Gene"])) == 2
    assert xi.filter_specs(specs, ["Gene/Recurso"]) == [specs[1]]
    with pytest.raises(ValueError):
        xi.filter_specs(specs, ["NoExiste"])


def _fake_post_factory(calls):
    def fake_post(url, body):
        calls.append((url, body))
        start = datetime.strptime(body["StartDate"], "%Y-%m-%d").date()
        end = datetime.strptime(body["EndDate"], "%Y-%m-%d").date()
        items = []
        d = start
        while d <= end:
            items.append(
                {
                    "Date": d.isoformat(),
                    "HourlyEntities": [
                        {
                            "Id": "Sistema",
                            "Values": {"code": "Sistema", **{f"Hour{h:02d}": str(h) for h in range(1, 25)}},
                        }
                    ],
                }
            )
            d = date.fromordinal(d.toordinal() + 1)
        return {"Items": items}

    return fake_post


def test_ingest_writes_one_object_per_day(tmp_path):
    calls = []
    spec = xi.MetricSpec("PrecBolsNaci", "Sistema", "hourly", unit="COP/kWh")
    result = xi.ingest(
        [spec],
        date(2024, 1, 1),
        date(2024, 2, 5),
        xi.LocalSink(tmp_path),
        post=_fake_post_factory(calls),
        now=datetime(2024, 2, 6, tzinfo=UTC),
    )
    assert len(calls) == 2  # 36 días -> 2 llamadas
    assert calls[0][0].endswith("/hourly")
    assert result["objects_written"] == 36

    f = tmp_path / xi.bronze_key(spec, "2024-01-15")
    doc = json.loads(f.read_text())
    assert doc["metric_id"] == "PrecBolsNaci"
    assert doc["ingested_at"] == "2024-02-06T00:00:00Z"
    assert doc["items"][0]["HourlyEntities"][0]["Values"]["Hour24"] == "24"
    assert f.read_text().count("\n") == 1  # JSON Lines


def test_ingest_is_idempotent(tmp_path):
    spec = xi.MetricSpec("PrecBolsNaci", "Sistema", "hourly")
    for _ in range(2):
        xi.ingest([spec], date(2024, 1, 1), date(2024, 1, 3), xi.LocalSink(tmp_path), post=_fake_post_factory([]))
    assert len(list(tmp_path.rglob("data.json"))) == 3


def test_ingest_lists_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(xi, "today_bogota", lambda: date(2024, 6, 10))
    spec = xi.MetricSpec("ListadoRecursos", "Sistema", "lists")

    def post(url, body):
        assert url.endswith("/lists")
        return {"Items": [{"ListEntities": [{"Values": {"Code": "GVIO", "EnerSource": "AGUA"}}]}]}

    result = xi.ingest([spec], date(2024, 6, 1), date(2024, 6, 9), xi.LocalSink(tmp_path), post=post)
    assert result["objects_written"] == 1
    assert (tmp_path / xi.bronze_key(spec, "2024-06-10")).exists()


def test_ingest_reports_empty_responses(tmp_path):
    spec = xi.MetricSpec("AporEner", "Sistema", "daily")
    result = xi.ingest(
        [spec], date(2024, 1, 1), date(2024, 1, 2), xi.LocalSink(tmp_path), post=lambda u, b: {"Items": []}
    )
    assert result["objects_written"] == 0
    assert result["empty_requests"]


def test_http_post_does_not_retry_client_errors(monkeypatch):
    import urllib.error

    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise urllib.error.HTTPError("u", 400, "bad", {}, None)

    monkeypatch.setattr(xi.urllib.request, "urlopen", boom)
    with pytest.raises(urllib.error.HTTPError):
        xi.http_post_json("https://x", {})
    assert calls["n"] == 1
