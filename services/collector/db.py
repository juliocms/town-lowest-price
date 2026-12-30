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


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    host = os.getenv("POSTGRES_HOST", "db")
    port = os.getenv("POSTGRES_PORT", "5432")
    db = os.getenv("POSTGRES_DB", "town_lowest_price")
    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "postgres")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def get_connection() -> psycopg.Connection[Any]:
    return psycopg.connect(get_database_url(), autocommit=False)


def _file_sha256(pdf_path: str | Path | None) -> str:
    if not pdf_path:
        return hashlib.sha256(b"").hexdigest()
    p = Path(pdf_path)
    if not p.exists() or not p.is_file():
        return hashlib.sha256(str(pdf_path).encode("utf-8")).hexdigest()
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_hash_raw(
    mercado_id: str,
    pdf_path: str | Path | None,
    digest: str,
    page_count: int,
    validade_texto: str | None,
) -> str:
    payload = f"{mercado_id}|{pdf_path or ''}|{digest}|{page_count}|{validade_texto or ''}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_product_name(name: str) -> str:
    nfkd = unicodedata.normalize("NFKD", name)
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


def _resolve_mercado_id(
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    fallback_first_arg: Any = None,
) -> str:
    cfg = kwargs.get("cfg") or {}
    coleta_cfg = cfg.get("coleta") if isinstance(cfg.get("coleta"), dict) else {}
    manifest = kwargs.get("manifest") if isinstance(kwargs.get("manifest"), dict) else {}
    pdf_candidate = (
        kwargs.get("pdf_path")
        or kwargs.get("pdf_arquivo")
        or manifest.get("pdf_path")
        or ""
    )
    inferred_from_path = ""
    if pdf_candidate:
        p = Path(str(pdf_candidate))
        inferred_from_path = (
            p.parent.name if p.parent.name not in ("", ".", "raw", "pages") else ""
        )

    candidates = [
        kwargs.get("mercado_id"),
        manifest.get("mercado_id"),
        cfg.get("id") if isinstance(cfg, dict) else None,
        cfg.get("mercado_id") if isinstance(cfg, dict) else None,
        cfg.get("mercado") if isinstance(cfg, dict) else None,
        cfg.get("slug") if isinstance(cfg, dict) else None,
        coleta_cfg.get("mercado_id"),
        args[0] if len(args) > 0 and isinstance(args[0], str) else None,
        fallback_first_arg if isinstance(fallback_first_arg, str) else None,
        inferred_from_path,
    ]
    for cand in candidates:
        if cand is not None:
            val = str(cand).strip()
            if val:
                return val
    return ""


def _ensure_market_row(cur: psycopg.Cursor[Any], mercado_id: str, cfg: dict[str, Any]) -> None:
    exists = cur.execute("SELECT to_regclass('public.markets') AS tbl;").fetchone()
    if not exists or not (exists[0] if not isinstance(exists, dict) else exists.get("tbl")):
        return
    nome = (cfg.get("nome") if isinstance(cfg, dict) else None) or mercado_id.replace("_", " ").title()
    cur.execute(
        """
        INSERT INTO markets (id, nome)
        VALUES (%s, %s)
        ON CONFLICT (id) DO NOTHING;
        """,
        (mercado_id, nome),
    )


def hash_exists(
    conn_or_mercado_id: psycopg.Connection[Any] | str,
    mercado_id_or_hash: str,
    hash_raw: str | None = None,
) -> bool:
    if isinstance(conn_or_mercado_id, psycopg.Connection):
        conn = conn_or_mercado_id
        if hash_raw is None:
            digest = mercado_id_or_hash
            row = conn.execute(
                "SELECT 1 FROM offer_runs WHERE hash_raw = %s LIMIT 1;",
                (digest,),
            ).fetchone()
            return row is not None
        row = conn.execute(
            "SELECT 1 FROM offer_runs WHERE mercado_id = %s AND hash_raw = %s LIMIT 1;",
            (mercado_id_or_hash, hash_raw),
        ).fetchone()
        return row is not None

    mercado_id = conn_or_mercado_id
    digest = mercado_id_or_hash
    with psycopg.connect(get_database_url()) as conn:
        row = conn.execute(
            "SELECT 1 FROM offer_runs WHERE mercado_id = %s AND hash_raw = %s LIMIT 1;",
            (mercado_id, digest),
        ).fetchone()
    return row is not None


def persist_run_offers_atomic(
    mercado_id: str,
    offers: list[dict[str, Any]],
    validade_texto: str | None = None,
    pdf_path: str | None = None,
    pdf_sha256: str | None = None,
    page_count: int = 0,
    existing_run_id: int | None = None,
) -> int:
    mercado_clean = str(mercado_id or "").strip()
    if not mercado_clean:
        raise ValueError("mercado_id vazio ao salvar coleção em offer_runs")
    with get_connection() as conn:
        run_id = save_collection(
            conn,
            mercado_id=mercado_clean,
            offers=offers,
            validade_texto=validade_texto,
            pdf_path=pdf_path,
            pdf_sha256=pdf_sha256,
            page_count=page_count,
            existing_run_id=existing_run_id,
        )
        conn.commit()
        return int(run_id)


def save_collection(
    conn_or_mercado_id: psycopg.Connection[Any] | str | None = None,
    *args: Any,
    **kwargs: Any,
) -> Any:
    if isinstance(conn_or_mercado_id, psycopg.Connection):
        conn = conn_or_mercado_id
        cfg = kwargs.get("cfg") or {}
        mercado_id = _resolve_mercado_id(args, kwargs)
        if not mercado_id:
            raise ValueError("mercado_id vazio ao salvar coleção em offer_runs")

        offers = kwargs.get("offers") if "offers" in kwargs else (args[1] if len(args) > 1 else [])
        validade_texto = kwargs.get("validade_texto")
        pdf_path = kwargs.get("pdf_path") or kwargs.get("pdf_arquivo")
        pdf_sha256 = kwargs.get("pdf_sha256")
        page_count = int(kwargs.get("page_count") or 0)
        existing_run_id = kwargs.get("existing_run_id")

        if isinstance(offers, dict):
            validade_texto = offers.get("validade_texto", validade_texto)
            offers_list = offers.get("offers") or []
        else:
            offers_list = offers or []

        now = datetime.now(timezone.utc)
        parsed_ini, parsed_fim = _parse_validity_range(validade_texto)
        digest = pdf_sha256 or kwargs.get("hash_raw") or _file_sha256(pdf_path)
        hash_raw = kwargs.get("hash_raw") or _run_hash_raw(
            mercado_id, pdf_path, digest, page_count, validade_texto
        )
        valid_offers = [
            o
            for o in offers_list
            if isinstance(o, dict) and (o.get("produto_bruto") or "").strip()
        ]

        with conn.cursor(row_factory=dict_row) as cur:
            _ensure_market_row(cur, mercado_id, cfg if isinstance(cfg, dict) else {})

            if existing_run_id is not None:
                cur.execute(
                    """
                    UPDATE offer_runs
                       SET hash_raw = COALESCE(%s, hash_raw),
                           pdf_sha256 = COALESCE(%s, pdf_sha256),
                           pdf_path = COALESCE(%s, pdf_path),
                           page_count = CASE WHEN %s > 0 THEN %s ELSE page_count END,
                           validade_texto = COALESCE(%s, validade_texto),
                           validade_inicio = COALESCE(%s, validade_inicio),
                           validade_fim = COALESCE(%s, validade_fim),
                           generated_at = %s
                     WHERE id = %s
                     RETURNING id;
                    """,
                    (
                        hash_raw,
                        digest,
                        pdf_path,
                        page_count,
                        page_count,
                        validade_texto,
                        parsed_ini,
                        parsed_fim,
                        now,
                        existing_run_id,
                    ),
                )
                row = cur.fetchone()
                if not row:
                    raise RuntimeError(f"offer_runs id={existing_run_id} nao encontrado")
                run_id = int(row["id"])
                cur.execute("DELETE FROM offers WHERE run_id = %s;", (run_id,))
            else:
                cur.execute(
                    """
                    INSERT INTO offer_runs (
                        mercado_id, hash_raw, pdf_sha256, pdf_path, page_count,
                        validade_texto, validade_inicio, validade_fim, generated_at, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (mercado_id, hash_raw) DO UPDATE
                       SET pdf_path = COALESCE(EXCLUDED.pdf_path, offer_runs.pdf_path),
                           page_count = CASE WHEN EXCLUDED.page_count > 0 THEN EXCLUDED.page_count ELSE offer_runs.page_count END,
                           validade_texto = COALESCE(EXCLUDED.validade_texto, offer_runs.validade_texto),
                           validade_inicio = COALESCE(EXCLUDED.validade_inicio, offer_runs.validade_inicio),
                           validade_fim = COALESCE(EXCLUDED.validade_fim, offer_runs.validade_fim),
                           generated_at = EXCLUDED.generated_at
                     RETURNING id;
                    """,
                    (
                        mercado_id,
                        hash_raw,
                        digest,
                        pdf_path,
                        page_count,
                        validade_texto,
                        parsed_ini,
                        parsed_fim,
                        now,
                        now,
                    ),
                )
                row = cur.fetchone()
                run_id = int(row["id"])
                cur.execute("DELETE FROM offers WHERE run_id = %s;", (run_id,))

            for offer in valid_offers:
                produto_bruto = str(offer.get("produto_bruto")).strip()
                produto_norm = _normalize_product_name(produto_bruto)
                unidade = (
                    str(offer.get("unidade_anunciada") or offer.get("unidade") or "").strip()
                    or "un"
                )
                clube = _to_bool(offer.get("clube_fidelidade"), default=False)
                preco_promo = _to_decimal(offer.get("preco_promocional"))
                preco_clube = _to_decimal(offer.get("preco_clube"))
                if clube and preco_clube is None:
                    preco_clube = preco_promo
                val_ini = _to_date(offer.get("validade_inicio")) or parsed_ini
                val_fim = _to_date(offer.get("validade_fim")) or parsed_fim

                cur.execute(
                    """
                    INSERT INTO offers (
                        run_id, mercado_id, produto_bruto, produto_norm, marca, ean,
                        unidade, quantidade_minima, preco_regular, preco_promocional,
                        preco_clube, clube_fidelidade, programa_clube, condicao_extra,
                        validade_inicio, validade_fim, requer_revisao, created_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s
                    );
                    """,
                    (
                        run_id,
                        mercado_id,
                        produto_bruto,
                        produto_norm,
                        (str(offer["marca"]).strip() if offer.get("marca") else None),
                        (str(offer["ean"]).strip() if offer.get("ean") else None),
                        unidade,
                        _to_decimal(offer.get("quantidade_minima")),
                        _to_decimal(offer.get("preco_regular")),
                        preco_promo,
                        preco_clube,
                        clube,
                        (
                            str(offer["programa_clube"]).strip()
                            if offer.get("programa_clube")
                            else None
                        ),
                        (
                            str(offer["condicao_extra"]).strip()
                            if offer.get("condicao_extra")
                            else None
                        ),
                        val_ini,
                        val_fim,
                        _to_bool(offer.get("requer_revisao"), default=False),
                        now,
                    ),
                )

        return run_id

    mercado_id = _resolve_mercado_id(args, kwargs, fallback_first_arg=conn_or_mercado_id)
    if not mercado_id:
        raise ValueError("mercado_id vazio ao salvar coleção em offer_runs")
    offers = kwargs.get("offers") if "offers" in kwargs else (args[0] if len(args) > 0 else [])
    return persist_run_offers_atomic(
        mercado_id=mercado_id,
        offers=offers or [],
        validade_texto=kwargs.get("validade_texto"),
        pdf_path=kwargs.get("pdf_path"),
        pdf_sha256=kwargs.get("pdf_sha256"),
        page_count=int(kwargs.get("page_count") or 0),
        existing_run_id=kwargs.get("existing_run_id"),
    )