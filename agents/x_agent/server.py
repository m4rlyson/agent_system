"""
x_agent/server.py — FastAPI server for XAgent
Port: 8003
Scheduler: starts DISABLED. Use /scheduler/start to activate.
"""
import sys
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.x_agent.agent import XAgent
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [x_agent] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="x_agent", version="3.0.0")
agent = XAgent()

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
        "agent": "x_agent",
        "port": 8003,
        "scheduler": "running" if _scheduler_running else "stopped",
    }


@app.get("/scheduler/status")
def scheduler_status():
    return {
        "agent": "x_agent",
        "scheduler_running": _scheduler_running,
        "description": "Generates daily X post at 11h UTC, checks every 60 min",
    }


@app.post("/scheduler/start")
def scheduler_start():
    global _scheduler_running
    if _scheduler_running:
        return {"status": "already_running", "agent": "x_agent"}
    result = agent.run({"action": "start"})
    _scheduler_running = True
    logger.info("Scheduler started via HTTP")
    return {"status": "started", "agent": "x_agent", "result": result}


@app.post("/scheduler/stop")
def scheduler_stop():
    global _scheduler_running
    if not _scheduler_running:
        return {"status": "already_stopped", "agent": "x_agent"}
    result = agent.run({"action": "stop"})
    _scheduler_running = False
    logger.info("Scheduler stopped via HTTP")
    return {"status": "stopped", "agent": "x_agent", "result": result}


@app.post("/scheduler/config")
def scheduler_config(payload: dict):
    """Configure scheduler parameters (future use).
    Accepts: {"interval_minutes": int}
    """
    logger.info(f"Scheduler config update: {payload}")
    return {"status": "ok", "agent": "x_agent", "config": payload, "note": "Restart scheduler to apply"}


if __name__ == "__main__":
    logger.info("x_agent server starting on port 8003 (scheduler DISABLED at startup)")
    uvicorn.run(app, host="127.0.0.1", port=8003)
