"""
research_engine/server.py — FastAPI server for ResearchEngine
Port: 8006
Scheduler: starts DISABLED. Use /scheduler/start to activate.
"""
import sys
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.research_engine.agent import ResearchEngine
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [research_engine] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="research_engine", version="1.0.0")
agent = ResearchEngine()

# Scheduler starts DISABLED — activate via POST /scheduler/start
_scheduler_running = False


@app.post("/run")
def run(payload: dict):
    logger.info(f"POST /run — action={payload.get('action')}")
    return agent.run(payload)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "agent": "research_engine",
        "port": 8006,
        "scheduler": "running" if _scheduler_running else "stopped",
    }


@app.get("/scheduler/status")
def scheduler_status():
    return {
        "agent": "research_engine",
        "scheduler_running": _scheduler_running,
        "description": (
            "Phase 1: collect every 6h | "
            "Phase 2: curate daily | "
            "Phase 3: weekly agenda on Monday"
        ),
    }


@app.post("/scheduler/start")
def scheduler_start():
    global _scheduler_running
    if _scheduler_running:
        return {"status": "already_running", "agent": "research_engine"}
    result = agent.run({"action": "start"})
    _scheduler_running = True
    logger.info("Scheduler started via HTTP")
    return {"status": "started", "agent": "research_engine", "result": result}


@app.post("/scheduler/stop")
def scheduler_stop():
    global _scheduler_running
    if not _scheduler_running:
        return {"status": "already_stopped", "agent": "research_engine"}
    result = agent.run({"action": "stop"})
    _scheduler_running = False
    logger.info("Scheduler stopped via HTTP")
    return {"status": "stopped", "agent": "research_engine", "result": result}


@app.post("/scheduler/config")
def scheduler_config(payload: dict):
    """Configure scheduler parameters.
    Accepts: {"collect_interval_hours": int, "curate_hour_utc": int}
    """
    logger.info(f"Scheduler config update: {payload}")
    return {"status": "ok", "agent": "research_engine", "config": payload, "note": "Restart scheduler to apply"}


if __name__ == "__main__":
    logger.info("research_engine server starting on port 8006 (scheduler DISABLED at startup)")
    uvicorn.run(app, host="127.0.0.1", port=8006)
