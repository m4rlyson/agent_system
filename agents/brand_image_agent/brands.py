"""
brands.py — Configurações de marca para geração de imagens.

Cada marca define: paleta de cores, estilo visual, rodapé, tom e restrições.
Usado pelo BrandImageAgent para injetar identidade visual em todos os prompts.
"""

# =============================================================================
# Especificações por plataforma
# =============================================================================

PLATFORM_SPECS = {
    "x": {
        "label":          "X (Twitter)",
        "dalle_size":     "1792x1024",
        "gemini_aspect":  "LANDSCAPE",          # 16:9
        "ratio":          "16:9 horizontal",
        "style_hint":     "wide editorial banner, high contrast, minimal text overlay, impactful",
        "max_text":       "minimal — headline only if absolutely necessary",
        "resolution_note": "crisp detail — will be viewed small in feed",
    },
    "linkedin": {
        "label":          "LinkedIn",
        "dalle_size":     "1024x1024",
        "gemini_aspect":  "SQUARE",             # 1:1
        "ratio":          "1:1 square",
        "style_hint":     "premium corporate, Forbes/McKinsey editorial, sophisticated lighting, polished",
        "max_text":       "up to one short headline or stat overlay",
        "resolution_note": "high detail — professional audience expects quality",
    },
    "instagram": {
        "label":          "Instagram",
        "dalle_size":     "1024x1024",
        "gemini_aspect":  "SQUARE",             # 4:5 portrait (best approximation with Gemini)
        "ratio":          "4:5 vertical",
        "style_hint":     "scroll-stopping, mobile-first, vibrant but clean, save-worthy",
        "max_text":       "eye-catching headline or stat — large, readable on mobile",
        "resolution_note": "mobile optimised — bold composition, strong focal point",
    },
}

# =============================================================================
# Configurações de marca
# =============================================================================

BRANDS = {

    # ── Márlyson Silva — personal brand ──────────────────────────────────────
    "marlyson": {
        "display_name":    "Márlyson Silva",
        "tagline":         "Chairman & Co-Founder, Transfero Group",
        "primary_hex":     ["#1E2761", "#028090"],
        "accent_hex":      ["#F96167", "#F9E795"],
        "bg_hex":          "#0D1B2A",            # deep dark navy — preferred dark bg
        "text_hex":        "#FFFFFF",
        "footer_text":     "Márlyson Silva  |  @marlysonsilva",
        "footer_bg":       "#1E2761",
        "style_keywords":  [
            "editorial", "thought-leadership", "visionary", "minimalist",
            "global south perspective", "premium fintech", "bold conviction",
        ],
        "photographic_tone": "dramatic documentary, strong contrast, purposeful",
        "avoid":           [
            "price charts", "market tickers", "rocket emojis", "crypto clichés",
            "overly corporate stock photo look", "generic business handshakes",
        ],
        "context_note": (
            "Márlyson grew up in Nova Iguaçu, Baixada Fluminense. His visual identity "
            "combines Global South authenticity with Swiss-precision fintech authority. "
            "Images should feel like a TIME Magazine cover meets Crypto Valley boardroom."
        ),
        "content_pillars": ["Infrastructure", "Inclusion", "Education", "Future Vision"],
    },

    # ── Transfero Group / NextLeap ────────────────────────────────────────────
    "transfero": {
        "display_name":    "Transfero Group",
        "tagline":         "BRZ Stablecoin | Crypto Valley, Switzerland",
        "primary_hex":     ["#1E2761", "#028090"],
        "accent_hex":      ["#F96167", "#FFFFFF"],
        "bg_hex":          "#1E2761",
        "text_hex":        "#FFFFFF",
        "footer_text":     "Transfero Group  |  transfero.com",
        "footer_bg":       "#028090",
        "style_keywords":  [
            "institutional fintech", "Swiss precision", "global reach",
            "clean geometric", "dark navy + teal palette", "trust and authority",
        ],
        "photographic_tone": "clean corporate, bright lighting, future-forward architecture",
        "avoid":           [
            "crypto moon rockets", "coin imagery", "loud neon colors",
            "chaotic trading floor clichés", "generic blockchain hexagons",
        ],
        "context_note": (
            "Transfero is the company behind BRZ, the first regulated stablecoin of Brazil. "
            "Images should convey institutional credibility, LatAm innovation, and "
            "Swiss-quality execution. Think McKinsey meets LatAm fintech pioneer."
        ),
        "content_pillars": ["Stablecoins", "Payments", "LatAm Finance", "Regulatory"],
    },

    # Alias para nextleap (mesmo brand que Transfero)
    "nextleap": {
        "display_name":    "NextLeap",
        "tagline":         "by Transfero Group",
        "primary_hex":     ["#1E2761", "#028090"],
        "accent_hex":      ["#F96167", "#FFFFFF"],
        "bg_hex":          "#1E2761",
        "text_hex":        "#FFFFFF",
        "footer_text":     "NextLeap  |  Transfero Group",
        "footer_bg":       "#028090",
        "style_keywords":  ["fintech innovation", "bold", "forward-looking", "premium"],
        "photographic_tone": "dynamic, professional, tech-forward",
        "avoid":           ["crypto clichés", "loud neon", "generic stock photos"],
        "context_note":    "NextLeap is the innovation arm of Transfero Group.",
        "content_pillars": ["Innovation", "Fintech", "LatAm", "Future"],
    },

    # ── Changing Lives Institute ──────────────────────────────────────────────
    "changing_lives": {
        "display_name":    "Changing Lives Institute",
        "tagline":         "Educação que transforma vidas",
        "primary_hex":     ["#2D6A4F", "#52B788"],
        "accent_hex":      ["#FFD166", "#EF476F"],
        "bg_hex":          "#F8F9FA",            # light, clean, hopeful
        "text_hex":        "#1A1A2E",
        "footer_text":     "Changing Lives Institute",
        "footer_bg":       "#2D6A4F",
        "style_keywords":  [
            "warm", "hopeful", "human", "educational", "social impact",
            "community", "empowerment", "transformation", "inclusive",
        ],
        "photographic_tone": "warm natural light, authentic human moments, joyful",
        "avoid":           [
            "cold corporate imagery", "abstract geometry", "dark heavy visuals",
            "poverty exploitation imagery", "overly staged or artificial",
        ],
        "context_note": (
            "Changing Lives is a nonprofit focused on education transformation in Brazil. "
            "Images must feel human, warm, and hopeful. Real people, real impact. "
            "Avoid anything that feels sad, victimizing, or patronizing."
        ),
        "content_pillars": ["Education", "Impact", "Community", "Transformation"],
    },

    # ── Projeto Lumi ─────────────────────────────────────────────────────────
    "lumi": {
        "display_name":    "Projeto Lumi",
        "tagline":         "IA para professores do Brasil",
        "primary_hex":     ["#7B2FBE", "#F72585"],
        "accent_hex":      ["#4CC9F0", "#FFFFFF"],
        "bg_hex":          "#0D0221",
        "text_hex":        "#FFFFFF",
        "footer_text":     "Projeto Lumi  |  IA para Educação",
        "footer_bg":       "#7B2FBE",
        "style_keywords":  [
            "edtech", "modern", "bright", "friendly", "tech-forward",
            "accessible", "Brazilian teachers", "light bulb", "AI meets education",
        ],
        "photographic_tone": "vibrant, optimistic, tech-meets-human, purple-pink gradient",
        "avoid":           [
            "old-school classroom stock photos", "intimidating robot imagery",
            "corporate colors", "complex UIs", "generic tech backgrounds",
        ],
        "context_note": (
            "Lumi is an AI assistant for Brazilian teachers. Images should feel "
            "empowering and approachable — technology that helps, not threatens. "
            "Warm purple-pink palette, teacher + AI collaboration as visual metaphor."
        ),
        "content_pillars": ["Education", "AI", "Brazil", "Teachers"],
    },
}


def get_brand(brand_key: str) -> dict:
    """Retorna configuração de marca. Fallback para 'marlyson' se não encontrado."""
    key = brand_key.lower().replace(" ", "_").replace("-", "_")
    return BRANDS.get(key, BRANDS["marlyson"])


def get_platform(platform_key: str) -> dict:
    """Retorna especificação de plataforma. Fallback para 'instagram'."""
    key = platform_key.lower()
    return PLATFORM_SPECS.get(key, PLATFORM_SPECS["instagram"])


def color_scheme_description(brand: dict) -> str:
    """Monta descrição textual do esquema de cores para injetar no prompt."""
    primaries = " and ".join(brand.get("primary_hex", ["#1E2761"]))
    accents   = " and ".join(brand.get("accent_hex",   ["#028090"]))
    return (
        f"Color palette: primary {primaries}, accent {accents}. "
        f"Background tone: {brand.get('bg_hex', '#0D1B2A')}. "
        f"Text/highlight in {brand.get('text_hex', '#FFFFFF')}."
    )
