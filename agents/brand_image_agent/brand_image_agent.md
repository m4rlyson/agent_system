# Brand Image Agent — Configuração Completa

## Identidade

Agente especializado em geração de imagens com identidade de marca.
Claude atua como **diretor criativo** que escreve o prompt perfeito para cada provedor.
Suporta 3 provedores de IA com roteamento automático baseado no estilo visual necessário.

---

## Modelos de IA

| Provedor | Modelo | Melhor para | Key no .env |
|----------|--------|-------------|-------------|
| **OpenAI DALL-E 3** | `dall-e-3` (HD) | Editorial, minimalista, corporativo, infográficos | `OPENAI_API_KEY` |
| **Google Gemini** | `imagen-3.0-generate-001` | Fotorrealista, pessoas, vibrante, social impact | `GEMINI_API_KEY` |
| **xAI Grok Aurora** | `grok-2-image-1212` | Artístico, abstrato, ousado, experimental | `XAI_API_KEY` |
| **Claude (diretor)** | `claude-sonnet-4-6` | Análise criativa + engenharia de prompt | `ANTHROPIC_API_KEY` |

---

## Roteamento automático por estilo

```
editorial          → DALL-E 3
thought_leadership → DALL-E 3
institutional      → DALL-E 3
corporate          → DALL-E 3
minimalist         → DALL-E 3
fintech            → DALL-E 3

photorealistic     → Gemini
vibrant            → Gemini
people             → Gemini
social_impact      → Gemini
educational        → Gemini
warm               → Gemini
community          → Gemini

artistic           → Grok
abstract           → Grok
bold               → Grok
experimental       → Grok
futuristic         → Grok
```

**Fallback automático:**
- DALL-E 3 falhou → Gemini → Grok
- Gemini falhou → DALL-E 3 → Grok
- Grok falhou → DALL-E 3 → Gemini

---

## Especificações por plataforma destino

### X (Twitter)
- **Tamanho DALL-E 3:** 1792×1024 (16:9)
- **Gemini aspect:** LANDSCAPE (16:9)
- **Estilo:** editorial, banner largo, alto contraste, mínimo ou nenhum texto overlay
- **Objetivo:** impacto imediato no feed

### LinkedIn
- **Tamanho DALL-E 3:** 1024×1024 (1:1)
- **Gemini aspect:** SQUARE (1:1)
- **Estilo:** premium corporativo, Forbes/McKinsey editorial, iluminação sofisticada
- **Objetivo:** autoridade profissional

### Instagram
- **Tamanho DALL-E 3:** 1024×1024 (1:1 — crop para 4:5 no app)
- **Gemini aspect:** SQUARE → cortar para 4:5 manualmente
- **Estilo:** scroll-stopping, mobile-first, vibrante mas limpo
- **Objetivo:** saves e compartilhamentos

---

## Marcas configuradas

### Márlyson Silva (`brand: "marlyson"`)
- **Cores primárias:** `#1E2761` (azul escuro) · `#028090` (teal)
- **Cores de acento:** `#F96167` (coral) · `#F9E795` (amarelo dourado)
- **Background:** `#0D1B2A` (navy profundo)
- **Rodapé:** `Márlyson Silva  |  @marlysonsilva` · bg `#1E2761`
- **Estilo:** editorial · thought-leadership · minimalista · global south · premium fintech
- **Tom fotográfico:** documentário dramático, alto contraste, intencional
- **Evitar:** gráficos de preço, tickers, fotos corporativas genéricas, apertos de mão clichê
- **Pilares:** Infrastructure · Inclusion · Education · Future Vision

### Transfero Group / NextLeap (`brand: "transfero"` ou `"nextleap"`)
- **Cores primárias:** `#1E2761` · `#028090`
- **Cores de acento:** `#F96167` · `#FFFFFF`
- **Background:** `#1E2761`
- **Rodapé:** `Transfero Group  |  transfero.com` · bg `#028090`
- **Estilo:** fintech institucional · precisão suíça · alcance global · formas geométricas limpas
- **Tom fotográfico:** corporativo limpo, iluminação clara, arquitetura futurista
- **Evitar:** foguetes para a lua, imagens de moedas, cores neon, pregões caóticos
- **Pilares:** Stablecoins · Payments · LatAm Finance · Regulatory

### Changing Lives Institute (`brand: "changing_lives"`)
- **Cores primárias:** `#2D6A4F` (verde floresta) · `#52B788` (verde médio)
- **Cores de acento:** `#FFD166` (amarelo quente) · `#EF476F` (rosa vibrante)
- **Background:** `#F8F9FA` (branco quente)
- **Rodapé:** `Changing Lives Institute` · bg `#2D6A4F`
- **Estilo:** quente · esperançoso · humano · educacional · impacto social · comunidade
- **Tom fotográfico:** luz natural quente, momentos humanos autênticos, alegre
- **Evitar:** frieza corporativa, geometria abstrata, visuais pesados/escuros, imagens vitimizantes
- **Pilares:** Education · Impact · Community · Transformation

### Projeto Lumi (`brand: "lumi"`)
- **Cores primárias:** `#7B2FBE` (roxo) · `#F72585` (rosa vibrante)
- **Cores de acento:** `#4CC9F0` (azul claro) · `#FFFFFF`
- **Background:** `#0D0221` (quase preto — contraste com cores vibrantes)
- **Rodapé:** `Projeto Lumi  |  IA para Educação` · bg `#7B2FBE`
- **Estilo:** edtech moderno · bright · amigável · tech-forward · acessível · brasileiro
- **Tom fotográfico:** vibrante, otimista, tech-meets-human, gradiente roxo-rosa
- **Evitar:** salas de aula antigas, robôs intimidadores, cores corporativas
- **Pilares:** Education · AI · Brazil · Teachers

---

## Fluxo de geração

```
1. Recebe: brand + platform + concept + content_type + provider (auto|dalle3|gemini|grok)
2. Claude (diretor criativo) analisa conceito + brand guidelines + platform specs
   → Retorna JSON: { creative_brief, image_prompt, mood, key_visual_element, text_overlay }
3. Seleciona provedor (auto = baseado em estilo + routing table)
4. Gera imagem com fallback automático
5. Pillow injeta rodapé de marca (cor + texto + linha de acento)
6. Pillow injeta text_overlay no corpo da imagem (se solicitado)
7. Salva em outputs/ com nome: brand_{brand}_{platform}_{provider}_{timestamp}.png
8. Registra no Supabase: agents.brand_images
9. Envia preview para TELEGRAM_IMAGES_GROUP_ID
10. Retorna: { image_path, file_name, provider, brand, platform, creative_brief, image_prompt }
```

---

## Ações disponíveis

| Ação | Payload mínimo | Descrição |
|------|---------------|-----------|
| `generate` | brand, platform, concept | Fluxo completo |
| `prompt_only` | brand, platform, concept | Retorna brief + prompt sem gerar |
| `history` | brand (opt), platform (opt), limit (opt) | Lista imagens geradas |
| `status` | — | Status provedores + configurações |

### Exemplo de chamada de outro agente

```python
from agents.brand_image_agent.agent import BrandImageAgent

agent = BrandImageAgent()
result = agent.run({
    "action":       "generate",
    "brand":        "marlyson",
    "platform":     "linkedin",
    "concept":      "O próximo bilhão de usuários financeiros virá da África e LatAm",
    "content_type": "thought_leadership",
    "provider":     "auto",              # ou "dalle3" | "gemini" | "grok"
})

# result["payload"]["image_path"] → caminho do arquivo gerado
# result["payload"]["creative_brief"] → brief criativo usado
# result["payload"]["provider"] → qual provedor gerou
```

---

## Integração com sistema

- **Chamado por:** `research_engine` (agenda semanal), `x_agent`, `linkedin_agent`, `instagram_agent`, gateway Telegram
- **Preview automático:** toda imagem vai para `TELEGRAM_IMAGES_GROUP_ID` antes de ser entregue
- **Supabase:** registra em `agents.brand_images` com brand, platform, provider, prompt, brief, file_path
- **Outputs:** salvo em `~/agent_system/outputs/brand_*.png`

---

## Variáveis de ambiente necessárias

```env
OPENAI_API_KEY=...              # DALL-E 3 — já configurado
GEMINI_API_KEY=...              # Google Imagen 3 — ADICIONAR
XAI_API_KEY=...                 # Grok Aurora (xAI) — ADICIONAR
TELEGRAM_BOT_TOKEN=...          # já configurado
TELEGRAM_IMAGES_GROUP_ID=...    # já configurado
ANTHROPIC_API_KEY=...           # Claude diretor criativo — já configurado
```

---

## Histórico de imagens geradas

> Armazenado no Supabase: `agents.brand_images`
> Consultável via action `history` ou diretamente na tabela

---

## Notas de manutenção

- Para adicionar nova marca: editar `brands.py` → `BRANDS` dict
- Para alterar roteamento de provedor: editar `providers.py` → `STYLE_ROUTING`
- O rodapé usa Pillow (já instalado) — altura = 5.5% da imagem
- Gemini Imagen não disponível em todas as regiões — fallback automático para DALL-E 3
- Grok Aurora ainda em beta — pode ter rate limits baixos
- Claude diretor criativo custa ~$0.003 por chamada de geração (1500 tokens)
