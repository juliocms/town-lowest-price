import json
import os
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

#URL_PAGINA = "https://meuprata.com.br/"
URL_PAGINA = "https://www.supermercadosbh.com.br/"

env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=env_path, override=True)
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))


def listar_imagens(url_pagina: str) -> list[str]:
    html = requests.get(url_pagina, timeout=15).text
    soup = BeautifulSoup(html, "html.parser")
    urls = [
        urljoin(url_pagina, img.get("src") or img.get("data-src"))
        for img in soup.find_all("img")
        if img.get("src") or img.get("data-src")
    ]
    return list(dict.fromkeys(urls))


def extrair_produtos(url_imagem: str) -> list[dict]:
    resp = requests.get(url_imagem, timeout=15)
    resp.raise_for_status()

    img = Image.open(BytesIO(resp.content)).convert("RGB")
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=85)

    prompt = (
        "Extraia os produtos e valores desta imagem. "
        "Responda APENAS um JSON válido no formato: "
        '[{"produto": "nome", "valor": "0,00"}]. '
        "Se não houver nome de produto e/ou valor legível, responda []."
    )

    r = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[
            types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"),
            prompt,
        ],
    )

    texto = (r.text or "").strip()
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto, flags=re.DOTALL)

    try:
        itens = json.loads(texto)
    except Exception:
        return []

    if not isinstance(itens, list):
        return []

    return [
        item for item in itens
        if isinstance(item, dict) and item.get("produto") and item.get("valor")
    ]


def processar_pagina(url_pagina: str) -> list[dict]:
    resultados = []
    for url in listar_imagens(url_pagina):
        try:
            itens = extrair_produtos(url)
        except Exception:
            continue

        if itens:
            resultados.extend(itens)

    return resultados


if __name__ == "__main__":
    produtos = processar_pagina(URL_PAGINA)
    print(json.dumps(produtos, ensure_ascii=False, indent=2))