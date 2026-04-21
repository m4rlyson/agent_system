"""
gateway.py — Agente Principal
------------------------------
Roda 24/7 no Mac dedicado via launchd.
Recebe mensagens pelo Telegram, lê GATEWAY.md, e roteia para o agente correto.

Requisitos:
    pip install anthropic openai google-generativeai python-telegram-bot httpx python-pptx matplotlib

Variáveis de ambiente (.env):
    ANTHROPIC_API_KEY
    OPENAI_API_KEY
    GEMINI_API_KEY
    TELEGRAM_BOT_TOKEN
    AUTHORIZED_USERS=123456789,987654321   (Telegram user IDs separados por vírgula)
"""

import os
import asyncio
import logging
from pathlib import Path
from datetime import datetime

import time
import anthropic
from telegram import Update
from telegram.ext import Application, MessageHandler, ContextTypes, filters
from db import log_run, log_file, save_memory, get_memory, log_cost, save_content, add_task, monthly_cost_summary

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(Path(__file__).parent / "logs" / "gateway.log"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("gateway")

# ── Config ────────────────────────────────────────────────────────────────────
AGENTS_DIR       = Path(__file__).parent
TELEGRAM_TOKEN   = os.environ["TELEGRAM_BOT_TOKEN"]
ANTHROPIC_KEY    = os.environ["ANTHROPIC_API_KEY"]
AUTHORIZED_USERS = set(
    int(uid.strip())
    for uid in os.environ.get("AUTHORIZED_USERS", "").split(",")
    if uid.strip()
)

client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

# ── Leitura dos .md ───────────────────────────────────────────────────────────

def read_md(path: Path) -> str:
    """Lê um arquivo .md. Retorna string vazia se não existir."""
    return path.read_text(encoding="utf-8") if path.exists() else ""


def gateway_system_prompt() -> str:
    """Monta o system prompt do gateway a partir do GATEWAY.md."""
    gateway_md = read_md(AGENTS_DIR / "GATEWAY.md")
    return f"""
{gateway_md}

---
Data/hora atual: {datetime.now().strftime("%d/%m/%Y %H:%M")}

Você tem acesso às seguintes ferramentas:
- run_content_agent: gerar posts, artigos, textos
- run_image_agent: gerar imagens com DALL-E 3
- run_site_agent: alterações no site do Instituto
- run_trading_agent: monitoramento Binance e alertas
- run_builder_agent: criar um novo agente

Quando a intenção for clara, chame a ferramenta diretamente.
Quando houver ambiguidade, pergunte antes de agir.
Responda sempre em português brasileiro.
""".strip()


# ── Definição das ferramentas ─────────────────────────────────────────────────

TOOLS = [
    {
        "name": "run_content_agent",
        "description": "Gera posts, artigos ou textos para LinkedIn, Exame ou Instagram no tom e voz do Márlyson.",
        "input_schema": {
            "type": "object",
            "properties": {
                "canal":  {"type": "string", "enum": ["linkedin", "exame", "instagram"], "description": "Canal de destino"},
                "tema":   {"type": "string", "description": "Tema ou gancho do conteúdo"},
                "angulo": {"type": "string", "description": "Ângulo específico desejado (opcional)"},
            },
            "required": ["canal", "tema"],
        },
    },
    {
        "name": "run_image_agent",
        "description": "Gera uma imagem usando DALL-E 3 com o estilo visual correto para cada contexto.",
        "input_schema": {
            "type": "object",
            "properties": {
                "descricao": {"type": "string", "description": "O que deve aparecer na imagem"},
                "contexto":  {"type": "string", "enum": ["transfero", "instituto", "lumi", "pessoal"], "description": "Contexto de uso"},
                "formato":   {"type": "string", "enum": ["square", "landscape"], "description": "Formato da imagem"},
            },
            "required": ["descricao", "contexto"],
        },
    },
    {
        "name": "run_site_agent",
        "description": "Prepara alterações para o site changinglivesinstitute.com (Next.js/Vercel).",
        "input_schema": {
            "type": "object",
            "properties": {
                "instrucao": {"type": "string", "description": "O que deve ser alterado ou adicionado no site"},
            },
            "required": ["instrucao"],
        },
    },
    {
        "name": "run_trading_agent",
        "description": "Consulta status de pares monitorados na Binance ou configura um alerta.",
        "input_schema": {
            "type": "object",
            "properties": {
                "acao": {"type": "string", "enum": ["status", "alerta", "historico"], "description": "Tipo de consulta"},
                "par":  {"type": "string", "description": "Par de trading (ex: BTC/USDT)"},
            },
            "required": ["acao"],
        },
    },
    {
        "name": "run_builder_agent",
        "description": "Cria um novo agente especializado a partir de uma descrição em linguagem natural.",
        "input_schema": {
            "type": "object",
            "properties": {
                "nome":        {"type": "string", "description": "Nome do agente em snake_case"},
                "descricao":   {"type": "string", "description": "O que este agente deve fazer"},
                "modelo":      {"type": "string", "description": "Modelo de IA a usar (claude, gpt-4o, gemini-flash)"},
            },
            "required": ["nome", "descricao"],
        },
    },
]

# ── Execução das ferramentas ───────────────────────────────────────────────────

def execute_tool(name: str, inputs: dict) -> str:
    """Despacha a chamada para o agente correto e retorna o resultado."""
    try:
        if name == "run_content_agent":
            return _run_content_agent(**inputs)
        if name == "run_image_agent":
            return _run_image_agent(**inputs)
        if name == "run_site_agent":
            return _run_site_agent(**inputs)
        if name == "run_trading_agent":
            return _run_trading_agent(**inputs)
        if name == "run_builder_agent":
            return _run_builder_agent(**inputs)
        return f"Ferramenta desconhecida: {name}"
    except Exception as e:
        log.error(f"Erro em {name}: {e}")
        return f"Erro ao executar {name}: {str(e)}"


def _run_content_agent(canal: str, tema: str, angulo: str = "") -> str:
    config = read_md(AGENTS_DIR / "content_agent" / "content_agent.md")
    system = f"Você é um ghostwriter especializado.\n\n{config}"
    prompt = f"Canal: {canal}\nTema: {tema}" + (f"\nÂngulo: {angulo}" if angulo else "")

    import openai as oa
    oai = oa.OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    resp = oai.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": prompt},
        ],
        temperature=0.85,
    )
    result = resp.choices[0].message.content

    # Salva localmente
    out_dir = AGENTS_DIR / "outputs" / "content"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    out_path = out_dir / f"{canal}_{ts}.md"
    out_path.write_text(f"# {canal.upper()} — {tema}\n\n{result}", encoding="utf-8")

    # Salva no Supabase
    content_id = save_content(title=tema[:80], channel=canal, content=result, tags=[tema])
    log_cost("openai", "gpt-4o", "content_agent",
             tokens_in=len(prompt)//4, tokens_out=len(result)//4,
             cost_usd=round((len(prompt)+len(result))/4*0.000005, 6))
    save_memory("content_agent", "ultimo_tema", f"{canal}: {tema}")

    return f"✅ Conteúdo gerado (id: {content_id[:8]}...)\n\n{result[:400]}..."


def _run_image_agent(descricao: str, contexto: str, formato: str = "square") -> str:
    config = read_md(AGENTS_DIR / "image_agent" / "image_agent.md")

    # Monta prompt a partir do contexto e do .md
    size_map = {"square": "1024x1024", "landscape": "1792x1024"}
    size = size_map.get(formato, "1024x1024")

    import openai as oa
    oai = oa.OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    # Deixa Claude montar o prompt ideal baseado no config .md
    prompt_resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=512,
        system=f"Você cria prompts para DALL-E 3. Use o guia de estilo:\n\n{config}",
        messages=[{"role": "user", "content": f"Crie um prompt DALL-E 3 para: {descricao} (contexto: {contexto}, formato: {formato}). Retorne APENAS o prompt, sem explicações."}],
    )
    dalle_prompt = prompt_resp.content[0].text.strip()

    img_resp = oai.images.generate(
        model="dall-e-3",
        prompt=dalle_prompt,
        size=size,
        quality="standard",
        n=1,
    )
    url = img_resp.data[0].url

    # Baixa a imagem localmente
    import httpx
    out_dir = AGENTS_DIR / "outputs" / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    img_path = out_dir / f"{contexto}_{ts}.png"
    img_data = httpx.get(url).content
    img_path.write_bytes(img_data)

    return f"__IMAGE__:{img_path}"   # sinal para o gateway enviar como foto


def _run_site_agent(instrucao: str) -> str:
    config = read_md(AGENTS_DIR / "site_agent" / "site_agent.md")
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        system=f"Você é um desenvolvedor Next.js especialista no site do Changing Lives Institute.\n\n{config}",
        messages=[{"role": "user", "content": instrucao}],
    )
    result = resp.content[0].text

    out_dir = AGENTS_DIR / "outputs" / "site"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    (out_dir / f"site_{ts}.md").write_text(result, encoding="utf-8")

    return result


def _run_trading_agent(acao: str, par: str = "") -> str:
    config = read_md(AGENTS_DIR / "trading_agent" / "trading_agent.md")

    # Por enquanto retorna status do .md (integração Binance na próxima fase)
    if acao == "status":
        return f"📊 Status trading_agent\n\nFase: calibração local\nPares monitorados: ver trading_agent.md\n\nConfiguração completa em:\nagents/trading_agent/trading_agent.md"
    if acao == "historico":
        return "📋 Nenhuma operação registrada ainda. O agente está em modo de monitoramento."
    if acao == "alerta":
        return f"🔔 Para configurar alerta em {par or 'um par'}, edite trading_agent.md na seção 'Alertas configurados' e reinicie o agente."

    return "Ação não reconhecida. Use: status, alerta ou historico."


def _run_builder_agent(nome: str, descricao: str, modelo: str = "claude") -> str:
    """Cria um novo agente: pasta + agent.py + agent_name.md"""
    agent_dir = AGENTS_DIR / nome
    agent_dir.mkdir(parents=True, exist_ok=True)

    # Gera o .md de configuração do novo agente
    md_content = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        system="Você cria arquivos .md de configuração para agentes de IA. O formato deve incluir: Identidade, Modelo, Instruções de uso, e uma seção de Memória/Histórico vazia.",
        messages=[{"role": "user", "content": f"Crie o .md de configuração para um agente chamado '{nome}' que faz: {descricao}. Modelo preferido: {modelo}."}],
    ).content[0].text

    (agent_dir / f"{nome}.md").write_text(md_content, encoding="utf-8")

    # Gera o agent.py básico
    agent_code = f'''"""
{nome} — {descricao}
Criado automaticamente pelo builder_agent
"""

import os
from pathlib import Path
import anthropic

CONFIG_PATH = Path(__file__).parent / "{nome}.md"

def read_config() -> str:
    return CONFIG_PATH.read_text(encoding="utf-8") if CONFIG_PATH.exists() else ""

def run(instrucao: str) -> str:
    config = read_config()
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        system=f"Você é o {nome}.\\n\\n{{config}}",
        messages=[{{"role": "user", "content": instrucao}}],
    )
    return resp.content[0].text

if __name__ == "__main__":
    print(run(input("Instrução: ")))
'''
    (agent_dir / "agent.py").write_text(agent_code, encoding="utf-8")

    # Registra no GATEWAY.md
    gateway_path = AGENTS_DIR / "GATEWAY.md"
    gateway_content = gateway_path.read_text(encoding="utf-8")
    if nome not in gateway_content:
        new_line = f"| {nome} | {descricao} | {modelo} |"
        gateway_content = gateway_content.replace(
            "| builder_agent | cria novos agentes a partir de instruções em linguagem natural | Claude |",
            f"| builder_agent | cria novos agentes a partir de instruções em linguagem natural | Claude |\n{new_line}"
        )
        gateway_path.write_text(gateway_content, encoding="utf-8")

    return f"✅ Agente '{nome}' criado em agents/{nome}/\n• {nome}.md — configuração\n• agent.py — código base\n• Registrado no GATEWAY.md"


# ── Loop agentico ─────────────────────────────────────────────────────────────

def run_gateway(user_message: str, history: list[dict]) -> tuple[str, list[str]]:
    """Roda o loop agentico do gateway. Retorna (texto_resposta, arquivos_para_enviar)."""
    history.append({"role": "user", "content": user_message})
    files_to_send: list[str] = []

    while True:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            system=gateway_system_prompt(),
            tools=TOOLS,
            messages=history,
        )

        history.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            text = " ".join(
                b.text for b in response.content if hasattr(b, "text")
            )
            return text, files_to_send

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue

            log.info(f"Chamando ferramenta: {block.name} com {block.input}")
            raw = execute_tool(block.name, block.input)

            if raw.startswith("__IMAGE__:"):
                files_to_send.append(raw.replace("__IMAGE__:", ""))
                result_text = "Imagem gerada com sucesso."
            else:
                result_text = raw

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_text,
            })

        history.append({"role": "user", "content": tool_results})


# ── Telegram handler ──────────────────────────────────────────────────────────

conversations: dict[int, list[dict]] = {}

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id

    # Autenticação
    if AUTHORIZED_USERS and user_id not in AUTHORIZED_USERS:
        await update.message.reply_text("⛔ Acesso não autorizado.")
        log.warning(f"Acesso negado para user_id={user_id}")
        return

    text = update.message.text
    log.info(f"Mensagem de {user_id}: {text[:80]}")

    if chat_id not in conversations:
        conversations[chat_id] = []

    await context.bot.send_chat_action(chat_id=chat_id, action="typing")

    t0 = time.time()
    loop = asyncio.get_event_loop()
    try:
        reply, files = await loop.run_in_executor(
            None, run_gateway, text, conversations[chat_id]
        )
        duration_ms = int((time.time() - t0) * 1000)
        log_run("gateway", input=text, output=reply,
                model="claude-sonnet-4-6", status="success",
                duration_ms=duration_ms, trigger="telegram")
    except Exception as e:
        duration_ms = int((time.time() - t0) * 1000)
        log_run("gateway", input=text, error=str(e),
                model="claude-sonnet-4-6", status="error",
                duration_ms=duration_ms, trigger="telegram")
        await update.message.reply_text(f"❌ Erro interno: {str(e)[:200]}")
        return

    if reply.strip():
        await update.message.reply_text(reply)

    for fpath in files:
        p = Path(fpath)
        if p.exists():
            if p.suffix == ".png":
                await context.bot.send_photo(chat_id=chat_id, photo=open(p, "rb"))
                log_file("gateway", "image", p.name, str(p))
            else:
                await context.bot.send_document(chat_id=chat_id, document=open(p, "rb"), filename=p.name)
                log_file("gateway", p.suffix.lstrip("."), p.name, str(p))


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    # Garante que a pasta de logs existe
    (AGENTS_DIR / "logs").mkdir(exist_ok=True)
    (AGENTS_DIR / "outputs").mkdir(exist_ok=True)

    log.info("Gateway iniciando...")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    log.info("Gateway pronto. Aguardando mensagens no Telegram.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
