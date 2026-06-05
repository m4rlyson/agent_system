# INFRAESTRUTURA DE AGENTES — Contexto Completo
# Para: Claude Code
# Pasta de trabalho: ~/agent_system
# Sessão: continuação após refatoração para processos independentes

---

## QUEM É O USUÁRIO

Márlyson Silva — Chairman da Transfero Group, criador do BRZ, co-fundador
do Changing Lives Institute e Projeto Lumi. Baseado em Rio de Janeiro.
Sistema rodando em um MacBook dedicado que funciona como servidor 24/7.

---

## O QUE JÁ FOI FEITO (histórico completo)

### 1. Sistema de agentes (já concluído)
Arquitetura de 8 agentes especializados em `~/agent_system/`:
- `agent_telegram.py` — gateway original (mantido como backup)
- `gateway.py` — novo gateway com chamadas HTTP + fallback local
- `agents/linkedin_agent/` — posts LinkedIn (GPT-4o)
- `agents/instagram_agent/` — briefs Instagram (GPT-4o)
- `agents/x_agent/` — calendário e posts X/Twitter (Claude)
- `agents/crypto_agent/` — monitoramento Binance (Gemini Flash)
- `agents/visual_agent/` — geração de imagens DALL-E 3
- `agents/research_engine/` — inteligência de mercado (Claude)
- `agents/brand_image_agent/` — imagens de marca

### 2. Refatoração para processos independentes (recém concluída)
Cada agente agora tem um `server.py` que expõe uma API HTTP local:
- `agents/linkedin_agent/server.py` → porta 8001
- `agents/instagram_agent/server.py` → porta 8002
- `agents/x_agent/server.py` → porta 8003
- `agents/crypto_agent/server.py` → porta 8004
- `agents/visual_agent/server.py` → porta 8005
- `agents/research_engine/server.py` → porta 8006
- `agents/brand_image_agent/server.py` → porta 8007

O `gateway.py` chama cada agente via HTTP com fallback local se o agente
não estiver disponível. FastAPI + uvicorn como servidor de cada agente.

### 3. Banco de dados Supabase (já configurado)
Schema `marlyson-hub` com os seguintes schemas aplicados:
- `agents` — runs, memory, api_costs, files
- `personal` — tasks, events, notes, appearances
- `trading` — positions, alerts, snapshots
- `nextleap` — projects, contacts, pipeline, content
- `changinglives` — programs, donations, beneficiaries
- `lumi` — teachers, sessions, lesson_plans, waitlist
- `agenda` — posts planejados por plataforma (schema mais recente)

Arquivo `db.py` na raiz com funções: `log_run()`, `save_memory()`,
`get_memory()`, `log_cost()`, `save_content()`.

### 4. Infraestrutura de monitoramento (em configuração — FOCO ATUAL)

#### amux instalado e rodando
- Versão: v0.3.0
- Instalado em: `/usr/local/bin/amux`
- Dashboard: `http://192.168.2.131:8822` (IP local do Mac dedicado)
- Status: **LIVE** — dashboard acessível no browser
- Projeto registrado: `agent_system` apontando para `~/agent_system`

#### Sessões detectadas pelo amux (todas STOPPED, tag YOLO)
O amux detectou automaticamente as pastas dos agentes:
- `agent_builder` → `/Users/marlyson/agent_system/agents/agent_builder`
- `brand_image_agent` → `/Users/marlyson/agent_system/agents/brand_image_agent`
- `crypto_agent` → `/Users/marlyson/agent_system/agents/crypto_agent`
- `instagram_agent` → `/Users/marlyson/agent_system/agents/instagram_agent`
- `linkedin_agent` → `/Users/marlyson/agent_system/agents/linkedin_agent`
- `research_engine` → `/Users/marlyson/agent_system/agents/research_engine`
- `visual_agent` → `/Users/marlyson/agent_system/agents/visual_agent`
- `x_agent` → `/Users/marlyson/agent_system/agents/x_agent`

#### tmux: NÃO instalado ainda
#### launchd: configurado apenas para o gateway antigo (agent_telegram.py)
Arquivo existente: `~/Library/LaunchAgents/com.marlyson.gateway.plist`
Aponta para o arquivo antigo — precisa ser atualizado.

---

## O QUE PRECISA SER FEITO AGORA

### Objetivo
Ter todos os agentes rodando de forma independente, visíveis no dashboard
amux, com restart automático via launchd, e monitoramento de saúde.

As três camadas da arquitetura de autonomia:

```
Camada 1 — VISIBILIDADE    → amux dashboard (instalado, falta configurar)
Camada 2 — ISOLAMENTO      → processos independentes (refatoração concluída)
Camada 3 — AUTO-RECUPERAÇÃO → watchdog.py (ainda não criado)
```

---

## INSTRUÇÕES PARA O CLAUDE CODE

### FASE A — Verificar estado atual (fazer primeiro)

```bash
# 1. Confirma que a refatoração está completa
ls agents/*/server.py

# 2. Testa se as dependências estão instaladas
source venv/bin/activate
python -c "import fastapi, uvicorn, httpx; print('OK')"

# 3. Verifica o gateway.py
head -50 gateway.py

# 4. Verifica o launchd atual
cat ~/Library/LaunchAgents/com.marlyson.gateway.plist
```

Mostre o resultado antes de continuar.

---

### FASE B — Configurar amux corretamente

O amux detectou as pastas mas está usando o comando padrão `claude` (para
Claude Code), não o comando correto para rodar os agentes Python.

**B1. Criar arquivo de configuração amux do projeto**

Criar `~/agent_system/.amux.yml` com os comandos corretos:

```yaml
# .amux.yml — configuração das sessões do projeto
project: agent_system
dir: /Users/marlyson/agent_system

sessions:
  gateway:
    name: "telegram-gateway"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python gateway.py"
    desc: "Gateway principal — Telegram handler"
    
  linkedin:
    name: "linkedin-agent"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/linkedin_agent/server.py"
    desc: "LinkedIn — porta 8001"
    port: 8001

  instagram:
    name: "instagram-agent"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/instagram_agent/server.py"
    desc: "Instagram — porta 8002"
    port: 8002

  x_agent:
    name: "x-agent"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/x_agent/server.py"
    desc: "X/Twitter — porta 8003"
    port: 8003

  crypto:
    name: "crypto-agent"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/crypto_agent/server.py"
    desc: "Crypto/Binance — porta 8004"
    port: 8004

  visual:
    name: "visual-agent"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/visual_agent/server.py"
    desc: "Visual/DALL-E — porta 8005"
    port: 8005

  research:
    name: "research-engine"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/research_engine/server.py"
    desc: "Research Engine — porta 8006"
    port: 8006

  brand_image:
    name: "brand-image-agent"
    dir: /Users/marlyson/agent_system
    cmd: "source venv/bin/activate && python agents/brand_image_agent/server.py"
    desc: "Brand Image — porta 8007"
    port: 8007
```

**B2. Instalar tmux (necessário para amux funcionar com split panes)**

```bash
brew install tmux
tmux -V  # deve retornar tmux 3.x
```

**B3. Registrar sessões no amux com comandos corretos**

Verificar a sintaxe exata do amux para registrar sessões com comando
customizado. Consultar:
```bash
amux --help
amux new --help
amux register --help
```

Usar a sintaxe correta para registrar cada agente com seu comando Python.

---

### FASE C — Criar script de inicialização

Criar `~/agent_system/start_all.sh`:

```bash
#!/bin/bash
# start_all.sh — inicia todos os agentes em ordem
set -e

AGENT_DIR="/Users/marlyson/agent_system"
LOG_DIR="$AGENT_DIR/logs"

mkdir -p "$LOG_DIR"

echo "Iniciando agentes..."
cd "$AGENT_DIR"
source venv/bin/activate

# Inicia cada agente em background com log individual
python agents/linkedin_agent/server.py   >> "$LOG_DIR/linkedin.log"   2>&1 &
echo "linkedin_agent    iniciado (PID $!) — porta 8001"

python agents/instagram_agent/server.py  >> "$LOG_DIR/instagram.log"  2>&1 &
echo "instagram_agent   iniciado (PID $!) — porta 8002"

python agents/x_agent/server.py          >> "$LOG_DIR/x_agent.log"    2>&1 &
echo "x_agent           iniciado (PID $!) — porta 8003"

python agents/crypto_agent/server.py     >> "$LOG_DIR/crypto.log"     2>&1 &
echo "crypto_agent      iniciado (PID $!) — porta 8004"

python agents/visual_agent/server.py     >> "$LOG_DIR/visual.log"     2>&1 &
echo "visual_agent      iniciado (PID $!) — porta 8005"

python agents/research_engine/server.py  >> "$LOG_DIR/research.log"   2>&1 &
echo "research_engine   iniciado (PID $!) — porta 8006"

python agents/brand_image_agent/server.py >> "$LOG_DIR/brand.log"     2>&1 &
echo "brand_image_agent iniciado (PID $!) — porta 8007"

# Aguarda todos subirem
echo "Aguardando agentes iniciarem (5s)..."
sleep 5

# Verifica saúde de cada um
echo ""
echo "Health checks:"
for port in 8001 8002 8003 8004 8005 8006 8007; do
    status=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:$port/health)
    if [ "$status" = "200" ]; then
        echo "  porta $port — OK"
    else
        echo "  porta $port — FALHOU (HTTP $status)"
    fi
done

echo ""
echo "Iniciando gateway principal..."
python gateway.py
```

```bash
chmod +x start_all.sh
```

---

### FASE D — Criar plist para cada agente (launchd)

Criar pasta `~/agent_system/launchd/` com um plist por processo.

**Modelo de plist — substituir [AGENT_NAME], [PORT] e [CMD] para cada agente:**

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.marlyson.[AGENT_NAME]</string>
  
  <key>ProgramArguments</key>
  <array>
    <string>/Users/marlyson/agent_system/venv/bin/python</string>
    <string>/Users/marlyson/agent_system/agents/[AGENT_NAME]/server.py</string>
  </array>
  
  <key>WorkingDirectory</key>
  <string>/Users/marlyson/agent_system</string>
  
  <key>EnvironmentVariables</key>
  <dict>
    <key>ANTHROPIC_API_KEY</key><string>LOAD_FROM_ENV</string>
    <key>OPENAI_API_KEY</key><string>LOAD_FROM_ENV</string>
    <key>GEMINI_API_KEY</key><string>LOAD_FROM_ENV</string>
    <key>SUPABASE_URL</key><string>LOAD_FROM_ENV</string>
    <key>SUPABASE_KEY</key><string>LOAD_FROM_ENV</string>
    <key>TELEGRAM_BOT_TOKEN</key><string>LOAD_FROM_ENV</string>
  </dict>
  
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  
  <key>StandardOutPath</key>
  <string>/Users/marlyson/agent_system/logs/[AGENT_NAME].log</string>
  <key>StandardErrorPath</key>
  <string>/Users/marlyson/agent_system/logs/[AGENT_NAME].err</string>
  
  <key>ThrottleInterval</key>
  <integer>10</integer>
</dict>
</plist>
```

**IMPORTANTE sobre variáveis de ambiente no launchd:**
O launchd não carrega o `.env` automaticamente. Duas opções:

Opção A — Ler o .env dentro do server.py (já deve estar fazendo com dotenv):
```python
from dotenv import load_dotenv
load_dotenv('/Users/marlyson/agent_system/.env')
```

Opção B — Criar um wrapper shell que carrega o .env:
```bash
#!/bin/bash
# /Users/marlyson/agent_system/run_agent.sh [agent_name]
set -a
source /Users/marlyson/agent_system/.env
set +a
exec /Users/marlyson/agent_system/venv/bin/python \
     /Users/marlyson/agent_system/agents/$1/server.py
```

Verificar qual abordagem os server.py já usam e escolher a consistente.

**Criar plist para CADA agente:**
1. `com.marlyson.gateway.plist` → gateway.py
2. `com.marlyson.linkedin-agent.plist` → porta 8001
3. `com.marlyson.instagram-agent.plist` → porta 8002
4. `com.marlyson.x-agent.plist` → porta 8003
5. `com.marlyson.crypto-agent.plist` → porta 8004
6. `com.marlyson.visual-agent.plist` → porta 8005
7. `com.marlyson.research-engine.plist` → porta 8006
8. `com.marlyson.brand-image-agent.plist` → porta 8007

**Instalar todos os plist:**
```bash
# Copia para LaunchAgents
cp launchd/*.plist ~/Library/LaunchAgents/

# Carrega cada um
for f in ~/Library/LaunchAgents/com.marlyson.*.plist; do
    launchctl load "$f"
    echo "Carregado: $(basename $f)"
done

# Verifica status
launchctl list | grep marlyson
```

---

### FASE E — Criar watchdog.py (Camada 3 — auto-recuperação)

Criar `~/agent_system/watchdog.py`:

```python
"""
watchdog.py — Monitor de saúde dos agentes
Roda a cada 60 segundos via launchd.
Detecta falhas, loga no Supabase, alerta no Telegram.
Fase futura: chama Claude Code para auto-correção.
"""

import os
import time
import httpx
import logging
import subprocess
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

load_dotenv('/Users/marlyson/agent_system/.env')

AGENTS = {
    "linkedin_agent":    8001,
    "instagram_agent":   8002,
    "x_agent":           8003,
    "crypto_agent":      8004,
    "visual_agent":      8005,
    "research_engine":   8006,
    "brand_image_agent": 8007,
}

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
ALERT_CHAT_ID  = os.environ.get("AUTHORIZED_USERS", "").split(",")[0]

LOG_DIR = Path("/Users/marlyson/agent_system/logs")
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [watchdog] %(levelname)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "watchdog.log"),
        logging.StreamHandler(),
    ]
)

def check_agent(name: str, port: int) -> bool:
    try:
        r = httpx.get(f"http://localhost:{port}/health", timeout=5.0)
        return r.status_code == 200
    except Exception:
        return False

def get_last_error(name: str) -> str:
    err_file = LOG_DIR / f"{name}.err"
    if err_file.exists():
        lines = err_file.read_text().strip().split("\n")
        return "\n".join(lines[-10:])
    return "sem log de erro"

def send_telegram_alert(message: str):
    if not TELEGRAM_TOKEN or not ALERT_CHAT_ID:
        return
    try:
        httpx.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": ALERT_CHAT_ID, "text": message},
            timeout=10.0,
        )
    except Exception as e:
        logging.error(f"Falha ao enviar alerta Telegram: {e}")

def restart_agent(name: str):
    launchd_name = f"com.marlyson.{name.replace('_', '-')}"
    try:
        subprocess.run(["launchctl", "stop", launchd_name], check=False)
        time.sleep(2)
        subprocess.run(["launchctl", "start", launchd_name], check=False)
        logging.info(f"Agente {name} reiniciado via launchd")
        return True
    except Exception as e:
        logging.error(f"Falha ao reiniciar {name}: {e}")
        return False

def run_check():
    failed = []
    for name, port in AGENTS.items():
        healthy = check_agent(name, port)
        if not healthy:
            logging.warning(f"FALHA: {name} (porta {port}) não respondeu")
            failed.append(name)

            # Tenta reiniciar
            restarted = restart_agent(name)

            # Aguarda e verifica novamente
            time.sleep(5)
            recovered = check_agent(name, port)

            status = "recuperado" if recovered else "AINDA FORA"
            last_error = get_last_error(name)

            send_telegram_alert(
                f"WATCHDOG ALERTA\n"
                f"Agente: {name}\n"
                f"Status: {status}\n"
                f"Ultimo erro:\n{last_error[:300]}"
            )

            logging.info(f"{name}: {status}")

    if not failed:
        logging.info(f"Todos os agentes saudaveis — {datetime.now().strftime('%H:%M:%S')}")

if __name__ == "__main__":
    logging.info("Watchdog iniciado")
    while True:
        try:
            run_check()
        except Exception as e:
            logging.error(f"Erro no watchdog: {e}")
        time.sleep(60)
```

---

### FASE F — Validação final completa

Após todas as fases, validar:

```bash
# 1. Todos os processos rodando
launchctl list | grep marlyson

# 2. Todos os health checks OK
for port in 8001 8002 8003 8004 8005 8006 8007; do
    echo -n "porta $port: "
    curl -s http://localhost:$port/health | python3 -m json.tool
done

# 3. Gateway respondendo
curl -s http://localhost:8000/health 2>/dev/null || echo "gateway sem health endpoint"

# 4. Watchdog rodando
launchctl list | grep watchdog

# 5. amux mostrando todos os agentes
amux list

# 6. Dashboard amux atualizado
# Abrir http://192.168.2.131:8822 e verificar que todos aparecem como RUNNING
```

---

## ARQUITETURA FINAL ESPERADA

```
Mac dedicado (192.168.2.131)
│
├── amux dashboard (porta 8822)
│   └── mostra todos os 9 processos com status em tempo real
│
├── gateway.py              (porta 8000 / launchd)
│   └── recebe Telegram, roteia para agentes via HTTP
│
├── linkedin_agent/server.py    (porta 8001 / launchd)
├── instagram_agent/server.py   (porta 8002 / launchd)
├── x_agent/server.py           (porta 8003 / launchd)
├── crypto_agent/server.py      (porta 8004 / launchd)
├── visual_agent/server.py      (porta 8005 / launchd)
├── research_engine/server.py   (porta 8006 / launchd)
├── brand_image_agent/server.py (porta 8007 / launchd)
│
├── watchdog.py             (launchd / roda a cada 60s)
│   └── monitora saúde → reinicia → alerta Telegram
│
└── Supabase (cloud)
    └── agents.runs — log de cada execução
```

---

## COMO USAR ESTE ARQUIVO

```bash
# 1. Copia para o projeto
cp INFRA_CONTEXT.md ~/agent_system/INFRA_CONTEXT.md

# 2. Abre Claude Code
cd ~/agent_system && claude

# 3. Primeira mensagem para o Claude Code:
```

**Mensagem inicial para o Claude Code:**

```
Leia o arquivo INFRA_CONTEXT.md.

Execute a FASE A primeiro: verifique o estado atual do projeto
e me mostre o que já existe e o que falta antes de fazer qualquer
modificação.

Aguarde minha confirmação antes de passar para a FASE B.
```
