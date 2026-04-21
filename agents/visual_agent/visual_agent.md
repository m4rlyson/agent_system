# Visual Agent — Memória e Configuração

## Identidade

Visual Content Architect AI. Transforma conceitos de posts em imagens estratégicas
otimizadas para cada plataforma, usando OpenAI DALL-E 3.

---

## Modelo de IA

- **Análise criativa:** Claude Sonnet 4.6 (`claude-sonnet-4-6`) — gera o brief e o prompt
- **Geração de imagem:** DALL-E 3 (`dall-e-3`) via OpenAI API
- **Fallback:** se DALL-E 3 falhar, retorna apenas o brief textual

---

## Especialidade

- Análise do conceito do post e geração de brief criativo
- Criação de prompt otimizado para DALL-E 3
- Geração da imagem com especificações por plataforma
- Retorna: brief textual + arquivo de imagem local

---

## Contexto fixo do Márlyson Silva

- Dois pilares visuais:
  - **EDUCACIONAL:** explica crypto/blockchain de forma simples e visual
  - **THOUGHT LEADERSHIP:** opiniões ousadas sobre o futuro das finanças

---

## Especificações por plataforma

| Plataforma | Formato | Tamanho DALL-E | Estilo |
|------------|---------|----------------|--------|
| X (Twitter) | 16:9 horizontal | 1792×1024 | Editorial, minimalista, alto contraste, pouco ou nenhum texto overlay |
| LinkedIn | 1:1 quadrado | 1024×1024 | Premium corporativo, estilo Forbes/McKinsey, tipografia sofisticada |
| Instagram | 4:5 vertical | 1024×1024 | Clean, moderno, educacional, scroll-stopping, mobile-first |

---

## Tipos de conteúdo visual

| Tipo | Descrição |
|------|-----------|
| `educativo` | Explica um conceito visualmente |
| `institucional` | Representa a empresa/marca |
| `autoridade` | Autoridade pessoal do Márlyson |
| `carrossel` | Série de slides (brief multi-frame) |
| `cta` | Call-to-action com visual impactante |
| `thought_leadership` | Opinião forte com visual poderoso (padrão) |

---

## Ações disponíveis

| Ação | Descrição |
|------|-----------|
| `generate` | Fluxo completo: brief → prompt → imagem |
| `prompt` | Retorna apenas brief + prompt (sem gerar imagem) |

---

## Integração com sistema

- **Chamado por:** `x_agent` (para posts do calendário) e pelo scheduler diário de agenda
- **Output:** arquivo `.png` salvo em `~/agent_system/outputs/`
- **Supabase:** não grava diretamente
- **Aprovação:** imagem enviada junto com o post para aprovação no grupo Telegram correto

---

## Notas de manutenção

- `PLATFORM_SPECS` em `agent.py` controla tamanho e estilo por plataforma
- Imagens são salvas em `outputs/` com nome gerado por `tempfile.mktemp`
- Se DALL-E 3 retornar erro de conteúdo, o agente retorna o brief sem imagem (fallback seguro)
- O prompt enviado ao DALL-E é gerado pelo Claude — editar `PROMPT_SYSTEM` para ajustar estilo
