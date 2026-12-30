import re
import unicodedata
from typing import Any


def normalize_name(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", ascii_only).lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_offers(raw_offers: list[dict[str, Any]], clube_enabled: bool = False) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in raw_offers:
        produto = (item.get("produto_bruto") or item.get("produto") or "").strip()
        if not produto:
            continue

        regular = item.get("preco_regular")
        promocional = item.get("preco_promocional")
        clube_flag = bool(item.get("clube_fidelidade", False))
        preco_clube = promocional if (clube_enabled and clube_flag) else item.get("preco_clube")

        normalized.append(
            {
                "produto_bruto": produto,
                "produto": produto,
                "produto_norm": normalize_name(produto),
                "marca": item.get("marca"),
                "ean": item.get("ean"),
                "preco_regular": float(regular) if regular is not None else None,
                "preco_promocional": float(promocional) if promocional is not None else None,
                "preco_clube": float(preco_clube) if preco_clube is not None else None,
                "unidade_anunciada": (item.get("unidade_anunciada") or item.get("unidade") or "un").strip(),
                "unidade": (item.get("unidade_anunciada") or item.get("unidade") or "un").strip(),
                "quantidade_minima": int(item.get("quantidade_minima") or 1),
                "clube_fidelidade": clube_flag,
                "programa_clube": item.get("programa_clube"),
                "condicao_extra": item.get("condicao_extra") or item.get("observacao"),
                "observacao": item.get("condicao_extra") or item.get("observacao"),
                "validade_inicio": item.get("validade_inicio"),
                "validade_fim": item.get("validade_fim"),
                "requer_revisao": bool(item.get("requer_revisao", False)),
                "pagina": int(item.get("pagina") or 1),
            }
        )
    return normalized