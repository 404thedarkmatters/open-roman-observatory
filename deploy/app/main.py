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
contrato consumido pela homepage do GitHub Pages), acrescido do campo
``assets`` com os nomes dos arquivos binários gerados (GIF/PNGs) e de
uma lista ``asset_urls`` servida sob ``/api/assets/<run_id>/...``.
"""
from __future__ import annotations

import hashlib
import io
import os
import threading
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

app = FastAPI(title="Roman-TDA", version="0.2.0")

# Armazém em memória dos assets binários por execução (GIF/PNGs).
# Em produção multi-instância, troque por Redis/S3 — a chave é o run_id.
_RUN_ASSETS: dict[str, dict[str, bytes]] = {}
_RUN_LOCK = threading.Lock()
MAX_STORED_RUNS = 20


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


def _store_assets(run_id: str, assets: dict[str, bytes]) -> list[str]:
    with _RUN_LOCK:
        _RUN_ASSETS[run_id] = dict(assets)
        while len(_RUN_ASSETS) > MAX_STORED_RUNS:
            oldest = next(iter(_RUN_ASSETS))
            del _RUN_ASSETS[oldest]
    return [f"/api/assets/{run_id}/{name.rsplit('/', 1)[-1]}" for name in sorted(assets)]


def _finalize(payload: dict[str, Any], assets: dict[str, bytes]) -> JSONResponse:
    run_id = uuid.uuid4().hex[:12]
    urls = _store_assets(run_id, assets)
    payload = dict(payload)
    payload["run_id"] = run_id
    payload["asset_urls"] = urls
    payload["served_by"] = "roman-tda-api"
    return JSONResponse(payload)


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
    }


@app.post("/api/analyze")
def analyze(req: AnalyzeRequest):
    """Executa o pipeline completo e retorna o payload JSON + URLs dos assets."""
    try:
        payload, assets = build_time_domain_section(
            None,
            seed=req.seed,
            live=req.live,
            ra_deg=req.ra_deg,
            dec_deg=req.dec_deg,
            mast_radius_arcmin=req.mast_radius_arcmin,
        )
    except Exception as exc:  # nunca inventar resultado em caso de erro
        raise HTTPException(status_code=500, detail=f"pipeline error: {type(exc).__name__}: {exc}")
    return _finalize(payload, assets)


@app.post("/api/analyze/simulated")
def analyze_simulated(req: AnalyzeRequest):
    """Atalho explícito: sequência simulada com seed (offline, determinística)."""
    try:
        frames, truth = generate_simulated_sequence(seed=req.seed)
        payload, assets = run_time_domain_pipeline(frames, source="simulated", truth=truth)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"pipeline error: {type(exc).__name__}: {exc}")
    return _finalize(payload, assets)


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
        raise HTTPException(status_code=500, detail=f"MAST query error: {type(exc).__name__}: {exc}")
    return block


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
    }
