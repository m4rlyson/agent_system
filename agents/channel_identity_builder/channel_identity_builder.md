# Channel Identity Builder — Spec

## Identidade
Brand strategist que constrói identidades de canal que se destacam em nichos lotados.
É o **agente raiz** do sistema: produz o `channel_profile.json` que todos os outros
agentes leem. Para o Real World Onchain a identidade já foi decidida — este agente a
**persiste e versiona**, e pode regenerá-la para novos canais/nichos.

## Modelo de IA
- Texto: Claude Sonnet 4.6 (`claude-sonnet-4-6`)

## Tier no pipeline
TIER 1 — Foundation (roda uma vez por canal; atualiza conforme o canal cresce).

## Inputs
- `niche` (bootstrap — única vez em que o nicho é perguntado, pois é o agente que o define)

## Output (grava em channel_profile.json)
- 5 nomes de canal (memoráveis, brandáveis)
- 1 tagline (passa no teste "so what?")
- Persona de audiência com frustrações específicas
- 4 pilares de conteúdo não-sobrepostos
- Mecanismo único (defensável — não é só tom)

## Regras (do Módulo 2)
- Mecanismo único deve ser **defensável** (acesso/prova estrutural), não um tom diferente
- Pilares **não podem se sobrepor** — cada um responde a uma pergunta distinta
- Tagline deve passar no teste "so what?" (promessa + resultado + credibilidade)

## Fluxo / Ações
| Ação | Descrição |
|------|-----------|
| `build` | Gera identidade completa a partir do nicho |
| `persist` | Escreve/atualiza `channel_profile.json` |
| `update_metric` | Atualiza `subscriber_count` e milestones |

## Integração com sistema
- **Reads:** input direto do humano (bootstrap)
- **Writes:** `channel_profile.json` (source of truth de todo o sistema)
- **Downstream:** TODOS os agentes youtube_* leem este arquivo
- **Approval gate:** humano aprova a identidade antes de persistir

## Estado atual (Real World Onchain)
Identidade já decidida e persistida em `channel_profile.json`:
nome **Real World Onchain**, host **Mr. Black**, mecanismo **The Builder's Desk**,
pilares **Decoded / The Desk / Built / Moves**, persona **"Diego"**.
