"""
brand_image_agent/server.py — FastAPI server for BrandImageAgent
Port: 8007
No scheduler.
"""
import sys
sys.path.insert(0, '/Users/marlyson/agentic-workflows/content/agent_system')

from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

from fastapi import FastAPI
from agents.brand_image_agent.agent import BrandImageAgent
import uvicorn
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [brand_image_agent] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="brand_image_agent", version="1.0.0")
agent = BrandImageAgent()


@app.post("/run")
def run(payload: dict):
    logger.info(f"POST /run — action={payload.get('action')}")
    return agent.run(payload)


@app.get("/health")
def health():
    return {"status": "ok", "agent": "brand_image_agent", "port": 8007}


if __name__ == "__main__":
    logger.info("brand_image_agent server starting on port 8007")
    uvicorn.run(app, host="127.0.0.1", port=8007)
