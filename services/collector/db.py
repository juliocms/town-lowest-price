from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

DEFAULT_SEED_MARKETS: dict[str, dict[str, str | None]] = {
    "mart_minas": {
        "nome": "Mart Minas",
        "cidade": "Belo Horizonte - MG",
        "bairro_referencia": "Silva Lobo",
        "filial_id": "belo-horizonte-silva-lobo",
    },
    "meu_prata": {
        "nome": "Meu Prata",
        "cidade": "Belo Horizonte - MG",
        "bairro_referencia": "Padre Eustáquio",
        "filial_id": None,
    },
    "supermercados_bh": {
        "nome": "Supermercados BH",
        "cidade": "Belo Horizonte - MG",
        "bairro_referencia": None,
        "filial_id": None,
    },
}


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    host = os.getenv("POSTGRES_HOST", "db")
    port = os.getenv("POSTGRES_PORT", "5432")
    db = os.getenv("POSTGRES_DB", "townlowestprice")
    user = os.getenv("POSTGRES_USER", "app")
    password = os.getenv("POSTGRES_PASSWORD", "app")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def get_connection() -> psycopg.Connection[Any]:
    return psycopg.connect(get_database_url(), autocommit=False)


def compute_content_hash(
    pdf_path: str | Path | None = None,
    pdf_sha256: str | None = None,
    raw_bytes: bytes | None = None,
) -> str:
    if pdf_sha256 and pdf_sha256.strip():
        return pdf_sha256.strip().lower()
    if raw_bytes is not None:
        return hashlib.sha256(raw_bytes).hexdigest()
    if not pdf_path:
        return hashlib.sha256(b"").hexdigest()
    p = Path(pdf_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Arquivo PDF inexistente para hash: {pdf_path}")
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_product_name(name: str) -> str:
    nfkd = unicodedata.normalize("NFKD", name or "")
    ascii_only = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", ascii_only.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _to_decimal(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    s = str(val).strip().replace("R$", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _to_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    return str(val).strip().lower() in ("1", "true", "sim", "yes", "y")


def _to_date(val: Any) -> date | None:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if not val:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_validity_range(validade_texto: str | None) -> tuple[date | None, date | None]:
    if not validade_texto:
        return None, None
    matches = re.findall(r"\d{1,2}/\d{1,2}(?:/\d{2,4})?", validade_texto)
    if not matches:
        return None, None
    today = datetime.now(timezone.utc).date()
    parsed: list[date] = []
    for raw in matches[:2]:
        parts = raw.split("/")
        day = int(parts[0])
        month = int(parts[1])
        year = int(parts[2]) if len(parts) == 3 else today.year
        if year < 100:
            year += 2000
        try:
            parsed.append(date(year, month, day))
        except ValueError:
            continue
    if len(parsed) >= 2:
        return parsed[0], parsed[1]
    if len(parsed) == 1:
        return parsed[0], parsed[0]
    return None, None


def ensure_supermercado(
    cur: psycopg.Cursor[Any],
    mercado_id: str,
    cfg: dict[str, Any] | None = None,
) -> None:
    cfg = cfg or {}
    regiao = cfg.get("regiao") if isinstance(cfg.get("regiao"), dict) else {}
    seed = DEFAULT_SEED_MARKETS.get(mercado_id, {})

    nome = cfg.get("nome") or seed.get("nome") or mercado_id.replace("_", " ").title()
    cidade = (
        cfg.get("cidade")
        or regiao.get("cidade")
        or seed.get("cidade")
        or "Belo Horizonte - MG"
    )
    bairro = (
        cfg.get("bairro_referencia")
        or regiao.get("bairro_referencia")
        or seed.get("bairro_referencia")
    )
    filial_id = (
        cfg.get("filial_id")
        or regiao.get("filial_id")
        or seed.get("filial_id")
    )

    cur.execute(
        """
        INSERT INTO supermercados (id, nome, cidade, bairro_referencia, filial_id)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET
            nome = EXCLUDED.nome,
            cidade = EXCLUDED.cidade,
            bairro_referencia = COALESCE(EXCLUDED.bairro_referencia, supermercados.bairro_referencia),
            filial_id = COALESCE(EXCLUDED.filial_id, supermercados.filial_id);
        """,
        (mercado_id, nome, cidade, bairro, filial_id),
    )


def hash_exists(
    conn_or_mercado_id: psycopg.Connection[Any] | str,
    mercado_id_or_hash: str,
    hash_raw: str | None = None,
) -> bool:
    if isinstance(conn_or_mercado_id, psycopg.Connection):
        conn = conn_or_mercado_id
        if hash_raw is None:
            row = conn.execute(
                "SELECT 1 FROM offer_runs WHERE hash_raw = %s LIMIT 1;",
                (mercado_id_or_hash,),
            ).fetchone()
            return row is not None
        row = conn.execute(
            "SELECT 1 FROM offer_runs WHERE mercado_id = %s AND hash_raw = %s LIMIT 1;",
            (mercado_id_or_hash, hash_raw),
        ).fetchone()
        return row is not None

    with psycopg.connect(get_database_url()) as conn:
        row = conn.execute(
            "SELECT 1 FROM offer_runs WHERE mercado_id = %s AND hash_raw = %s LIMIT 1;",
            (conn_or_mercado_id, mercado_id_or_hash),
        ).fetchone()
    return row is not None


def persist_run_offers_atomic(
    mercado_id: str,
    offers: list[dict[str, Any]],
    validade_texto: str | None = None,
    pdf_path: str | None = None,
    pdf_sha256: str | None = None,
    page_count: int = 0,
    retries: int = 0,
    force: bool = False,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mercado_clean = str(mercado_id or "").strip()
    if not mercado_clean:
        raise ValueError("mercado_id vazio ao persistir run em offer_runs")

    digest = compute_content_hash(pdf_path=pdf_path, pdf_sha256=pdf_sha256)
    hash_raw = digest  # idempotência estrita por conteúdo do PDF/folheto por mercado_id

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            ensure_supermercado(cur, mercado_clean, cfg)

            existing = cur.execute(
                "SELECT id FROM offer_runs WHERE mercado_id = %s AND hash_raw = %s;",
                (mercado_clean, hash_raw),
            ).fetchone()

            if existing and not force:
                conn.rollback()
                return {
                    "skipped": True,
                    "run_id": int(existing["id"]),
                    "hash_raw": hash_raw,
                }

            parsed_ini, parsed_fim = _parse_validity_range(validade_texto)
            now = datetime.now(timezone.utc)

            valid_offers = [
                o
                for o in (offers or [])
                if isinstance(o, dict)
                and ((o.get("produto_bruto") or o.get("produto") or "").strip())
            ]
            review_count = sum(
                1
                for o in valid_offers
                if _to_bool(o.get("requer_revisao"), False)
                or (
                    _to_decimal(o.get("preco_clube")) is None
                    and _to_decimal(o.get("preco_promocional")) is None
                    and _to_decimal(o.get("preco_regular")) is None
                )
            )
            status = (
                "ok"
                if valid_offers and review_count == 0
                else ("review" if valid_offers else "empty")
            )

            if existing and force:
                run_id = int(existing["id"])
                cur.execute("DELETE FROM offers WHERE run_id = %s;", (run_id,))
                cur.execute(
                    """
                    UPDATE offer_runs
                       SET pdf_sha256 = %s,
                           pdf_path = %s,
                           page_count = %s,
                           offers_count = %s,
                           retries = %s,
                           review_count = %s,
                           status = %s,
                           validade_texto = %s,
                           validade_inicio = %s,
                           validade_fim = %s,
                           generated_at = %s
                     WHERE id = %s;
                    """,
                    (
                        digest,
                        str(pdf_path) if pdf_path else None,
                        int(page_count),
                        len(valid_offers),
                        int(retries),
                        review_count,
                        status,
                        validade_texto,
                        parsed_ini,
                        parsed_fim,
                        now,
                        run_id,
                    ),
                )
            else:
                row = cur.execute(
                    """
                    INSERT INTO offer_runs (
                        mercado_id, hash_raw, pdf_sha256, pdf_path, page_count,
                        offers_count, retries, review_count, status,
                        validade_texto, validade_inicio, validade_fim, generated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id;
                    """,
                    (
                        mercado_clean,
                        hash_raw,
                        digest,
                        str(pdf_path) if pdf_path else None,
                        int(page_count),
                        len(valid_offers),
                        int(retries),
                        review_count,
                        status,
                        validade_texto,
                        parsed_ini,
                        parsed_fim,
                        now,
                    ),
                ).fetchone()
                run_id = int(row["id"])

            for item in valid_offers:
                bruto = (item.get("produto_bruto") or item.get("produto") or "").strip()
                norm = (item.get("produto_norm") or "").strip() or _normalize_product_name(bruto)
                unidade = (item.get("unidade") or item.get("unidade_anunciada") or "un").strip()
                qtd_min = _to_decimal(item.get("quantidade_minima"))
                p_reg = _to_decimal(item.get("preco_regular"))
                p_promo = _to_decimal(item.get("preco_promocional"))
                p_clube = _to_decimal(item.get("preco_clube"))
                clube_flag = _to_bool(item.get("clube_fidelidade"), False)
                req_rev = _to_bool(item.get("requer_revisao"), False) or (
                    p_reg is None and p_promo is None and p_clube is None
                )
                v_ini = _to_date(item.get("validade_inicio")) or parsed_ini
                v_fim = _to_date(item.get("validade_fim")) or parsed_fim

                cur.execute(
                    """
                    INSERT INTO offers (
                        run_id, mercado_id, produto_bruto, produto_norm, marca, ean,
                        unidade, quantidade_minima, preco_regular, preco_promocional,
                        preco_clube, clube_fidelidade, programa_clube, condicao_extra,
                        validade_inicio, validade_fim, requer_revisao
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        run_id,
                        mercado_clean,
                        bruto,
                        norm,
                        item.get("marca"),
                        item.get("ean"),
                        unidade,
                        qtd_min,
                        p_reg,
                        p_promo,
                        p_clube,
                        clube_flag,
                        item.get("programa_clube"),
                        item.get("condicao_extra") or item.get("observacao"),
                        v_ini,
                        v_fim,
                        req_rev,
                    ),
                )

        conn.commit()

    return {
        "skipped": False,
        "run_id": run_id,
        "hash_raw": hash_raw,
        "offers_count": len(valid_offers),
        "review_count": review_count,
        "status": status,
    }