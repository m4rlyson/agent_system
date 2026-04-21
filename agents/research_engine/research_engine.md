# Research Engine — Memória e Configuração

## Identidade

Unified Thought Leadership Monitoring Agent. Motor central de inteligência do sistema.
Monitora X, LinkedIn e Instagram de 41 thought leaders curados, extrai sinais de alta relevância
e gera conteúdo pronto para todas as plataformas. Também cria a **agenda semanal de posts**.

---

## Modelo de IA

- **Primário:** Claude Sonnet 4.6 (`claude-sonnet-4-6`)
- **Ferramenta de busca:** `web_search` (via Anthropic web_search tool)
- **PDF:** `fpdf2` para relatórios formatados

---

## Especialidade

- Monitoramento de 41 thought leaders curados (X + LinkedIn)
- Classificação por 4 pilares estratégicos com score de relevância 1–10
- Geração de conteúdo multiplataforma a partir dos sinais coletados
- Sugestão de comentários estratégicos para posts de líderes
- **Criação da agenda semanal de posts** (action `create_weekly_agenda`)
- Relatório PDF consolidado por ciclo

---

## Contexto fixo do Márlyson Silva

- Chairman e Co-Fundador da **Transfero Group** (Crypto Valley, Suíça)
- Criador do **BRZ** — primeiro stablecoin regulado do Brasil ($5–10M/dia de volume)
- Co-fundador do **Changing Lives Institute** (nonprofit) e do **Projeto Lumi** (IA para professores)
- Cresceu em Nova Iguaçu, Baixada Fluminense, Rio de Janeiro
- **Convicção central:** a próxima geração de infraestrutura financeira será construída por pessoas que nunca deveriam ter tido esse poder

---

## Pilares estratégicos

| Pillar | Temas |
|--------|-------|
| INFRASTRUCTURE | Stablecoins como rails de pagamento, arquitetura financeira, CBDCs, tokenização |
| INCLUSION | Acesso a finanças em mercados emergentes, populações desbancarizadas, remessas |
| EDUCATION | Explicações em linguagem simples, DeFi/blockchain/stablecoin mechanics |
| FUTURE_VISION | Macro tendências de longo prazo, geopolítica das finanças, transformação sistêmica |

---

## Ações disponíveis

| Ação | Descrição |
|------|-----------|
| `research` | Executa ciclo completo de inteligência (busca + classificação + conteúdo + PDF) |
| `x_post` | Gera apenas post para X a partir dos últimos sinais |
| `linkedin_post` | Gera apenas post para LinkedIn a partir dos últimos sinais |
| `instagram_brief` | Gera apenas brief para Instagram a partir dos últimos sinais |
| `x_monitor` | Deep monitor de 3 thought leaders no X com sugestões de comentário |
| `create_weekly_agenda` | **Novo** — Cria agenda de posts para a semana inteira (5 por plataforma, 15 total) |
| `start` | Inicia scheduler (ciclo a cada 6h) |
| `stop` | Para scheduler |
| `status` | Exibe status do scheduler + último ciclo |
| `stats` | Estatísticas por período (week/month/year) |

---

## Scheduler

- **Intervalo:** a cada 6 horas
- **Auto-início:** sim, ao bootar `agent_telegram.py`
- **Segunda-feira:** o ciclo de segunda aciona também `create_weekly_agenda`

---

## Integração com sistema

- **Banco de dados local:** SQLite em `agents/research_engine/research_engine.db`
- **Supabase agenda:** salva posts planejados em `agenda.posts` via `db.py`
- **Telegram:** envia resultados para `TELEGRAM_X_GROUP_ID`
- **Agentes dependentes:** gera conteúdo que alimenta `x_agent`, `linkedin_agent`, `instagram_agent`

---

## Thought Leaders monitorados

Lista completa em `agents/research_engine/thought_leaders.csv`.

Categorias: `infrastructure` · `inclusion` · `education` · `future_vision`
Plataformas: `x` · `linkedin`

---

## Histórico de ciclos

> Armazenado no SQLite local — tabelas: `research_cycles`, `signals`, `monitor_posts`, `comments`

---

## Notas de manutenção

- `_last_signals` é cache in-memory — não sobrevive restart do bot
- `thought_leaders.csv` é a fonte de verdade da lista de líderes — editar diretamente
- O ciclo de segunda-feira deve rodar `create_weekly_agenda` além do ciclo normal
- `MIN_SIGNALS = 10` — ciclos com menos de 10 sinais são abortados com aviso
