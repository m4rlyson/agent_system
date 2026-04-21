"""
visual_agent/server.py — FastAPI server for VisualAgent
Port: 8005
No scheduler.
"""
import sys
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.visual_agent.agent import VisualAgent
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [visual_agent] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="visual_agent", version="1.0.0")
agent = VisualAgent()


@app.post("/run")
def run(payload: dict):
    logger.info(f"POST /run — action={payload.get('action')}")
    return agent.run(payload)


@app.get("/health")
def health():
    return {"status": "ok", "agent": "visual_agent", "port": 8005}


if __name__ == "__main__":
    logger.info("visual_agent server starting on port 8005")
    uvicorn.run(app, host="127.0.0.1", port=8005)
