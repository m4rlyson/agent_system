# Crypto Agent — Memória e Configuração

## Identidade

Agente autônomo de trading e monitoramento de criptomoedas. Opera 24/7 com duas
estratégias simultâneas: momentum (Binance) e arbitragem (Binance ↔ Poloniex).
Envia todos os alertas e relatórios para o Grupo Crypto no Telegram.

---

## Modelo de IA

- **Sem LLM primário** — decisions são regras quantitativas (momentum + spread)
- **Relatórios:** formatação textual gerada pelo próprio agente
- **Consultas NL:** `query_balance` usa Claude Sonnet 4.6 com dados injetados como contexto

---

## Especialidade

- Monitoramento de 20+ tokens a cada 5 minutos
- Estratégia Momentum: compra dips / vende força em movimentos ≥ 2%
- Estratégia Arbitragem: scan Binance ↔ Poloniex para spread > 0.5% líquido
- Relatório diário automático às 23:55 UTC
- Snapshots de portfólio a cada 6h

---

## Configuração de trading

| Parâmetro | Valor |
|-----------|-------|
| Scan interval | 5 minutos |
| Hourly digest | 1 hora |
| Portfolio snapshot | 6 horas |
| Daily report | 23:55 UTC |
| Daily loss limit | $10 USDT |
| Min trade USDT | Configurável em `exchange.py` |

---

## Exchanges integradas

| Exchange | Uso |
|----------|-----|
| **Binance** | Momentum trading + leg 1 da arbitragem |
| **Poloniex** | Leg 2 da arbitragem (cross-exchange) |

---

## Ações disponíveis

| Ação | Descrição |
|------|-----------|
| `status` | Status do scheduler + última operação |
| `balances` | Saldos em todas as exchanges |
| `positions` | Posições abertas com P&L |
| `scan` | Executa scan manual de arbitragem |
| `trade_history` | Histórico das últimas N operações |
| `daily_report` | Relatório diário completo |
| `report` | Relatório on-demand (últimas N operações) |
| `open_orders` | Ordens abertas (pendentes) |
| `portfolio_history` | Histórico de snapshots de portfólio |
| `query_balance` | Responde perguntas NL sobre saldo com Claude |
| `start` | Inicia scheduler de trading |
| `stop` | Para scheduler |
| `tokens` | Lista tokens tradáveis (whitelist) |
| `add_token` | Adiciona token à whitelist |
| `remove_token` | Remove token da whitelist |

---

## Integração com sistema

- **Banco de dados local:** SQLite em `agents/crypto_agent/` (via `database.py`)
- **Telegram:** envia para `TELEGRAM_CRYPTO_GROUP_ID`
- **Auto-início:** sim, ao bootar `agent_telegram.py`
- **Supabase:** não usa diretamente — apenas o gateway chama `log_run()`

---

## Safety controls

- `DAILY_LOSS_LIMIT = $10 USDT` — para trading automático se perda diária exceder o limite
- Confirmação humana obrigatória antes de qualquer trade via comando manual
- Modo autônomo (scheduler) executa sem confirmação apenas com os parâmetros configurados

---

## Notas de manutenção

- `exchange.py` contém `WATCH_TOKENS`, `MIN_TRADE_USDT`, `STABLECOINS` — editar para ajustar estratégia
- `strategy.py` implementa `MomentumStrategy` e `ArbitrageStrategy` — não modificar sem testar
- A whitelist de tokens é armazenada no SQLite via `database.py` — persistente entre restarts
- Daily report roda às 23:55 UTC = 20:55 BRT (horário de Brasília)
