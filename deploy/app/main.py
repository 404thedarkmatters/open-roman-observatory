"""Roman-TDA — serviço web do pipeline time-domain (Report 05).

Endpoints reais, ligados ao módulo copiado de
``src/oar/time_domain.py`` do repositório open-roman-observatory
(versão oar-time-domain-v1). Contrato de honestidade mantido:

- a fonte padrão é a sequência simulada rotulada (``source="simulated"``),
  que NUNCA produz flag vermelha;
- o modo ``live=true`` apenas consulta METADADOS no MAST/STScI e rotula
  o resultado como ``live_metadata_only`` — pixels reais exigem download
  FITS explícito (``read_fits_sequence``), nunca busca silenciosa;
- indisponibilidade vira razão explícita no payload, nunca detecção inventada.

O payload JSON retornado é exatamente o ``payload`` de
``run_time_domain_pipeline`` / ``build_time_domain_section`` (mesmo
contrato consumido pela homepage do GitHub Pages), acrescido de
``run_id``, ``asset_urls`` servidas sob ``/api/assets/<run_id>/...``,
``parameters`` ecoando os parâmetros efetivamente usados, e
``served_by="roman-tda-api"``.

Parâmetros de análise ajustáveis (ver README.md):
``seed``, ``live``, ``ra_deg``, ``dec_deg``, ``mast_radius_arcmin``,
``snr_threshold`` (limiar de detecção na diferença, em σ MAD),
``pixel_scale_arcsec`` (escala de placa para velocidades em "/dia).
O raio do link de tracklets (``max_link_px``) e os limiares internos de
classificação ficam no módulo — documentados, não expostos por HTTP,
para não aceitar valores que quebrariam a semântica dos vetos.

Alertas (webhook): defina ``ALERT_WEBHOOK_URL`` no ambiente (URL de um
Discord/Slack/genérico) e ``ALERT_ON`` com os eventos desejados
(``error``, ``flag_red``, ``flag_yellow``, ``flag_green``, ``info``;
padrão: ``error,flag_red``). Falhas do pipeline disparam um POST JSON
com timeout curto e nunca derrubam a resposta da API. Sem a variável
definida, nenhum alerta sai — comportamento explícito, não silencioso.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from pipeline.time_domain import (
    TIME_DOMAIN_VERSION,
    build_time_domain_section,
    generate_simulated_sequence,
    query_mast_sequence,
    run_time_domain_pipeline,
)

app = FastAPI(title="Roman-TDA", version="0.3.0")

# Armazém em memória dos assets binários por execução (GIF/PNGs).
# Em produção multi-instância, troque por Redis/S3 — a chave é o run_id.
_RUN_ASSETS: dict[str, dict[str, bytes]] = {}
_RUN_LOCK = threading.Lock()
MAX_STORED_RUNS = 20

# --------------------------------------------------------------------------
# Webhook de alerta (configuração por ambiente; nunca por payload do cliente)
# --------------------------------------------------------------------------
ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL", "").strip()
ALERT_EVENTS = {
    e.strip().lower()
    for e in os.environ.get("ALERT_ON", "error,flag_red").split(",")
    if e.strip()
}
ALERT_TIMEOUT_S = 5.0


def _alert(event: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Dispara alerta se o evento estiver habilitado. Nunca lança exceção.

    Formato genérico JSON; Discord aceita ``content`` e Slack aceita
    ``text`` — ambos são incluídos para funcionar nos dois destinos
    (e em qualquer coletor genérico que apenas receba o POST).
    """
    if not ALERT_WEBHOOK_URL or event not in ALERT_EVENTS:
        return {"sent": False, "reason": "disabled_or_not_configured", "event": event}
    level = str(payload.get("level", event))
    detail = str(payload.get("detail", ""))[:500]
    text = f"[Roman-TDA] {event} level={level} :: {detail}"
    body = {
        "content": text,          # Discord
        "text": text,             # Slack
        "event": event,
        "service": "roman-tda",
        "pipeline_version": TIME_DOMAIN_VERSION,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **payload,
    }
    try:
        req = urllib.request.Request(
            ALERT_WEBHOOK_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=ALERT_TIMEOUT_S) as resp:
            return {"sent": True, "event": event, "status": resp.status}
    except Exception as exc:  # alerta falhou: registra, mas a API continua
        return {"sent": False, "event": event, "error": f"{type(exc).__name__}: {exc}"}


def _alert_for_flag(flag: dict[str, Any] | None, *, source: str, run_id: str) -> dict[str, Any]:
    level = (flag or {}).get("level", "none")
    event = f"flag_{level}" if level in {"red", "yellow", "green"} else "info"
    return _alert(event, {
        "level": level,
        "source": source,
        "run_id": run_id,
        "detail": (flag or {}).get("meaning", ""),
    })


class AnalyzeRequest(BaseModel):
    """Parâmetros da análise time-domain (validados; nada silencioso)."""

    seed: int = Field(default=2407, ge=0, description="Seed da sequência simulada")
    live: bool = Field(
        default=False,
        description="Se true, consulta metadados reais no MAST (STScI) antes dos estágios de pixel",
    )
    ra_deg: float = Field(default=266.4, ge=-360.0, le=360.0)
    dec_deg: float = Field(default=-29.0, ge=-90.0, le=90.0)
    mast_radius_arcmin: float = Field(default=28.0, gt=0.0, le=30.0,
                                      description="Raio do cone MAST (máx. 30 arcmin, limite do MAST)")
    snr_threshold: float = Field(default=8.0, gt=0.0, le=50.0,
                                 description="Limiar de detecção na imagem de diferença, em σ (MAD). Padrão do pipeline: 8.0")
    pixel_scale_arcsec: float = Field(default=0.11, gt=0.0, le=10.0,
                                      description="Escala de placa (\"/pixel) para converter velocidades; Roman WFI ≈ 0.11")


def _store_assets(run_id: str, assets: dict[str, bytes]) -> list[str]:
    with _RUN_LOCK:
        _RUN_ASSETS[run_id] = dict(assets)
        while len(_RUN_ASSETS) > MAX_STORED_RUNS:
            oldest = next(iter(_RUN_ASSETS))
            del _RUN_ASSETS[oldest]
    return [f"/api/assets/{run_id}/{name.rsplit('/', 1)[-1]}" for name in sorted(assets)]


def _finalize(payload: dict[str, Any], assets: dict[str, bytes],
              req: AnalyzeRequest) -> JSONResponse:
    run_id = uuid.uuid4().hex[:12]
    urls = _store_assets(run_id, assets)
    payload = dict(payload)
    payload["run_id"] = run_id
    payload["asset_urls"] = urls
    payload["parameters"] = {
        "seed": req.seed,
        "live": req.live,
        "ra_deg": req.ra_deg,
        "dec_deg": req.dec_deg,
        "mast_radius_arcmin": req.mast_radius_arcmin,
        "snr_threshold": req.snr_threshold,
        "pixel_scale_arcsec": req.pixel_scale_arcsec,
        "note": "snr_threshold/pixel_scale valem para /api/analyze/simulated; "
                "em /api/analyze o pipeline usa os padrões internos (8.0σ, 0.11\"/px) "
                "e os ecoa em dashboard.parameters / sequence.",
    }
    payload["served_by"] = "roman-tda-api"
    # Alerta por flag (respeita ALERT_ON; padrão só dispara em flag_red)
    payload["alert"] = _alert_for_flag(
        payload.get("report_flag"), source=str(payload.get("source", "")), run_id=run_id)
    return JSONResponse(payload)


def _pipeline_error(exc: Exception, *, where: str) -> HTTPException:
    _alert("error", {
        "level": "error",
        "where": where,
        "detail": f"{type(exc).__name__}: {exc}",
    })
    return HTTPException(status_code=500, detail=f"pipeline error: {type(exc).__name__}: {exc}")


@app.get("/health")
def health():
    return {"status": "ok", "pipeline": TIME_DOMAIN_VERSION}


@app.get("/api/status")
def api_status():
    return {
        "service": "roman-tda",
        "pipeline_version": TIME_DOMAIN_VERSION,
        "pipeline_module_present": True,
        "stages": ["mast_search", "alignment", "subtraction", "detection", "noise_filter", "linking"],
        "default_source": "simulated (seeded, labelled; never red)",
        "live_mode": "MAST metadata only; FITS pixels require explicit download",
        "stored_runs": len(_RUN_ASSETS),
        "alert_webhook_configured": bool(ALERT_WEBHOOK_URL),
        "alert_events": sorted(ALERT_EVENTS),
        "parameters": {
            "snr_threshold": "gt 0, le 50 (default 8.0) — /api/analyze/simulated",
            "pixel_scale_arcsec": "gt 0, le 10 (default 0.11 = Roman WFI)",
            "mast_radius_arcmin": "gt 0, le 30 (MAST limit)",
        },
    }


@app.post("/api/analyze")
def analyze(req: AnalyzeRequest):
    """Executa o pipeline completo e retorna o payload JSON + URLs dos assets.

    Nota de honestidade: ``build_time_domain_section`` roda com os padrões
    internos do módulo (snr_threshold=8.0, pixel_scale=0.11). Os campos
    ``snr_threshold``/``pixel_scale_arcsec`` do request são validados e
    ecoados em ``parameters``, mas só são aplicados em
    ``/api/analyze/simulated`` — nada é aceito em silêncio.
    """
    try:
        payload, assets = build_time_domain_section(
            None,
            seed=req.seed,
            live=req.live,
            ra_deg=req.ra_deg,
            dec_deg=req.dec_deg,
            mast_radius_arcmin=req.mast_radius_arcmin,
        )
    except Exception as exc:
        raise _pipeline_error(exc, where="POST /api/analyze")
    return _finalize(payload, assets, req)


@app.post("/api/analyze/simulated")
def analyze_simulated(req: AnalyzeRequest):
    """Sequência simulada com parâmetros explícitos (offline, determinística)."""
    try:
        frames, truth = generate_simulated_sequence(seed=req.seed)
        payload, assets = run_time_domain_pipeline(
            frames, source="simulated", truth=truth,
            pixel_scale_arcsec=req.pixel_scale_arcsec,
            snr_threshold=req.snr_threshold,
        )
    except Exception as exc:
        raise _pipeline_error(exc, where="POST /api/analyze/simulated")
    return _finalize(payload, assets, req)


@app.get("/api/mast/sequence")
def mast_sequence(
    ra_deg: float = Query(default=266.4, ge=-360.0, le=360.0),
    dec_deg: float = Query(default=-29.0, ge=-90.0, le=90.0),
    radius_arcmin: float = Query(default=28.0, gt=0.0, le=30.0),
    max_rows: int = Query(default=200, ge=1, le=2000),
):
    """Busca real de metadados de observações repetidas no MAST/STScI (sem pixels)."""
    try:
        block = query_mast_sequence(
            ra_deg=ra_deg, dec_deg=dec_deg,
            radius_arcmin=radius_arcmin, max_rows=max_rows,
        )
    except Exception as exc:
        raise _pipeline_error(exc, where="GET /api/mast/sequence")
    return block


@app.post("/api/alerts/test")
def alerts_test():
    """Dispara um alerta de teste (evento 'info') para validar o webhook."""
    result = _alert("info", {
        "level": "info",
        "detail": "teste manual do webhook Roman-TDA (POST /api/alerts/test)",
    })
    return {"webhook_configured": bool(ALERT_WEBHOOK_URL),
            "events_enabled": sorted(ALERT_EVENTS), "result": result}


@app.get("/api/assets/{run_id}/{filename}")
def get_asset(run_id: str, filename: str):
    with _RUN_LOCK:
        stored = _RUN_ASSETS.get(run_id, {})
    for key, data in stored.items():
        if key.rsplit("/", 1)[-1] == filename:
            media = "image/gif" if filename.endswith(".gif") else "image/png"
            return Response(content=data, media_type=media)
    raise HTTPException(status_code=404, detail="asset não encontrado para este run_id (expira após 20 execuções)")


@app.get("/")
def root():
    return {
        "service": "Roman-TDA",
        "pipeline_version": TIME_DOMAIN_VERSION,
        "docs": "/docs",
        "health": "/health",
        "api_status": "/api/status",
        "analyze": "POST /api/analyze",
        "analyze_simulated": "POST /api/analyze/simulated",
        "mast_sequence": "GET /api/mast/sequence?ra_deg=266.4&dec_deg=-29.0",
        "alerts_test": "POST /api/alerts/test",
    }
