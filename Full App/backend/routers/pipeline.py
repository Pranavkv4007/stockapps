"""
Pipeline API endpoints — sector & individual pipelines with SSE streaming.
"""

import asyncio
import json
import math
import uuid
from fastapi import APIRouter, BackgroundTasks
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from typing import Optional

from backend.services.pipeline_manager import PipelineManager
from backend.services.sector_pipeline import run_sector_pipeline
from backend.services.individual_pipeline import run_individual_pipeline
from backend.services.llm_service import check_api_status
from backend.services import prompts
from backend.config import MODEL_OPTIONS, MODEL_IDS

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])
mgr = PipelineManager()


def _sanitize(obj):
    """Recursively replace NaN/Inf floats with None for JSON safety."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


# ── Request Models ──

class SectorStartRequest(BaseModel):
    url: str
    model_screener: str = "gpt4o"
    model_score: str = "openai"
    model_json: str = "gpt4o"
    sp_screener: Optional[str] = None
    sp_score: Optional[str] = None
    sp_json: Optional[str] = None


class IndividualStartRequest(BaseModel):
    url: str
    models: Optional[dict] = None
    custom_prompts: Optional[dict] = None


class IndividualStepRequest(BaseModel):
    run_id: str
    step: int
    url: Optional[str] = None
    models: Optional[dict] = None
    custom_prompts: Optional[dict] = None


class CacheDecisionRequest(BaseModel):
    decision: str  # "continue" | "delete"


# ── Sector Pipeline ──

@router.post("/sector/start")
async def start_sector_pipeline(req: SectorStartRequest, background_tasks: BackgroundTasks):
    """Start sector pipeline, return run_id."""
    run = mgr.create_run("sector")
    # Fields omitted from the request fall back to the applied UI selection, then the defaults
    active = _active_models["sector"] or {}
    m = {f: getattr(req, f) if f in req.model_fields_set else active.get(f, getattr(req, f))
         for f in ("model_screener", "model_score", "model_json")}
    background_tasks.add_task(
        run_sector_pipeline,
        run.run_id,
        req.url,
        m["model_screener"],
        m["model_score"],
        m["model_json"],
        req.sp_screener,
        req.sp_score,
        req.sp_json,
    )
    return {"run_id": run.run_id, "status": "started"}


# ── Individual Pipeline ──

@router.post("/individual/start")
async def start_individual_pipeline(req: IndividualStartRequest, background_tasks: BackgroundTasks):
    """Start full individual pipeline, return run_id."""
    run = mgr.create_run("individual")
    background_tasks.add_task(
        run_individual_pipeline,
        run.run_id,
        req.url,
        req.models or _active_models["individual"],
        req.custom_prompts,
    )
    return {"run_id": run.run_id, "status": "started"}


@router.post("/individual/run-step")
async def run_individual_step(req: IndividualStepRequest, background_tasks: BackgroundTasks):
    """Run a single step of the individual pipeline."""
    run = mgr.get_run(req.run_id)
    if not run:
        # Create a new run for step-by-step mode
        run = mgr.create_run("individual")
        run.run_id = req.run_id if req.run_id else run.run_id

    # For step-by-step, reuse existing run
    actual_run = mgr.get_run(req.run_id)
    if not actual_run:
        actual_run = mgr.create_run("individual")

    background_tasks.add_task(
        run_individual_pipeline,
        actual_run.run_id,
        req.url or "",
        req.models or _active_models["individual"],
        req.custom_prompts,
        step_only=req.step,
    )
    return {"run_id": actual_run.run_id, "status": "started", "step": req.step}


# ── Batch rerun (Files tab: rerun selected companies) ──
# Companies run one after another, never in parallel (each run is ~7 LLM calls with
# search grounding). Each run answers its own cache prompt with "delete", so a company's
# old files are removed only after its Step 0 scrape succeeded.

class BatchItem(BaseModel):
    company: str
    url: str


class IndividualBatchRequest(BaseModel):
    items: list[BatchItem]
    models: Optional[dict] = None
    custom_prompts: Optional[dict] = None


_batches: dict = {}
_TERMINAL = ("completed", "failed", "cancelled")


def _batch_view(b: dict) -> dict:
    items = []
    for it in b["items"]:
        run = mgr.get_run(it["run_id"]) if it.get("run_id") else None
        view = dict(it)
        if run:
            view.update(status=run.status, phase=run.phase, progress=run.progress, error=run.error)
        items.append(view)
    return {"batch_id": b["batch_id"], "status": b["status"], "items": items}


async def _run_batch(batch_id: str, models: dict, custom_prompts: Optional[dict]):
    b = _batches[batch_id]
    for it in b["items"]:
        if b["cancelled"]:
            it["status"] = "skipped"
            continue
        run = mgr.create_run("individual")
        it["run_id"] = run.run_id
        task = asyncio.create_task(run_individual_pipeline(run.run_id, it["url"], models, custom_prompts))
        while not task.done():
            if run.status == "awaiting_cache_decision":
                mgr.set_cache_decision(run.run_id, "delete")
            if b["cancelled"]:
                mgr.cancel_run(run.run_id)
            await asyncio.sleep(1)
        it["status"] = run.status
        it["error"] = run.error
    b["status"] = "cancelled" if b["cancelled"] else "completed"


@router.post("/individual/batch")
async def start_individual_batch(req: IndividualBatchRequest, background_tasks: BackgroundTasks):
    """Rerun the individual pipeline for several companies, one at a time, replacing their files."""
    if any(b["status"] == "running" for b in _batches.values()):
        return JSONResponse(status_code=409, content={"error": "A batch rerun is already running"})
    items = [{"company": i.company, "url": i.url.strip(), "status": "queued", "run_id": None, "error": None}
             for i in req.items if i.url.strip()]
    if not items:
        return JSONResponse(status_code=400, content={"error": "No companies with a URL"})
    batch_id = str(uuid.uuid4())[:8]
    _batches[batch_id] = {"batch_id": batch_id, "status": "running", "cancelled": False, "items": items}
    background_tasks.add_task(_run_batch, batch_id, req.models or _active_models["individual"], req.custom_prompts)
    return {"batch_id": batch_id, "count": len(items)}


@router.get("/individual/batch")
async def latest_individual_batch():
    """The most recent batch (running or finished), or null — lets the UI reattach after reload."""
    if not _batches:
        return {"batch": None}
    return JSONResponse(content=_sanitize({"batch": _batch_view(list(_batches.values())[-1])}))


@router.get("/individual/batch/{batch_id}")
async def individual_batch_status(batch_id: str):
    b = _batches.get(batch_id)
    if not b:
        return JSONResponse(status_code=404, content={"error": "Batch not found"})
    return JSONResponse(content=_sanitize(_batch_view(b)))


@router.post("/individual/batch/{batch_id}/cancel")
async def cancel_individual_batch(batch_id: str):
    """Stop the running company and skip the rest."""
    b = _batches.get(batch_id)
    if not b:
        return JSONResponse(status_code=404, content={"error": "Batch not found"})
    b["cancelled"] = True
    return {"status": "cancelling", "batch_id": batch_id}


# ── SSE Stream ──

@router.get("/stream/{run_id}")
async def stream_pipeline(run_id: str):
    """SSE stream for real-time progress."""
    run = mgr.get_run(run_id)
    if not run:
        return {"error": "Run not found"}

    async def event_generator():
        while True:
            try:
                event = await asyncio.wait_for(run._event_queue.get(), timeout=30.0)
                data = json.dumps(_sanitize(event))
                yield f"event: {event['type']}\ndata: {data}\n\n"

                if event["type"] in ("done", "error", "cancelled"):
                    break
            except asyncio.TimeoutError:
                # Send keepalive
                yield f": keepalive\n\n"

                # Check if run is finished
                if run.status in ("completed", "failed", "cancelled"):
                    final = {"type": "done", "data": {"message": f"Pipeline {run.status}"}}
                    yield f"event: done\ndata: {json.dumps(final)}\n\n"
                    break

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Status & Control ──

@router.get("/status/{run_id}")
async def get_pipeline_status(run_id: str):
    """Poll current status of a pipeline run."""
    run = mgr.get_run(run_id)
    if not run:
        return {"error": "Run not found"}
    return JSONResponse(content=_sanitize({
        "run_id": run.run_id,
        "pipeline_type": run.pipeline_type,
        "status": run.status,
        "phase": run.phase,
        "total_phases": run.total_phases,
        "progress": run.progress,
        "progress_text": run.progress_text,
        "logs": run.logs,
        "results": run.results,
        "error": run.error,
        "created_at": run.created_at,
    }))


@router.post("/cancel/{run_id}")
async def cancel_pipeline(run_id: str):
    """Cancel a running pipeline."""
    success = mgr.cancel_run(run_id)
    if success:
        return {"status": "cancelled", "run_id": run_id}
    return {"error": "Run not found or not running"}


@router.post("/cache-decision/{run_id}")
async def cache_decision(run_id: str, req: CacheDecisionRequest):
    """Resume a pipeline paused at cache check with user's decision."""
    if req.decision not in ("continue", "delete"):
        return JSONResponse(status_code=400, content={"error": "decision must be 'continue' or 'delete'"})
    success = mgr.set_cache_decision(run_id, req.decision)
    if success:
        return {"status": "ok", "decision": req.decision}
    return JSONResponse(status_code=400, content={"error": "Run not found or not awaiting cache decision"})


@router.get("/runs")
async def list_runs():
    """List all pipeline runs."""
    return JSONResponse(content=_sanitize({"runs": mgr.list_runs()}))


# ── API Status ──

@router.get("/api-status")
async def api_status(models: Optional[str] = None):
    """Check API key connectivity. `models` = comma-separated aliases to test (default: all)."""
    keys = [m.strip() for m in models.split(",") if m.strip()] if models else None
    results = await asyncio.to_thread(check_api_status, keys)
    return {"models": results}


@router.get("/models")
async def model_options():
    """Selectable model aliases and their IDs, from models.json."""
    return {"options": [{"key": k, "id": MODEL_IDS.get(k, k)} for k in MODEL_OPTIONS]}


# ── Model presets & applied selection ──
# Best-suited alias per step for each provider. Extraction/formatting steps get the
# cheaper/faster model; reasoning, scoring and search-grounded steps get the stronger one.
# The Gemini individual preset is also the frontend's default selection for the individual pipeline.
MODEL_PRESETS = {
    "openai": {
        "sector": {"model_screener": "gpt4o", "model_score": "openai", "model_json": "gpt4o"},
        "individual": {"step1": "gpt4o", "step2": "gpt4o", "step3": "openai", "step4": "openai",
                       "step5": "openai", "step6": "openai", "step7": "openai"},
    },
    "gemini": {
        "sector": {"model_screener": "gemini-flash", "model_score": "gemini-pro", "model_json": "gemini-flash"},
        "individual": {"step1": "gemini-flash", "step2": "gemini-flash-lite", "step3": "gemini-flash", "step4": "gemini-flash",
                       "step5": "gemini-pro", "step6": "gemini-pro", "step7": "gemini-flash"},
    },
    # Haiku for extraction / JSON; Sonnet for KPI design, search-grounded steps and scoring.
    "claude": {
        "sector": {"model_screener": "claude-haiku", "model_score": "claude-sonnet", "model_json": "claude-haiku"},
        "individual": {"step1": "claude-haiku", "step2": "claude-haiku", "step3": "claude-sonnet", "step4": "claude-sonnet",
                       "step5": "claude-sonnet", "step6": "claude-sonnet", "step7": "claude-sonnet"},
    },
}

# Last selection submitted from the UI (in-memory; resets on server restart)
_active_models = {"sector": None, "individual": None}


class ActiveModelsRequest(BaseModel):
    sector: Optional[dict] = None
    individual: Optional[dict] = None


@router.get("/models/presets")
async def model_presets():
    """Per-step provider presets."""
    return {"presets": MODEL_PRESETS}


@router.get("/models/active")
async def get_active_models():
    """Model selection last applied from the UI (null until submitted)."""
    return _active_models


@router.post("/models/active")
async def set_active_models(req: ActiveModelsRequest):
    """Apply a model selection; unknown aliases are rejected."""
    valid = set(MODEL_OPTIONS)
    for group in (req.sector, req.individual):
        bad = [v for v in (group or {}).values() if v not in valid]
        if bad:
            return JSONResponse(status_code=400, content={"error": f"Unknown model alias(es): {', '.join(bad)}"})
    if req.sector is not None:
        _active_models["sector"] = req.sector
    if req.individual is not None:
        _active_models["individual"] = req.individual
    return _active_models


# ── Default Prompts ──

@router.get("/prompts/sector/defaults")
async def sector_prompt_defaults():
    """Return default sector prompts."""
    return prompts.SECTOR_DEFAULTS


@router.get("/prompts/individual/defaults")
async def individual_prompt_defaults():
    """Return default individual prompts."""
    return prompts.INDIVIDUAL_DEFAULTS
