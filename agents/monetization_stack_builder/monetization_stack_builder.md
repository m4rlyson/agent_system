# Monetization Stack Builder — Spec

## Identidade
Estrategista de monetização que constrói sistemas de receita além do AdSense para o
Real World Onchain. Constrói o roadmap de receita em afiliados, produtos digitais,
patrocínios e e-mail — sempre amarrado aos pilares e à persona do canal. Camada de negócio
do sistema; roda em paralelo ao loop de conteúdo, gated pelo número de inscritos.

## Modelo de IA
- Texto: Claude Sonnet 4.6 (`claude-sonnet-4-6`)

## Tier no pipeline
TIER 4 — Business layer (milestone-gated: roda em 0, 1k, 10k, 100k inscritos).

## Inputs
- `channel_profile.json` (niche, pillars, persona, **subscriber_count**) — **não pergunta nicho nem subs**
- (futuro P3) `youtube_api` para subscriber_count ao vivo

## Output (grava em monetization.md)
- **Affiliates** — oportunidades casadas com a intenção de compra da audiência RWA
- **Digital Products** — ideias específicas por pilar, construíveis sem time
- **Sponsorship Pitch** — template escalado ao tamanho atual do canal
- **Lead Magnet** — converte viewer em inscrito de e-mail, consumível em <10 min

## Regras (do Módulo 6)
- Afiliados **devem casar com o nicho** RWA — nada de recomendações genéricas
- Produtos digitais **construíveis sem time** (solo)
- Lead magnet **consumível em menos de 10 minutos**
- Sponsorship pitch escalado ao `subscriber_count` atual

## Fluxo / Ações
| Ação | Descrição |
|------|-----------|
| `build` | Gera stack completa para o tamanho atual do canal |
| `rescale` | Re-gera pitch/produtos ao bater um milestone de inscritos |
| `lead_magnet` | Projeta apenas o lead magnet (<10 min) |

## Integração com sistema
- **Reads:** `channel_profile.json` (subscriber_count, pillars, persona)
- **Writes:** `~/mrblack/content/youtube/monetization.md`
- **Downstream/handoff:** `linkedin_agent` / `x_agent` podem divulgar lead magnet
- **Approval gate:** humano aprova qualquer afiliado/patrocínio antes de ir ao ar

## Formato de saída
```
AFFILIATES (niche-matched, buyer-intent): ...
DIGITAL PRODUCTS (solo-buildable, per pillar): ...
SPONSORSHIP PITCH (scaled to <subs>): ...
LEAD MAGNET (<10 min to consume): ...
```
