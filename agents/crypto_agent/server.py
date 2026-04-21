"""
crypto_agent/server.py — FastAPI server for CryptoAgent
Port: 8004
Scheduler: starts DISABLED. Use /scheduler/start to activate.
"""
import sys
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.crypto_agent.agent import CryptoAgent
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [crypto_agent] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="crypto_agent", version="1.0.0")
agent = CryptoAgent()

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
        "agent": "crypto_agent",
        "port": 8004,
        "scheduler": "running" if _scheduler_running else "stopped",
    }


@app.get("/scheduler/status")
def scheduler_status():
    return {
        "agent": "crypto_agent",
        "scheduler_running": _scheduler_running,
        "description": "Momentum + Arbitrage strategies, checks every 5 min",
    }


@app.post("/scheduler/start")
def scheduler_start():
    global _scheduler_running
    if _scheduler_running:
        return {"status": "already_running", "agent": "crypto_agent"}
    result = agent.run({"action": "start"})
    _scheduler_running = True
    logger.info("Scheduler started via HTTP")
    return {"status": "started", "agent": "crypto_agent", "result": result}


@app.post("/scheduler/stop")
def scheduler_stop():
    global _scheduler_running
    if not _scheduler_running:
        return {"status": "already_stopped", "agent": "crypto_agent"}
    result = agent.run({"action": "stop"})
    _scheduler_running = False
    logger.info("Scheduler stopped via HTTP")
    return {"status": "stopped", "agent": "crypto_agent", "result": result}


@app.post("/scheduler/config")
def scheduler_config(payload: dict):
    """Configure scheduler parameters.
    Accepts: {"interval_minutes": int, "tokens": [...]}
    """
    logger.info(f"Scheduler config update: {payload}")
    return {"status": "ok", "agent": "crypto_agent", "config": payload, "note": "Restart scheduler to apply"}


if __name__ == "__main__":
    logger.info("crypto_agent server starting on port 8004 (scheduler DISABLED at startup)")
    uvicorn.run(app, host="127.0.0.1", port=8004)
