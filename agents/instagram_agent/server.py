"""
instagram_agent/server.py — FastAPI server for InstagramAgent
Port: 8002
No scheduler.
"""
import sys
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.instagram_agent.agent import InstagramAgent
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [instagram_agent] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="instagram_agent", version="3.0.0")
agent = InstagramAgent()


@app.post("/run")
def run(payload: dict):
    logger.info(f"POST /run — action={payload.get('action')}")
    return agent.run(payload)


@app.get("/health")
def health():
    return {"status": "ok", "agent": "instagram_agent", "port": 8002}


if __name__ == "__main__":
    logger.info("instagram_agent server starting on port 8002")
    uvicorn.run(app, host="127.0.0.1", port=8002)
