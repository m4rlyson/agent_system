# MASTER PLAN — "Real World Onchain" YouTube Content Engine

> Status: **STRATEGY DOC (pre-build)** — approved plan precedes any agent code.
> Owner: Mr. Black (Márlyson) · Director system: agentic-workflows/content/agent_system
> Last assembled: 2026-06-03

---

## 0. What we are building

A **7-stage content production engine** that turns a single strategic input
(the niche) into a fully produced, optimized, monetized, and cross-platform
YouTube operation — running as a chain of specialized agents inside the
existing agent factory (`CLAUDE.md` → `AGENTS.md` → `CLAUDE_AGENTS.md`).

This is **not** 7 standalone prompts. It is **one pipeline** where each stage's
output becomes the next stage's input. The whole system is designed to compound
authority over 90 days and beyond.

---

## 1. Locked strategic foundation (decided in prior sessions)

| Element | Decision |
|---|---|
| **Niche** | Real World Assets (RWA) / Tokenization — primary |
| **Why this niche** | #2 by opportunity score, **#1 by founder-fit**: premium CPM, near-zero competition, and Márlyson builds tokenization for a living (Transfero) |
| **Channel name** | **Real World Onchain** (host persona: Mr. Black) |
| **Tagline** | "Where real assets meet real yield — onchain, explained by someone who actually builds it." |
| **Audience** | "Diego — the Stranded Sophisticate": 32–48, financially literate, onchain-curious, distrusts crypto-casino hype, fears being left behind by institutions |
| **4 content pillars** | **Decoded** (explain) · **The Desk** (vet platforms) · **Built** (insider process) · **Moves** (actionable strategy) |
| **Unique mechanism** | **The Builder's Desk** — RWA explained from *inside the machine*. Defensible because it requires working in a real tokenization firm AND building AI agents AND filming the process. |

This foundation is the **single source of truth** every agent reads. See §4.

---

## 2. The 7 modules at a glance

| # | Agent (snake_case) | Role | Runtime inputs | Core output |
|---|---|---|---|---|
| 1 | `viral_idea_generator` | Viral strategist | niche | 10 viral video ideas |
| 2 | `channel_identity_builder` | Brand strategist | niche | 5 names, tagline, persona, 4 pillars, mechanism |
| 3 | `content_roadmap_planner` | Content strategist | niche (+pillars) | 12 titles, schedule, SEO/viral labels, authority progression |
| 4 | `video_script_writer` | Scriptwriter | title + audience | Hook → Problem → Solution → 3 Insights → CTA → Next tease |
| 5 | `seo_thumbnail_strategist` | SEO specialist | topic + niche | SEO title, 3 thumbnails, description, 10 tags, A/B variations |
| 6 | `monetization_stack_builder` | Monetization strategist | niche + sub count | Affiliates, digital products, sponsorship pitch, lead magnet |
| 7 | `content_repurposer` | Repurposing strategist | script + niche | X thread, LinkedIn, 3 Shorts hooks, email, Pinterest, platform rank |

---

## 3. System architecture — the pipeline

The 7 modules are NOT a flat list. They form **5 tiers** with a clear
dependency graph:

```
TIER 0 — IDEATION (on demand)
  [1] viral_idea_generator ──┐
                             │ (feeds title ideas)
TIER 1 — FOUNDATION (run once)
  [2] channel_identity_builder ──► produces CHANNEL PROFILE
        │  (pillars + persona + mechanism)
        ▼
TIER 2 — PLANNING (run once per quarter)
  [3] content_roadmap_planner ──► 12 titles + schedule
        │  (one title at a time flows down)
        ▼
TIER 3 — PRODUCTION LOOP (run per video, ×12)
  ┌─────────────────────────────────────────────┐
  │  [4] video_script_writer   ║  [5] seo_thumbnail_strategist   │   ← run in PARALLEL
  │            │  (script)                                       │
  │            ▼                                                 │
  │  [7] content_repurposer  (needs the finished script)        │
  └─────────────────────────────────────────────┘
        │
TIER 4 — BUSINESS LAYER (milestone-gated / periodic)
  [6] monetization_stack_builder  (reads pillars + persona; gated by live sub count)
```

### Data flow logic
- **Module 2 is the root.** Its persona + pillars + mechanism are consumed by
  3, 4, 5, 6, and 7 to keep everything *non-generic*.
- **Module 3** turns the foundation into 12 concrete titles.
- **Modules 4 + 5 run in parallel** per title — both consume the same chosen
  title; one writes the script, the other builds the discovery package.
- **Module 7 depends on Module 4** — it can't repurpose a script that doesn't
  exist yet.
- **Module 6 is the business layer** — runs alongside, not inside, the content
  loop; gated by subscriber count.
- **Module 1** is an ideation feeder — it can top up the roadmap (Module 3)
  with fresh viral angles anytime.

---

## 4. The key architectural decision — the Channel Profile

**Problem observed:** every module's Step 1 says *"ask for my niche / audience /
sub count before starting."* In a one-off prompt that's fine. In a **system**,
re-asking the same questions 7 times is broken.

**Solution:** a single shared config — `channel_profile.json` — written once by
Module 2 (and updated as the channel grows). It holds:

```json
{
  "niche": "Real World Assets / Tokenization",
  "channel_name": "Real World Onchain",
  "host_persona": "Mr. Black",
  "tagline": "...",
  "audience_persona": { "name": "Diego", "frustrations": ["..."] },
  "pillars": ["Decoded", "The Desk", "Built", "Moves"],
  "unique_mechanism": "The Builder's Desk",
  "subscriber_count": 0,
  "live_metrics_source": "youtube_api (future)"
}
```

The **orchestrator injects this profile** into every agent. So instead of each
agent *asking* for the niche, it *reads* it. Agents only prompt the human for
inputs the profile genuinely can't supply (e.g., "which of the 12 titles do you
want to produce next?"). This is the single biggest upgrade from "7 prompts" to
"1 system."

---

## 5. Orchestration & execution order

**First run (system bootstrap):**
1. `channel_identity_builder` → writes `channel_profile.json` *(already decided — just persist it)*
2. `content_roadmap_planner` → writes `roadmap.json` (12 titles + schedule)
3. Human approves the roadmap.

**Per-video run (repeat for each title, 1×/week):**
4. Orchestrator picks the next roadmap title →
5. Runs `video_script_writer` **∥** `seo_thumbnail_strategist` (parallel)
6. Human approves script + thumbnail direction
7. Runs `content_repurposer` on the approved script → full cross-platform pack
8. Assets land in `~/mrblack/content/...` (videos already flow here via the gdown helper)

**Periodic / milestone runs:**
- `monetization_stack_builder` re-runs at sub milestones (0, 1k, 10k, 100k) —
  sponsorship pitch and product scope change with channel size.
- `viral_idea_generator` on demand to refresh the idea bank.

---

## 6. Human-in-the-loop checkpoints (approval gates)

The system never publishes autonomously. Hard gates:
- ✅ Roadmap approval (after Module 3)
- ✅ Per-video script + thumbnail approval (after Modules 4/5)
- ✅ Final cross-platform pack review (after Module 7)
- ✅ Monetization moves (affiliates/sponsors) reviewed before going live

This mirrors the existing content/x/image agents' approval-first discipline.

---

## 7. Mapping to the agent factory

Each module becomes a real agent dir per `CLAUDE.md` structure:

```
agents/
  channel_identity_builder/    { agent.py, spec.md, config.json }
  content_roadmap_planner/      { ... }
  video_script_writer/          { ... }
  seo_thumbnail_strategist/     { ... }
  monetization_stack_builder/   { ... }
  content_repurposer/           { ... }
  viral_idea_generator/         { ... }
  registry.json                 ← all 7 logged here
channel_profile.json            ← shared source of truth
roadmap.json                    ← Module 3 output
orchestrator.py                 ← runs the tiers in order
```

**Trigger types (per registry schema):**
- Modules 1, 2, 3 → `manual`
- Modules 4, 5, 7 → `event` (fired per chosen title)
- Module 6 → `schedule` (milestone-gated)

**Existing assets we reuse:**
- `content` agent (LinkedIn/Exame) → can execute Module 7's LinkedIn output
- `x` agent → can execute Module 7's X thread (with its EN→PT→image→approve flow)
- `image` agent → can execute Module 5's thumbnail concepts
- `gdrive_download.sh` → feeds raw footage into `~/mrblack/content/assets/videos`

So Module 7 doesn't reinvent publishing — it **hands off** to the agents that
already own each platform.

---

## 8. Phased rollout

| Phase | Goal | Build |
|---|---|---|
| **P0 — Persist foundation** | Lock identity + roadmap as data | Write `channel_profile.json` + `roadmap.json` from work already done |
| **P1 — Production agents** | Turn 1 title → full package | Build Modules 4, 5, 7 + orchestrator per-video loop |
| **P2 — Business layer** | Revenue system | Build Module 6; wire sub-count input |
| **P3 — Ideation + automation** | Self-feeding | Build Module 1 refresh loop; schedule + YouTube API metrics |

---

## 9. Open decisions (need Márlyson's call before build)

1. **Channel name final?** "Real World Onchain" recommended — confirm or pick from the 5.
2. **Cadence:** 1 long-form/week confirmed? (drives roadmap timing)
3. **Build language:** agents as Python (`agent.py`) per CLAUDE.md, or markdown-spec agents executed by Claude? 
4. **Where do produced text assets live?** Proposed: `~/mrblack/content/youtube/<video-slug>/` (script.md, seo.md, thumbnails/, repurpose/).
5. **YouTube API now or later?** Module 6 needs sub count; manual entry for now vs. API integration in P3.

---

## 10. One-line summary

> **Module 2 defines who we are → Module 3 says what to make → Modules 4+5 produce each video → Module 7 multiplies it across platforms → Module 6 turns the audience into revenue → Module 1 keeps the ideas flowing. The orchestrator feeds them all from one Channel Profile, with human approval at every gate.**
