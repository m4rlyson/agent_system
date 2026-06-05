"""
watchdog.py — Monitor de saúde dos agentes (Camada 3 — auto-recuperação)

Roda continuamente via launchd. A cada 60 segundos:
  1. Verifica o /health de cada agente via HTTP
  2. Se falhar → tenta reiniciar a sessão tmux correspondente
  3. Verifica novamente após 10s
  4. Envia alerta no Telegram (independente de recuperar ou não)
  5. Loga tudo em logs/watchdog.log

Variáveis usadas:
  TELEGRAM_BOT_TOKEN   — token do bot
  AUTHORIZED_USERS     — IDs separados por vírgula; usa o primeiro como chat_id do alerta
  (fallback: TELEGRAM_X_GROUP_ID se AUTHORIZED_USERS não definido)
"""

import os
import sys
import time
import httpx
import logging
import subprocess
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

load_dotenv('/Users/marlyson/agentic-workflows/content/agent_system/.env')

# ── Configuração ────────────────────────────────────────────────────────────────

AGENT_DIR = Path('/Users/marlyson/agentic-workflows/content/agent_system')
LOG_DIR   = AGENT_DIR / 'logs'
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [watchdog] %(levelname)s: %(message)s',
    handlers=[
        logging.FileHandler(LOG_DIR / 'watchdog.log'),
        logging.StreamHandler(sys.stdout),
    ],
)
# Silence httpx's per-request INFO logs — só queremos ver falhas
logging.getLogger('httpx').setLevel(logging.WARNING)
log = logging.getLogger('watchdog')

LUMI_DIR = Path('/Users/marlyson/agentic-workflows/content/lumi-agent')

# Agentes: nome → (porta, nome_da_sessao_tmux)
AGENTS = {
    'linkedin_agent':    (8001, 'linkedin-agent'),
    'instagram_agent':   (8002, 'instagram-agent'),
    'x_agent':           (8003, 'x-agent'),
    'crypto_agent':      (8004, 'crypto-agent'),
    'visual_agent':      (8005, 'visual-agent'),
    'research_engine':   (8006, 'research-engine'),
    'brand_image_agent': (8007, 'brand-image-agent'),
    'lumi_agent':        (8008, 'lumi-agent'),
}

# Comando de cada agente para reiniciar no tmux
AGENT_CMD = {
    'linkedin_agent':    'python agents/linkedin_agent/server.py',
    'instagram_agent':   'python agents/instagram_agent/server.py',
    'x_agent':           'python agents/x_agent/server.py',
    'crypto_agent':      'python agents/crypto_agent/server.py',
    'visual_agent':      'python agents/visual_agent/server.py',
    'research_engine':   'python agents/research_engine/server.py',
    'brand_image_agent': 'python agents/brand_image_agent/server.py',
    'lumi_agent':        'npx tsx src/bot.ts',
}

# Metadados específicos por agente (override do comportamento padrão)
# cwd: diretório de trabalho (padrão: AGENT_DIR)
# use_venv: se deve ativar o venv Python (padrão: True)
AGENT_META: dict[str, dict] = {
    'lumi_agent': {
        'cwd':      str(LUMI_DIR),
        'use_venv': False,
    },
}

VENV = str(AGENT_DIR / 'venv/bin/activate')

TELEGRAM_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
# Alert target: primeiro user autorizado, ou grupo crypto como fallback
_auth_users = os.environ.get('AUTHORIZED_USERS', '')
ALERT_CHAT_ID = (
    _auth_users.split(',')[0].strip()
    if _auth_users
    else os.environ.get('TELEGRAM_CRYPTO_GROUP_ID', '')
)

CHECK_INTERVAL   = 60   # segundos entre ciclos completos
RESTART_WAIT     = 10   # segundos após restart antes de re-verificar
HEALTH_TIMEOUT   = 5.0  # timeout por health check

# Rastreia falhas consecutivas para evitar spam de alertas
_consecutive_failures: dict[str, int] = {name: 0 for name in AGENTS}  # auto-populated
ALERT_AFTER_FAILURES = 1   # alerta na primeira falha (ajuste se quiser menos ruído)


# ── Funções principais ──────────────────────────────────────────────────────────

def check_health(name: str, port: int) -> bool:
    """Retorna True se o agente responder 200 em /health."""
    try:
        r = httpx.get(f'http://localhost:{port}/health', timeout=HEALTH_TIMEOUT)
        return r.status_code == 200
    except Exception:
        return False


def get_last_error(name: str) -> str:
    """Últimas 10 linhas do log de erro do agente."""
    for suffix in ('.error.log', '.err', '.log'):
        err_file = LOG_DIR / f'{name}{suffix}'
        if err_file.exists():
            lines = err_file.read_text(errors='replace').strip().splitlines()
            return '\n'.join(lines[-10:]) if lines else '(log vazio)'
    return '(sem log de erro)'


def restart_agent(name: str, tmux_session: str) -> bool:
    """
    Reinicia o agente matando e recriando a sessão tmux.
    Retorna True se o comando de restart foi executado sem erro.
    Suporta agentes Python (venv) e Node.js (npx) via AGENT_META.
    """
    cmd  = AGENT_CMD[name]
    meta = AGENT_META.get(name, {})
    cwd  = meta.get('cwd', str(AGENT_DIR))
    use_venv = meta.get('use_venv', True)

    if use_venv:
        full_cmd = f'source {VENV} && {cmd} 2>&1 | tee -a {LOG_DIR}/{tmux_session}.log'
    else:
        full_cmd = f'{cmd} 2>&1 | tee -a {LOG_DIR}/{tmux_session}.log'

    try:
        # Mata a sessão antiga (se existir)
        subprocess.run(
            ['tmux', 'kill-session', '-t', tmux_session],
            capture_output=True, timeout=5,
        )
        time.sleep(1)

        # Cria nova sessão
        subprocess.run(
            ['tmux', 'new-session', '-d', '-s', tmux_session, '-c', cwd, full_cmd],
            check=True, capture_output=True, timeout=10,
        )
        log.info(f'[{name}] sessão tmux "{tmux_session}" reiniciada')
        return True
    except Exception as e:
        log.error(f'[{name}] falha ao reiniciar sessão tmux "{tmux_session}": {e}')
        return False


def send_telegram_alert(message: str) -> None:
    """Envia mensagem de alerta no Telegram."""
    if not TELEGRAM_TOKEN or not ALERT_CHAT_ID:
        log.warning('Alerta Telegram não configurado (TELEGRAM_BOT_TOKEN ou AUTHORIZED_USERS ausente)')
        return
    try:
        httpx.post(
            f'https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage',
            json={'chat_id': ALERT_CHAT_ID, 'text': message, 'parse_mode': 'Markdown'},
            timeout=10.0,
        )
    except Exception as e:
        log.error(f'Falha ao enviar alerta Telegram: {e}')


def run_cycle() -> None:
    """Um ciclo completo de health checks."""
    failed_agents = []

    for name, (port, tmux_session) in AGENTS.items():
        healthy = check_health(name, port)

        if healthy:
            if _consecutive_failures[name] > 0:
                log.info(f'[{name}] recuperado após {_consecutive_failures[name]} falha(s)')
                send_telegram_alert(
                    f'✅ *WATCHDOG — Recuperado*\n'
                    f'Agente: `{name}` (porta {port})\n'
                    f'Status: online novamente'
                )
            _consecutive_failures[name] = 0
            continue

        # Agente não respondeu
        _consecutive_failures[name] += 1
        failures = _consecutive_failures[name]
        log.warning(f'[{name}] NÃO respondeu — falha #{failures} (porta {port})')
        failed_agents.append(name)

        # Tenta reiniciar
        restarted = restart_agent(name, tmux_session)

        # Aguarda e verifica novamente
        time.sleep(RESTART_WAIT)
        recovered = check_health(name, port)

        status_icon = '✅' if recovered else '❌'
        status_text = 'recuperado' if recovered else 'AINDA FORA'
        log.info(f'[{name}] pós-restart: {status_text}')

        # Alerta a partir da N-ésima falha consecutiva
        if failures >= ALERT_AFTER_FAILURES:
            last_err = get_last_error(name)
            send_telegram_alert(
                f'🚨 *WATCHDOG ALERTA*\n'
                f'Agente: `{name}` (porta {port})\n'
                f'Falhas consecutivas: {failures}\n'
                f'Status pós-restart: {status_icon} {status_text}\n\n'
                f'```\n{last_err[-400:]}\n```'
            )

    if not failed_agents:
        log.info(f'Todos os agentes saudáveis — {datetime.now().strftime("%H:%M:%S")}')


# ── Entry point ──────────────────────────────────────────────────────────────────

def main():
    log.info('=' * 60)
    log.info('Watchdog iniciado')
    log.info(f'Monitorando {len(AGENTS)} agentes a cada {CHECK_INTERVAL}s')
    log.info(f'Alert chat_id: {ALERT_CHAT_ID or "(não configurado)"}')
    log.info('=' * 60)

    while True:
        try:
            run_cycle()
        except Exception as e:
            log.error(f'Erro inesperado no ciclo: {e}')
        time.sleep(CHECK_INTERVAL)


if __name__ == '__main__':
    main()
