"""
linkedin_agent/server.py — FastAPI server for LinkedinAgent
Port: 8001
No scheduler.
"""
import sys
import os
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.linkedin_agent.agent import LinkedinAgent
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [linkedin_agent] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="linkedin_agent", version="3.0.0")
agent = LinkedinAgent()


@app.post("/run")
def run(payload: dict):
    logger.info(f"POST /run — action={payload.get('action')}")
    return agent.run(payload)


@app.get("/health")
def health():
    return {"status": "ok", "agent": "linkedin_agent", "port": 8001}


if __name__ == "__main__":
    logger.info("linkedin_agent server starting on port 8001")
    uvicorn.run(app, host="127.0.0.1", port=8001)
