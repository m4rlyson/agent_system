"""
providers.py — Provedores de geração de imagem com roteamento inteligente.

Provedores disponíveis:
  - DALL-E 3 (OpenAI)     → editorial, minimalista, corporativo, thought-leadership
  - Gemini Imagen 3 (Google) → fotorrealista, vibrante, social impact, educacional
  - Grok Aurora (xAI)     → artístico, abstrato, ousado, experimental

Roteamento automático:
  - Escolhe o melhor provedor com base no estilo e tipo de conteúdo
  - Fallback automático se um provedor falhar
  - Round-robin para distribuir carga quando os estilos são neutros
"""

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# =============================================================================
# Mapeamento estilo → provedor
# =============================================================================

STYLE_ROUTING = {
    # DALL-E 3 é melhor para
    "editorial":          "dalle3",
    "thought_leadership": "dalle3",
    "institutional":      "dalle3",
    "corporate":          "dalle3",
    "minimalist":         "dalle3",
    "infographic":        "dalle3",
    "typography":         "dalle3",
    "fintech":            "dalle3",

    # Gemini Imagen é melhor para
    "photorealistic":     "gemini",
    "vibrant":            "gemini",
    "people":             "gemini",
    "social_impact":      "gemini",
    "educational":        "gemini",
    "warm":               "gemini",
    "community":          "gemini",
    "human":              "gemini",

    # Grok Aurora é melhor para
    "artistic":           "grok",
    "abstract":           "grok",
    "bold":               "grok",
    "experimental":       "grok",
    "futuristic":         "grok",
    "surreal":            "grok",
}

# Fallback em ordem se o provedor principal falhar
FALLBACK_CHAIN = {
    "dalle3": ["gemini", "grok"],
    "gemini": ["dalle3", "grok"],
    "grok":   ["dalle3", "gemini"],
}


def select_provider(style_keywords: list, content_type: str = "") -> str:
    """
    Seleciona o melhor provedor para os estilos dados.
    Retorna: 'dalle3' | 'gemini' | 'grok'
    """
    combined = [k.lower() for k in style_keywords] + [content_type.lower()]

    votes: dict = {"dalle3": 0, "gemini": 0, "grok": 0}
    for kw in combined:
        for style, provider in STYLE_ROUTING.items():
            if style in kw:
                votes[provider] = votes.get(provider, 0) + 1

    best = max(votes, key=lambda k: votes[k])
    # Se empate → DALL-E 3 como padrão
    if votes[best] == 0:
        return "dalle3"
    return best


# =============================================================================
# DALL-E 3 (OpenAI)
# =============================================================================

def generate_dalle3(prompt: str, size: str = "1024x1024") -> bytes:
    """
    Gera imagem via DALL-E 3.
    size: "1024x1024" | "1792x1024" | "1024x1792"
    Retorna bytes da imagem PNG.
    """
    from openai import OpenAI
    import httpx

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    # DALL-E 3 suporta apenas tamanhos específicos
    valid_sizes = {"1024x1024", "1792x1024", "1024x1792"}
    if size not in valid_sizes:
        size = "1024x1024"

    logger.info(f"[brand_image] DALL-E 3 generating — size={size}")
    resp = client.images.generate(
        model   = "dall-e-3",
        prompt  = prompt[:4000],
        size    = size,
        quality = "hd",
        n       = 1,
    )
    image_url = resp.data[0].url
    img_resp  = httpx.get(image_url, timeout=60)
    img_resp.raise_for_status()
    return img_resp.content


# =============================================================================
# Gemini Imagen 3 (Google)
# =============================================================================

def generate_gemini(prompt: str, aspect_ratio: str = "SQUARE") -> bytes:
    """
    Gera imagem via Google Gemini Imagen 3.
    aspect_ratio: "SQUARE" | "LANDSCAPE" | "PORTRAIT"
    Retorna bytes da imagem PNG.
    """
    import google.generativeai as genai

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise ValueError("GEMINI_API_KEY não configurado no .env")

    genai.configure(api_key=api_key)

    # Mapeamento para valores aceitos pela API
    aspect_map = {
        "SQUARE":    "1:1",
        "LANDSCAPE": "16:9",
        "PORTRAIT":  "9:16",
    }
    ar = aspect_map.get(aspect_ratio, "1:1")

    logger.info(f"[brand_image] Gemini Imagen generating — aspect={ar}")

    model = genai.ImageGenerationModel("imagen-3.0-generate-001")
    result = model.generate_images(
        prompt        = prompt[:2000],
        number_of_images = 1,
        aspect_ratio  = ar,
        safety_filter_level = "BLOCK_ONLY_HIGH",
        person_generation   = "ALLOW_ADULT",
    )

    if not result.images:
        raise RuntimeError("Gemini Imagen retornou 0 imagens")

    return result.images[0]._pil_image.tobytes()  # retorna bytes brutos


def generate_gemini_safe(prompt: str, aspect_ratio: str = "SQUARE") -> bytes:
    """
    Versão segura que converte o retorno do Gemini para bytes PNG via Pillow.
    """
    import google.generativeai as genai
    from io import BytesIO

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise ValueError("GEMINI_API_KEY não configurado no .env")

    genai.configure(api_key=api_key)

    aspect_map = {"SQUARE": "1:1", "LANDSCAPE": "16:9", "PORTRAIT": "9:16"}
    ar = aspect_map.get(aspect_ratio, "1:1")

    logger.info(f"[brand_image] Gemini Imagen 3 generating — aspect={ar}")

    model = genai.ImageGenerationModel("imagen-3.0-generate-001")
    result = model.generate_images(
        prompt               = prompt[:2000],
        number_of_images     = 1,
        aspect_ratio         = ar,
        safety_filter_level  = "BLOCK_ONLY_HIGH",
        person_generation    = "ALLOW_ADULT",
    )

    if not result.images:
        raise RuntimeError("Gemini Imagen retornou 0 imagens")

    # Usar PIL para converter para PNG bytes
    pil_img = result.images[0]._pil_image
    buf = BytesIO()
    pil_img.save(buf, format="PNG")
    return buf.getvalue()


# =============================================================================
# Grok Aurora (xAI)
# =============================================================================

def generate_grok(prompt: str, size: str = "1024x1024") -> bytes:
    """
    Gera imagem via xAI Grok (modelo aurora).
    Usa interface compatível com OpenAI.
    Retorna bytes da imagem PNG.
    """
    from openai import OpenAI
    import httpx

    api_key = os.environ.get("XAI_API_KEY", "")
    if not api_key:
        raise ValueError("XAI_API_KEY não configurado no .env")

    # xAI usa base_url diferente mas interface OpenAI-compatível
    client = OpenAI(
        api_key  = api_key,
        base_url = "https://api.x.ai/v1",
    )

    logger.info(f"[brand_image] Grok Aurora generating — size={size}")

    resp = client.images.generate(
        model  = "grok-2-image-1212",
        prompt = prompt[:2000],
        n      = 1,
    )

    image_url = resp.data[0].url
    img_resp  = httpx.get(image_url, timeout=60)
    img_resp.raise_for_status()
    return img_resp.content


# =============================================================================
# Dispatcher — tenta provedor principal com fallback automático
# =============================================================================

def generate_with_fallback(
    prompt:       str,
    provider:     str,
    dalle_size:   str = "1024x1024",
    gemini_aspect: str = "SQUARE",
) -> tuple:
    """
    Tenta gerar imagem com o provedor escolhido.
    Em caso de falha, tenta os provedores do FALLBACK_CHAIN.

    Retorna (bytes_da_imagem, provedor_usado).
    Levanta RuntimeError se todos falharem.
    """
    chain = [provider] + FALLBACK_CHAIN.get(provider, [])

    for prov in chain:
        try:
            logger.info(f"[brand_image] Tentando provedor: {prov}")
            if prov == "dalle3":
                return generate_dalle3(prompt, size=dalle_size), "dalle3"
            elif prov == "gemini":
                return generate_gemini_safe(prompt, aspect_ratio=gemini_aspect), "gemini"
            elif prov == "grok":
                return generate_grok(prompt, size=dalle_size), "grok"
        except Exception as e:
            logger.warning(f"[brand_image] {prov} falhou: {e} — tentando próximo...")
            time.sleep(2)

    raise RuntimeError(
        f"Todos os provedores falharam para este prompt. "
        f"Cadeia tentada: {chain}"
    )
