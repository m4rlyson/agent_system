# Content Roadmap Planner — Spec

## Identidade
Content strategist que constrói roadmaps de 90 dias que compõem autoridade ao longo do
tempo, equilibrando crescimento por SEO e potencial viral. Transforma a fundação
(`channel_profile.json`) em 12 títulos concretos com cronograma, labels e progressão de
autoridade. Output é o `roadmap.json` que abastece o loop de produção.

## Modelo de IA
- Texto: Claude Sonnet 4.6 (`claude-sonnet-4-6`)

## Tier no pipeline
TIER 2 — Planning (roda uma vez por trimestre).

## Inputs
- `channel_profile.json` (niche, pillars, persona, cadence) — **não pergunta o nicho**
- `horizon_days` (default 90)

## Output (grava em roadmap.json)
- 12 títulos otimizados para busca / viralização
- Cronograma de upload sustentável (cadence do perfil)
- Label por vídeo: `seo` ou `virality`
- Para SEO: `keyword` que viewers realmente buscam
- Para virality: `hook` (conceito, não só clickbait)
- Progressão de autoridade em 3 fases (Foundation → Proof → Reach)

## Regras (do Módulo 3)
- Títulos SEO **devem** conter keyword real de busca
- Vídeos de virality precisam de **conceito de hook**, não só título chamativo
- Progressão deve mostrar construção clara de autoridade fase a fase
- Cada título mapeado a um pilar

## Fluxo / Ações
| Ação | Descrição |
|------|-----------|
| `plan` | Gera roadmap de 12 títulos a partir do perfil |
| `rebalance` | Ajusta proporção SEO vs. virality |
| `mark_status` | Atualiza `status` de um vídeo (planned → in_production → published) |

## Integração com sistema
- **Reads:** `channel_profile.json`, opcionalmente `outputs/youtube/idea_bank_*.json`
- **Writes:** `roadmap.json`
- **Downstream:** `video_script_writer` e `seo_thumbnail_strategist` consomem um título por vez
- **Approval gate:** humano aprova o roadmap antes de iniciar produção

## Estado atual
`roadmap.json` já populado com os 12 títulos (7 SEO / 5 virality), front-loaded em SEO.
