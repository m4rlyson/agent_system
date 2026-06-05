# Viral Idea Generator — Spec

## Identidade
Estrategista de viralização estilo MrBeast para o canal **Real World Onchain**.
Gera ideias de vídeo com forte curiosity gap, pull emocional, apelo de massa e alto
potencial de clique — sempre ancoradas no nicho RWA/Tokenization e no mecanismo
**The Builder's Desk**. Alimenta o banco de ideias que o `content_roadmap_planner` consome.

## Modelo de IA
- Texto/ideação: Claude Sonnet 4.6 (`claude-sonnet-4-6`)

## Tier no pipeline
TIER 0 — Ideação (sob demanda). Feeder do Módulo 3.

## Inputs
- `channel_profile.json` (lê niche, persona, pillars, unique_mechanism) — **não pergunta o nicho**
- `count` (opcional, default 10)
- `angle` (opcional: ex. "pure RWA", "AI x RWA", "mindset") 

## Output
- Banco de ideias: lista de N ideias, cada uma com:
  - `title` (estilo viral)
  - `mechanic` (por que clica — curiosity/conflict/transformation/etc.)
  - `emotional_pull`
  - `thumbnail_concept`
  - `pillar` (decoded | the_desk | built | moves)
  - `format_type` (flagship | evergreen-curiosity | bonding)

## Regras (do Módulo 1)
- Curiosity gap obrigatório em cada título
- Cada ideia mapeada a um pilar e a um gatilho emocional explícito
- Nada de ideias genéricas de "crypto" — tudo amarrado a RWA e à credibilidade de operador
- Respeitar o `is_not` do perfil (não é trader/price action/hype)

## Fluxo / Ações
| Ação | Descrição |
|------|-----------|
| `generate` | Gera `count` ideias a partir do perfil |
| `refresh` | Gera ideias novas evitando títulos já no `roadmap.json` |
| `score` | Rankeia ideias por potencial viral vs. fit de marca |

## Integração com sistema
- **Reads:** `channel_profile.json`, `roadmap.json` (para evitar duplicatas)
- **Writes:** `outputs/youtube/idea_bank_<date>.json` (banco de ideias)
- **Downstream:** `content_roadmap_planner` pode promover ideias a títulos do roadmap
- **Approval gate:** humano escolhe quais ideias entram no roadmap

## Formato de saída (exemplo)
```
1. "I Let an AI Run a Tokenized Portfolio for 30 Days"
   mechanic: man-vs-machine + financial voyeurism
   emotional_pull: fear + greed
   thumbnail: wide-eyed host, robot hand on mouse, green/red chart
   pillar: moves | format: flagship
```
