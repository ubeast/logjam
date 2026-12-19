"""Minimal ArcGIS FeatureServer query client.

PortWatch publishes its data as hosted ArcGIS feature layers. A single query
response is capped by the server (``maxRecordCount``), so anything beyond the
first page must be retrieved with ``resultOffset`` paging. This module hides
that loop.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import httpx

from logjam.config import settings


def _fetch_page(client: httpx.Client, url: str, params: dict[str, str | int]) -> dict[str, Any]:
    """Get one page, retrying failures that tend to clear on their own.

    Retries connection problems, HTTP 429 and 5xx, and ArcGIS error payloads:
    PortWatch has returned "Cannot perform query" for queries that worked later.
    """
    for attempt in range(1, settings.http_attempts + 1):
        last = attempt == settings.http_attempts
        try:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            payload: dict[str, Any] = resp.json()
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if last or (code < 500 and code != 429):
                raise
        except httpx.TransportError:
            if last:
                raise
        else:
            if "error" not in payload:
                return payload
            if last:
                raise RuntimeError(f"ArcGIS error from {url}: {payload['error']}")
        time.sleep(settings.http_retry_wait_s * 2 ** (attempt - 1))
    raise ValueError("http_attempts must be at least 1")


def query_all(
    url: str,
    *,
    where: str = "1=1",
    out_fields: str = "*",
    order_by: str = "date ASC",
    page_size: int | None = None,
    timeout_s: float | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield attribute dicts for every feature matching ``where``.

    Paging stops when the server returns fewer rows than requested and no
    ``exceededTransferLimit`` flag - the standard ArcGIS end-of-data signal.

    Raises:
        httpx.HTTPStatusError: on any non-2xx response.
        RuntimeError: if the server returns an ``error`` payload (ArcGIS returns
            HTTP 200 with an error body for bad queries).
    """
    page_size = page_size or settings.arcgis_page_size
    timeout_s = timeout_s or settings.http_timeout_s
    offset = 0

    # PortWatch's layer has maxRecordCount=1000 but advertises
    # supportsMaxRecordCountFactor, so factor * 1000 rows come back per request.
    # Keep page_size == maxRecordCount * factor so paging math stays correct.
    factor = max(1, round(page_size / 1000))

    with httpx.Client(timeout=timeout_s) as client:
        while True:
            params: dict[str, str | int] = {
                "where": where,
                "outFields": out_fields,
                "orderByFields": order_by,
                "resultOffset": offset,
                "resultRecordCount": page_size,
                "maxRecordCountFactor": factor,
                "returnGeometry": "false",
                "f": "json",
            }
            payload = _fetch_page(client, url, params)

            features = payload.get("features", [])
            for feat in features:
                yield feat["attributes"]

            if len(features) < page_size and not payload.get("exceededTransferLimit"):
                return
            offset += len(features)
            if not features:  # defensive: avoid an infinite loop on odd servers
                return
