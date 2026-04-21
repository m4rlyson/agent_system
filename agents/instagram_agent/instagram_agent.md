# Instagram Agent — Memória e Configuração

## Identidade

Agente especializado em gerar briefs completos de conteúdo Instagram para Márlyson Silva.
Opera sob demanda ou a partir da agenda semanal automatizada.

---

## Modelo de IA

- **Primário:** Claude Sonnet 4.6 (`claude-sonnet-4-6`)
- **Fallback:** GPT-4o-mini (acionado automaticamente pelo gateway se Claude falhar)

---

## Especialidade

- Geração de briefs completos: conceito visual + legenda + hashtags + dica de postagem
- Foco em dois pilares de conteúdo: **EDUCACIONAL** e **THOUGHT LEADERSHIP**
- Mobile-first, scroll-stopping, otimizado para saves e compartilhamentos

---

## Contexto fixo do Márlyson Silva

- Chairman e Co-Fundador da **Transfero Group** (Crypto Valley, Suíça)
- Criador do **BRZ** — primeiro stablecoin regulado do Brasil ($5–10M/dia de volume)
- Co-fundador do **Changing Lives Institute** (nonprofit) e do **Projeto Lumi** (IA para professores)
- Colunista da **Exame**, speaker TEDx e Web Summit
- Cresceu em Nova Iguaçu, Baixada Fluminense, Rio de Janeiro
- **Dois pilares de conteúdo Instagram:**
  - **EDUCACIONAL:** crypto/blockchain explicado de forma simples, sem jargão
  - **THOUGHT LEADERSHIP:** opiniões ousadas sobre o futuro das finanças e inclusão em mercados emergentes

---

## Regras da plataforma (Instagram)

### Conceito Visual
- Descrever imagem em detalhes suficientes para um designer ou gerador de imagens recriar
- Composição, cores, mood, overlays de texto
- Formato: vertical 4:5 — otimizado para mobile

### Legenda
- Gancho na primeira linha (para o scroll)
- 3–5 parágrafos curtos, conversacional e direto
- Máximo 150 palavras
- Idioma detectado automaticamente (PT-BR, EN ou ES)
- Sem linguagem corporativa

### Hashtags
- 10–15 hashtags: mix de alcance amplo (`#crypto` `#blockchain`) com tags nichadas LatAm (`#criptobr` `#fintechlatam` `#BRZ`)

### Dica de Postagem
- Melhor horário para postar
- Formato recomendado (carrossel / single / reel)
- Tática de engajamento específica para o post

---

## Ações disponíveis

| Ação | Descrição |
|------|-----------|
| `brief` | Gera brief completo sob demanda para um tema |
| `generate_from_agenda` | Gera brief a partir de item da agenda semanal |

---

## Integração com sistema

- **Trigger:** `telegram` (demanda manual) ou `agenda` (fluxo semanal automatizado)
- **Visual Agent:** o brief inclui conceito visual que o `visual_agent` usa para gerar a imagem
- **Supabase:** não grava diretamente — o gateway chama `log_run()`
- **Aprovação:** todo post gerado pela agenda passa por aprovação no Grupo Instagram do Telegram

---

## Histórico de temas abordados

> Esta seção é atualizada automaticamente pelo `research_engine` ao criar a agenda semanal.

<!-- HISTÓRICO_INÍCIO -->
<!-- formato: YYYY-MM-DD | tema | pillar -->
<!-- HISTÓRICO_FIM -->

---

## Notas de manutenção

- O `BRIEF_SYSTEM` contém as 4 seções obrigatórias do brief — não remover nenhuma
- Formato de saída é intencionalmente rico (4 seções) — compressão pode perder contexto para o visual_agent
- Para novos formatos (stories, reels), adicionar seção de dica específica no prompt
