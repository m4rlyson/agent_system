# CONTEXTO DO PROJETO — Sistema de Agentes IA
# Para: Claude Code
# Pasta de trabalho: ~/agent_system

---

## QUEM É O USUÁRIO

Márlyson Silva — Chairman e Co-Fundador da Transfero Group (Crypto Valley, Suíça).
Criador do BRZ (primeiro stablecoin regulado do Brasil).
Co-fundador do Changing Lives Institute (nonprofit) e do Projeto Lumi (IA para professores).
Colunista da Exame, speaker TEDx e Web Summit. Membro YPO e IDEA.
Baseado no Rio de Janeiro, origem em Nova Iguaçu (Baixada Fluminense).

---

## O QUE JÁ FOI CONSTRUÍDO

### Infraestrutura base
- Pasta de trabalho: `~/agent_system`
- Python 3.9.6 com venv em `~/agent_system/venv`
- Dependências instaladas: anthropic, openai, python-telegram-bot, supabase, httpx, python-pptx, matplotlib, python-dotenv
- Arquivo `.env` configurado com todas as chaves de API

### Banco de dados — Supabase
Schema `marlyson-hub` já aplicado com os seguintes schemas:
- `agents` — logs de execução (runs), memória persistente (memory), custos de API (api_costs), arquivos gerados (files)
- `personal` — tarefas, agenda, notas, aparições na mídia
- `trading` — posições Binance, alertas, snapshots de preço
- `nextleap` — projetos Transfero, pipeline de contatos, conteúdo publicado
- `changinglives` — programas, doações, beneficiários, parceiros, métricas de impacto
- `lumi` — professores, sessões de uso, planos de aula, feedback, waitlist

Arquivo `db.py` criado na raiz do projeto com funções centralizadas:
- `log_run()` — registra cada execução de agente
- `save_memory()` / `get_memory()` — memória persistente por agente
- `log_cost()` — rastreia custos por provider/modelo
- `save_content()` — salva conteúdo gerado no schema nextleap

### Agente principal — agent_telegram.py
Arquivo existente com roteamento por keywords para os seguintes agentes:
- `research_engine` — inteligência de mercado, monitoramento de thought leaders
- `x_agent` — calendário de conteúdo, geração e posting no X/Twitter
- `linkedin_agent` — geração de posts LinkedIn on-demand
- `instagram_agent` — briefs de conteúdo Instagram on-demand
- `visual_agent` — geração de imagens DALL-E 3 por plataforma
- `crypto_agent` — trading Binance, balances, posições, relatórios
- `orchestrator` — criação e gestão de agentes via linguagem natural

Já foi feita integração parcial com Supabase neste arquivo:
- Import com fallback seguro (não quebra se Supabase estiver fora)
- `log_run()` chamado ao final de cada mensagem respondida
- `log_run()` chamado em caso de erro/billing

### Arquitetura de 3 camadas (CLAUDE.md / AGENTS.md / CLAUDE_AGENTS.md)
Documentação de arquitetura criada definindo:
- Layer 1 (CLAUDE.md): Directive — identidade e regras do sistema
- Layer 2 (AGENTS.md): Orchestration — pipeline de decisão
- Layer 3 (CLAUDE_AGENTS.md): Execution — template e scaffolding de agentes

### Distribuição de modelos por agente
| Agente | Modelo | Motivo |
|---|---|---|
| gateway/orchestrator | Claude Sonnet 4.6 | raciocínio, roteamento |
| linkedin_agent | GPT-4o | tom específico, geração de texto |
| instagram_agent | GPT-4o | briefs criativos |
| x_agent | Claude Sonnet 4.6 | calendário, threads |
| visual_agent | DALL-E 3 | geração de imagens |
| crypto_agent | Gemini Flash | velocidade, custo baixo, 24/7 |
| research_engine | Claude Sonnet 4.6 | análise profunda |

---

## O QUE FOI SOLICITADO AGORA

### Objetivo geral
Automatizar completamente o ciclo de criação e publicação de conteúdo nas redes sociais,
com aprovação humana via Telegram antes de publicar.

### Tarefas específicas solicitadas

**1. Acesso e edição direta dos arquivos**
Claude Code deve ler, entender e editar os arquivos existentes sem quebrar funcionalidades.

**2. Novo schema no Supabase — Agenda de Postagens**
Criar schema `agenda` com tabelas separadas por plataforma (X, LinkedIn, Instagram)
para armazenar posts planejados, status de aprovação, data de publicação e link do post.

**3. Fluxo semanal automatizado**
- Segunda-feira: `research_engine` avalia o mercado/tendências e cria a agenda da semana
- Registra os posts planejados no Supabase (schema `agenda`), separados por plataforma
- Cada post deve ter: tema, rascunho de texto, plataforma, data sugerida, status = 'draft'

**4. Fluxo diário de publicação (toda manhã)**
Para cada plataforma (X, LinkedIn, Instagram):
1. Agente verifica agenda do dia no Supabase
2. Valida o texto do post
3. Solicita geração de imagem ao `visual_agent` para a plataforma correspondente
4. Envia post para aprovação no **grupo Telegram da respectiva plataforma**
   - Grupo X: aprovação de tweets/threads
   - Grupo LinkedIn: aprovação de posts profissionais
   - Grupo Instagram: aprovação de briefs + imagem
5. Aguarda confirmação (botão ✅ Aprovar / ❌ Rejeitar)
6. Após aprovação: publica o conteúdo na plataforma

**5. Atualização do Supabase após publicação**
Atualizar o registro na tabela com:
- `status`: 'approved' | 'rejected' | 'published'
- `approved_at`: timestamp da aprovação
- `published_at`: timestamp da publicação
- `post_url`: link do post publicado (quando disponível)
- `content_posted`: texto final publicado (sem imagem para não sobrecarregar)

**6. Grupos Telegram configurados**
- Um grupo por plataforma (X, LinkedIn, Instagram já existem)
- Os CHAT_IDs dos grupos precisam ser mapeados do .env

**7. Arquivos .md para cada agente**
Criar/atualizar o `.md` de memória e configuração de cada agente com:
- Identidade e especialidade do agente
- Modelo de IA usado
- Tom e regras específicas por plataforma
- Contexto fixo sobre o Márlyson
- Histórico de temas (atualizado automaticamente)

---

## ESTRUTURA DE ARQUIVOS ESPERADA APÓS O TRABALHO

```
~/agent_system/
├── .env                          ← chaves de API + CHAT IDs dos grupos Telegram
├── agent_telegram.py             ← gateway principal (já existe, precisa de updates)
├── db.py                         ← cliente Supabase centralizado (já existe)
├── GATEWAY.md                    ← memória do agente principal
├── orchestrator.py               ← runtime de orquestração (já existe)
│
├── agents/
│   ├── linkedin_agent/
│   │   ├── agent.py              ← já existe
│   │   └── linkedin_agent.md     ← CRIAR/ATUALIZAR
│   ├── instagram_agent/
│   │   ├── agent.py              ← já existe
│   │   └── instagram_agent.md    ← CRIAR/ATUALIZAR
│   ├── x_agent/
│   │   ├── agent.py              ← já existe
│   │   └── x_agent.md            ← CRIAR/ATUALIZAR
│   ├── research_engine/
│   │   ├── agent.py              ← já existe
│   │   └── research_engine.md    ← CRIAR/ATUALIZAR
│   ├── visual_agent/
│   │   ├── agent.py              ← já existe
│   │   └── visual_agent.md       ← CRIAR/ATUALIZAR
│   └── crypto_agent/
│       ├── agent.py              ← já existe
│       └── crypto_agent.md       ← CRIAR/ATUALIZAR
│
└── database/
    └── schema_agenda.sql         ← CRIAR — novo schema de agenda
```

---

## INSTRUÇÕES PARA O CLAUDE CODE

### Passo 1 — Leitura e diagnóstico
Leia TODOS os arquivos listados acima que já existem.
Para cada agente, identifique:
- Modelos de IA usados
- Actions/funções implementadas
- Se já tem integração Supabase
- Schedulers ou tarefas automáticas existentes
- Como recebe e retorna dados

### Passo 2 — Schema da agenda (database/schema_agenda.sql)
Crie o arquivo SQL com o schema `agenda` contendo:
- `agenda.posts` — tabela principal com todos os posts planejados
- `agenda.x_posts` — view ou tabela específica para X
- `agenda.linkedin_posts` — view ou tabela específica para LinkedIn
- `agenda.instagram_posts` — view ou tabela específica para Instagram
Campos obrigatórios: id, platform, topic, draft_text, scheduled_date, status,
approved_at, published_at, post_url, content_posted, created_by_agent, week_reference

### Passo 3 — Arquivos .md dos agentes
Para cada agente, crie o `.md` baseado no que encontrar no `agent.py`.
O `.md` deve conter: identidade, modelo, tom, especialidade, contexto fixo do Márlyson,
regras da plataforma, e seção de memória/histórico para atualização automática.

### Passo 4 — Fluxo semanal (research_engine)
Adicione ao `research_engine/agent.py` uma action `create_weekly_agenda` que:
1. Pesquisa tendências relevantes para o Márlyson (cripto, fintech, LatAm, educação, IA)
2. Gera 5 posts por plataforma (X, LinkedIn, Instagram) para a semana
3. Salva cada post no Supabase schema `agenda`
4. Retorna resumo da agenda criada

### Passo 5 — Fluxo diário (scheduler no agent_telegram.py)
Adicione scheduler que roda todo dia às 8h (horário de Brasília):
1. Busca posts do dia em `agenda.posts` para cada plataforma
2. Para cada post: solicita imagem ao visual_agent
3. Monta mensagem de aprovação com texto + imagem
4. Envia para o grupo Telegram correto (usar CHAT_ID do .env)
5. Aguarda resposta com botões ✅/❌

### Passo 6 — Handler de aprovação
Adicione ao `agent_telegram.py` handler para callback dos botões de aprovação:
- `agenda_approve:{post_id}` → publica, atualiza Supabase, confirma no grupo
- `agenda_reject:{post_id}` → marca como rejected, pergunta motivo, atualiza Supabase

### Passo 7 — Teste dos grupos Telegram
Verifique no .env se existem as variáveis:
- `TELEGRAM_GROUP_X`
- `TELEGRAM_GROUP_LINKEDIN`
- `TELEGRAM_GROUP_INSTAGRAM`
Se não existirem, adicione placeholders e instrua o Márlyson a preenchê-las.
Teste enviando uma mensagem de teste para cada grupo para validar os CHAT_IDs.

### Passo 8 — Não quebrar o que funciona
- Mantenha todo o roteamento existente por keywords
- Mantenha o fluxo de aprovação do X agent existente (pending_posts)
- Mantenha todos os schedulers existentes (crypto, research, x_calendar)
- A integração Supabase já existente no agent_telegram.py deve ser mantida
- Use sempre try/except com fallback — nada pode travar o bot

---

## CONVENÇÕES DO PROJETO

- Idioma dos comentários: português brasileiro
- Idioma das respostas no Telegram: detectar automaticamente (PT/EN/ES)
- Todo log vai para `agents.runs` no Supabase
- Toda memória persistente vai para `agents.memory` no Supabase
- Arquivos gerados (imagens, pptx) salvos em `~/agent_system/outputs/`
- Erros nunca travam o bot — sempre try/except com mensagem amigável
- Confirmação obrigatória antes de qualquer post ou trade
