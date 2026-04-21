#!/bin/bash
# run_agents.sh — inicia todos os agentes como processos independentes
# Todos os schedulers iniciam DESATIVADOS. Ative via Telegram → 🕹 Schedulers.
#
# Usage:
#   ./run_agents.sh          → inicia agentes + gateway
#   ./run_agents.sh agents   → inicia só os agentes (sem gateway)
#   ./run_agents.sh gateway  → inicia só o gateway

set -e

AGENT_SYSTEM_DIR="/Users/marlyson/agentic-workflows/content/agent_system"
cd "$AGENT_SYSTEM_DIR"
source venv/bin/activate

LOG_DIR="$AGENT_SYSTEM_DIR/logs"
mkdir -p "$LOG_DIR"

MODE="${1:-all}"

start_agents() {
    echo "🚀 Starting agent servers..."

    python agents/linkedin_agent/server.py \
        >> "$LOG_DIR/linkedin_agent.log" 2>&1 &
    echo "  ✅ linkedin_agent  → port 8001 (PID $!)"

    python agents/instagram_agent/server.py \
        >> "$LOG_DIR/instagram_agent.log" 2>&1 &
    echo "  ✅ instagram_agent → port 8002 (PID $!)"

    python agents/x_agent/server.py \
        >> "$LOG_DIR/x_agent.log" 2>&1 &
    echo "  ✅ x_agent         → port 8003 (PID $!) [scheduler DISABLED]"

    python agents/crypto_agent/server.py \
        >> "$LOG_DIR/crypto_agent.log" 2>&1 &
    echo "  ✅ crypto_agent    → port 8004 (PID $!) [scheduler DISABLED]"

    python agents/visual_agent/server.py \
        >> "$LOG_DIR/visual_agent.log" 2>&1 &
    echo "  ✅ visual_agent    → port 8005 (PID $!)"

    python agents/research_engine/server.py \
        >> "$LOG_DIR/research_engine.log" 2>&1 &
    echo "  ✅ research_engine → port 8006 (PID $!) [scheduler DISABLED]"

    python agents/brand_image_agent/server.py \
        >> "$LOG_DIR/brand_image_agent.log" 2>&1 &
    echo "  ✅ brand_image_agent → port 8007 (PID $!)"

    echo ""
    echo "⏳ Waiting 4s for agents to initialize..."
    sleep 4

    echo ""
    echo "🔍 Health check:"
    for port in 8001 8002 8003 8004 8005 8006 8007; do
        status=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$port/health" 2>/dev/null || echo "ERR")
        if [ "$status" = "200" ]; then
            echo "  ✅ Port $port — OK"
        else
            echo "  ❌ Port $port — HTTP $status (agent may still be starting)"
        fi
    done
}

start_gateway() {
    echo ""
    echo "🤖 Starting gateway (Telegram bot)..."
    python gateway.py >> "$LOG_DIR/gateway.log" 2>&1 &
    echo "  ✅ gateway → port 8000 (PID $!)"
}

case "$MODE" in
    agents)
        start_agents
        ;;
    gateway)
        start_gateway
        ;;
    all|*)
        start_agents
        start_gateway
        echo ""
        echo "✅ All processes started. Logs in $LOG_DIR/"
        echo "🕹  Activate schedulers via Telegram → /start → 🕹 Schedulers"
        ;;
esac
