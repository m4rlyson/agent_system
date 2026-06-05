#!/bin/bash
# start_all.sh — inicia todos os agentes como sessões tmux nomeadas
#
# Cada agente roda em sua própria sessão tmux → visível no dashboard amux.
# Use:
#   ./start_all.sh          → inicia agentes + gateway
#   ./start_all.sh agents   → só os agentes (sem gateway)
#   ./start_all.sh gateway  → só o gateway
#   ./start_all.sh stop     → para tudo
#   ./start_all.sh status   → health check de todos

set -e

AGENT_DIR="/Users/marlyson/agentic-workflows/content/agent_system"
VENV="$AGENT_DIR/venv/bin/activate"
LOG_DIR="$AGENT_DIR/logs"
mkdir -p "$LOG_DIR"

LUMI_DIR="/Users/marlyson/agentic-workflows/content/lumi-agent"

MODE="${1:-all}"

# ── Nomes das sessões tmux ───────────────────────────────────────────────────
SESSION_GATEWAY="gateway"
SESSION_LINKEDIN="linkedin-agent"
SESSION_INSTAGRAM="instagram-agent"
SESSION_X="x-agent"
SESSION_CRYPTO="crypto-agent"
SESSION_VISUAL="visual-agent"
SESSION_RESEARCH="research-engine"
SESSION_BRAND="brand-image-agent"
SESSION_LUMI="lumi-agent"

# Agente Python (usa venv do agent_system)
start_agent() {
    local session="$1"
    local cmd="$2"
    local port="$3"

    if tmux has-session -t "$session" 2>/dev/null; then
        echo "  ⚠️  $session já está rodando — pulando"
        return
    fi

    tmux new-session -d -s "$session" -c "$AGENT_DIR" \
        "source $VENV && $cmd 2>&1 | tee -a $LOG_DIR/${session}.log"
    echo "  ✅ $session iniciado (porta ${port:-—})"
}

# Agente Node.js (usa npx tsx, diretório próprio)
start_agent_node() {
    local session="$1"
    local dir="$2"
    local cmd="$3"
    local port="$4"

    if tmux has-session -t "$session" 2>/dev/null; then
        echo "  ⚠️  $session já está rodando — pulando"
        return
    fi

    tmux new-session -d -s "$session" -c "$dir" \
        "$cmd 2>&1 | tee -a $LOG_DIR/${session}.log"
    echo "  ✅ $session iniciado (porta ${port:-—})"
}

start_agents() {
    echo "🚀 Iniciando agentes como sessões tmux..."
    start_agent      "$SESSION_LINKEDIN"  "python agents/linkedin_agent/server.py"    8001
    start_agent      "$SESSION_INSTAGRAM" "python agents/instagram_agent/server.py"   8002
    start_agent      "$SESSION_X"         "python agents/x_agent/server.py"           8003
    start_agent      "$SESSION_CRYPTO"    "python agents/crypto_agent/server.py"      8004
    start_agent      "$SESSION_VISUAL"    "python agents/visual_agent/server.py"      8005
    start_agent      "$SESSION_RESEARCH"  "python agents/research_engine/server.py"   8006
    start_agent      "$SESSION_BRAND"     "python agents/brand_image_agent/server.py" 8007
    start_agent_node "$SESSION_LUMI"      "$LUMI_DIR" "npx tsx src/bot.ts"            8008
}

start_gateway() {
    echo ""
    echo "🤖 Iniciando gateway..."
    start_agent "$SESSION_GATEWAY" "python gateway.py" ""
}

stop_all() {
    echo "🛑 Parando todos os agentes..."
    for s in "$SESSION_GATEWAY" "$SESSION_LINKEDIN" "$SESSION_INSTAGRAM" \
              "$SESSION_X" "$SESSION_CRYPTO" "$SESSION_VISUAL" \
              "$SESSION_RESEARCH" "$SESSION_BRAND" "$SESSION_LUMI"; do
        if tmux has-session -t "$s" 2>/dev/null; then
            tmux kill-session -t "$s"
            echo "  🛑 $s parado"
        fi
    done
}

health_check() {
    echo ""
    echo "🔍 Health checks:"
    for port in 8001 8002 8003 8004 8005 8006 8007 8008; do
        code=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:$port/health" 2>/dev/null || echo "ERR")
        sched=$(curl -s "http://localhost:$port/health" 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); s=d.get('scheduler',''); print(f' [scheduler: {s}]' if s else '')" 2>/dev/null || echo "")
        if [ "$code" = "200" ]; then
            echo "  ✅ porta $port — OK$sched"
        else
            echo "  ❌ porta $port — HTTP $code"
        fi
    done
}

case "$MODE" in
    agents)
        start_agents
        sleep 4
        health_check
        ;;
    gateway)
        start_gateway
        ;;
    stop)
        stop_all
        ;;
    status)
        health_check
        ;;
    all|*)
        start_agents
        start_gateway
        echo ""
        echo "⏳ Aguardando agentes iniciarem (5s)..."
        sleep 5
        health_check
        echo ""
        echo "✅ Tudo iniciado. Sessões tmux visíveis no dashboard amux."
        echo "🕹  Ativar schedulers: Telegram → /start → 🕹 Schedulers"
        echo "👀 Ver logs: amux peek <nome-da-sessão>"
        echo "📺 Acessar: amux attach <nome-da-sessão>"
        ;;
esac
