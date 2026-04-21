# REFATORAÇÃO — Isolamento de Agentes por Processo
# Para: Claude Code
# Pasta de trabalho: ~/agent_system
# Prioridade: não quebrar nada que funciona

---

## CONTEXTO ATUAL

### Arquitetura hoje (monolítica)
O sistema roda como um único processo Python:

```
python agent_telegram.py
    ├── instancia LinkedinAgent()
    ├── instancia InstagramAgent()
    ├── instancia XAgent()
    ├── instancia CryptoAgent()
    ├── instancia VisualAgent()
    ├── instancia ResearchEngine()
    └── instancia BrandImageAgent()
```

**Problema:** se o processo crasha, tudo para. Não é possível corrigir
um agente sem parar os demais. Não há visibilidade individual por agente.

### Infraestrutura de orquestração instalada
- **amux** instalado em `/usr/local/bin/amux`
- Dashboard rodando em `http://192.168.2.131:8822`
- amux detectou automaticamente as 8 pastas de agentes
- Cada agente tem sua pasta em `~/agent_system/agents/[nome]/`

### Stack técnico
- Python 3.9.6 com venv em `~/agent_system/venv`
- Telegram: `python-telegram-bot` 22.x
- Claude: `anthropic` SDK
- OpenAI: `openai` SDK
- Supabase: cliente já configurado em `db.py`
- `.env` com todas as chaves na raiz do projeto
- launchd para auto-start no boot do Mac

---

## OBJETIVO DA REFATORAÇÃO

Transformar a arquitetura monolítica em processos independentes:

```
ANTES:                          DEPOIS:
                                
python agent_telegram.py        python gateway.py          (processo 1)
  ├── LinkedinAgent()           python linkedin_agent.py   (processo 2)
  ├── InstagramAgent()          python instagram_agent.py  (processo 3)
  ├── XAgent()          →       python x_agent.py          (processo 4)
  ├── CryptoAgent()             python crypto_agent.py     (processo 5)
  ├── VisualAgent()             python visual_agent.py     (processo 6)
  ├── ResearchEngine()          python research_engine.py  (processo 7)
  └── BrandImageAgent()         python brand_image_agent.py (processo 8)
```

**Benefícios:**
- Um agente crasha → os outros continuam
- Corrige e reinicia um agente sem parar nenhum outro
- Cada agente visível individualmente no dashboard amux
- Base para o watchdog de auto-recuperação (Camada 2)

---

## MECANISMO DE COMUNICAÇÃO ENTRE PROCESSOS

Como os agentes hoje são classes Python no mesmo processo, ao separar
precisamos de um mecanismo para o gateway chamar os agentes.

### Opção recomendada: HTTP local (REST simples)

Cada agente expõe um servidor HTTP local em sua própria porta:

```
gateway.py          → porta 8000 (Telegram handler)
linkedin_agent.py   → porta 8001
instagram_agent.py  → porta 8002
x_agent.py          → porta 8003
crypto_agent.py     → porta 8004
visual_agent.py     → porta 8005
research_engine.py  → porta 8006
brand_image_agent.py → porta 8007
```

O gateway chama os agentes via HTTP interno:
```python
# gateway.py — ao invés de: result = linkedin_agent.run(payload)
# passa a ser:
import httpx
result = httpx.post("http://localhost:8001/run", json=payload).json()
```

Cada agente recebe POST em `/run`, processa, retorna JSON.

### Estrutura de cada agente como servidor

```python
# agents/linkedin_agent/server.py
from fastapi import FastAPI
from agents.linkedin_agent.agent import LinkedinAgent
import uvicorn

app = FastAPI()
agent = LinkedinAgent()

@app.post("/run")
def run(payload: dict):
    return agent.run(payload)

@app.get("/health")
def health():
    return {"status": "ok", "agent": "linkedin_agent"}

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8001)
```

---

## INSTRUÇÕES PARA O CLAUDE CODE

### Passo 1 — Leitura obrigatória antes de qualquer mudança
Leia TODOS estes arquivos antes de escrever uma linha:
- `agent_telegram.py` — gateway atual completo
- `agents/linkedin_agent/agent.py`
- `agents/instagram_agent/agent.py`
- `agents/x_agent/agent.py`
- `agents/crypto_agent/agent.py`
- `agents/visual_agent/agent.py`
- `agents/research_engine/agent.py`
- `agents/brand_image_agent/agent.py`
- `orchestrator.py`
- `db.py`
- `.env` (apenas nomes das variáveis, não os valores)

Após ler, mostre um resumo do que cada agente faz e quais métodos/actions
expõe antes de fazer qualquer alteração.

### Passo 2 — Instalar dependências necessárias
```bash
source venv/bin/activate
pip install fastapi uvicorn httpx
```

### Passo 3 — Criar server.py para cada agente
Para cada agente em `agents/[nome]/`, criar um `server.py` que:
1. Importa a classe do agente existente (NÃO modifica agent.py)
2. Cria um FastAPI app
3. Expõe POST `/run` que chama `agent.run(payload)`
4. Expõe GET `/health` que retorna status
5. Roda em uvicorn na porta designada

Mapeamento de portas:
- linkedin_agent → 8001
- instagram_agent → 8002
- x_agent → 8003
- crypto_agent → 8004
- visual_agent → 8005
- research_engine → 8006
- brand_image_agent → 8007

### Passo 4 — Criar gateway.py (novo agent_telegram.py)
Criar `gateway.py` que:
1. Mantém TODO o código Telegram existente (handlers, menus, botões, approval flows)
2. Substitui instanciação direta das classes por chamadas HTTP
3. Mantém fallback: se agente HTTP não responder → tenta instanciar local como antes
4. Mantém toda a lógica de roteamento por keywords existente
5. Mantém os schedulers (crypto, research, x_calendar)

Padrão de chamada HTTP com fallback:
```python
async def call_agent(port: int, payload: dict, fallback_fn=None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"http://localhost:{port}/run", json=payload)
            return resp.json()
    except Exception as e:
        logging.warning(f"Agente na porta {port} não respondeu: {e}")
        if fallback_fn:
            return fallback_fn(payload)
        return {"status": "error", "payload": {"error": str(e)}}
```

### Passo 5 — Criar run_agents.sh
Script para iniciar todos os agentes de uma vez:
```bash
#!/bin/bash
# run_agents.sh — inicia todos os agentes em background
cd /Users/marlyson/agent_system
source venv/bin/activate

python agents/linkedin_agent/server.py &
python agents/instagram_agent/server.py &
python agents/x_agent/server.py &
python agents/crypto_agent/server.py &
python agents/visual_agent/server.py &
python agents/research_engine/server.py &
python agents/brand_image_agent/server.py &

echo "Aguardando agentes iniciarem..."
sleep 3

python gateway.py
```

### Passo 6 — Criar plist para cada processo (launchd)
Para cada agente, criar um arquivo plist em `~/Library/LaunchAgents/`:
- `com.marlyson.gateway.plist`
- `com.marlyson.linkedin_agent.plist`
- `com.marlyson.instagram_agent.plist`
- `com.marlyson.x_agent.plist`
- `com.marlyson.crypto_agent.plist`
- `com.marlyson.visual_agent.plist`
- `com.marlyson.research_engine.plist`
- `com.marlyson.brand_image_agent.plist`

Cada plist deve ter:
- `KeepAlive: true` (restart automático)
- `RunAtLoad: true` (inicia no boot)
- `EnvironmentVariables` com as chaves do .env
- `StandardOutPath` e `StandardErrorPath` para logs individuais

### Passo 7 — Registrar no amux
Após criar os server.py, registrar cada agente no amux:
```bash
amux register linkedin_agent --dir ~/agent_system --cmd "source venv/bin/activate && python agents/linkedin_agent/server.py"
amux register instagram_agent --dir ~/agent_system --cmd "source venv/bin/activate && python agents/instagram_agent/server.py"
# ... etc para cada agente
```

### Passo 8 — Testar antes de declarar sucesso
Para cada agente criado:
```bash
# Inicia o agente
python agents/linkedin_agent/server.py &

# Testa o health check
curl http://localhost:8001/health

# Testa uma chamada real
curl -X POST http://localhost:8001/run \
  -H "Content-Type: application/json" \
  -d '{"action": "post", "topic": "teste de integração"}'
```

Só marca como concluído quando o health check de TODOS os agentes retornar 200.

---

## REGRAS CRÍTICAS — NÃO QUEBRAR

1. **NÃO modifique agent.py de nenhum agente** — apenas crie server.py ao lado
2. **Mantenha agent_telegram.py intacto** — gateway.py é uma cópia evoluída
3. **Fallback obrigatório** — se HTTP falhar, chama o agente local como antes
4. **Schedulers continuam no gateway** — crypto_agent, research_engine e x_agent
   têm schedulers automáticos que devem continuar rodando no processo do gateway
5. **Approval flows do X** — o fluxo de aprovação com botões inline deve funcionar igual
6. **Supabase** — integração já existente deve ser mantida em todos os processos
7. **dotenv** — cada server.py deve carregar o .env da raiz: `load_dotenv('/Users/marlyson/agent_system/.env')`

---

## ORDEM DE EXECUÇÃO SEGURA

Execute nesta ordem para não quebrar nada:

1. Leia todos os arquivos (Passo 1)
2. Instale dependências (Passo 2)
3. Crie server.py para UM agente (começa com linkedin_agent)
4. Teste esse agente isoladamente
5. Só depois crie os demais server.py
6. Crie gateway.py com fallback
7. Teste gateway.py SEM desligar agent_telegram.py
8. Só desligue agent_telegram.py quando gateway.py estiver 100%
9. Crie os plist e registre no amux
10. Valide que tudo reinicia após `sudo reboot`

---

## ESTRUTURA FINAL ESPERADA

```
~/agent_system/
├── .env
├── agent_telegram.py          ← MANTIDO (backup de segurança)
├── gateway.py                 ← NOVO (substitui agent_telegram.py)
├── run_agents.sh              ← NOVO (inicia tudo de uma vez)
├── db.py
├── orchestrator.py
├── watchdog.py                ← PRÓXIMA FASE (não criar agora)
│
├── agents/
│   ├── linkedin_agent/
│   │   ├── agent.py           ← INTOCADO
│   │   ├── server.py          ← NOVO
│   │   └── linkedin_agent.md
│   ├── instagram_agent/
│   │   ├── agent.py           ← INTOCADO
│   │   ├── server.py          ← NOVO
│   │   └── instagram_agent.md
│   ├── x_agent/
│   │   ├── agent.py           ← INTOCADO
│   │   ├── server.py          ← NOVO
│   │   └── x_agent.md
│   ├── crypto_agent/
│   │   ├── agent.py           ← INTOCADO
│   │   ├── server.py          ← NOVO
│   │   └── crypto_agent.md
│   ├── visual_agent/
│   │   ├── agent.py           ← INTOCADO
│   │   ├── server.py          ← NOVO
│   │   └── visual_agent.md
│   ├── research_engine/
│   │   ├── agent.py           ← INTOCADO
│   │   ├── server.py          ← NOVO
│   │   └── research_engine.md
│   └── brand_image_agent/
│       ├── agent.py           ← INTOCADO
│       ├── server.py          ← NOVO
│       └── brand_image_agent.md
│
└── launchd/
    ├── com.marlyson.gateway.plist
    ├── com.marlyson.linkedin_agent.plist
    ├── com.marlyson.instagram_agent.plist
    ├── com.marlyson.x_agent.plist
    ├── com.marlyson.crypto_agent.plist
    ├── com.marlyson.visual_agent.plist
    ├── com.marlyson.research_engine.plist
    └── com.marlyson.brand_image_agent.plist
```

---

## COMO USAR ESTE ARQUIVO

1. Copie para `~/agent_system/REFACTOR_CONTEXT.md`
2. Abra Claude Code: `cd ~/agent_system && claude`
3. Primeira mensagem:
   "Leia o arquivo REFACTOR_CONTEXT.md. Depois execute o Passo 1:
   leia todos os arquivos listados e me mostre o resumo do que cada
   agente faz antes de qualquer modificação. Aguarde minha confirmação."
