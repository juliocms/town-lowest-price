import argparse
import json
import os
from typing import Any

import psycopg
from psycopg.rows import dict_row


def _get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    host = os.getenv("POSTGRES_HOST") or os.getenv("DB_HOST") or "localhost"
    db = os.getenv("POSTGRES_DB") or os.getenv("DB_NAME") or "town_lowest_price"
    user = os.getenv("POSTGRES_USER") or os.getenv("DB_USER") or "postgres"
    password = os.getenv("POSTGRES_PASSWORD") or os.getenv("DB_PASSWORD") or ""
    port = os.getenv("POSTGRES_PORT") or os.getenv("DB_PORT") or "5432"
    auth = f"{user}:{password}@" if password else f"{user}@"
    return f"postgresql://{auth}{host}:{port}/{db}"


def fetch_lowest_prices(limit: int = 50, include_review: bool = False) -> list[dict[str, Any]]:
    sql = """
        WITH latest_runs AS (
            SELECT DISTINCT ON (mercado_id)
                id AS run_id,
                mercado_id,
                pdf_sha256
            FROM offer_runs
            ORDER BY mercado_id, generated_at DESC, id DESC
        ),
        ranked AS (
            SELECT
                o.produto_norm,
                o.unidade,
                o.mercado_id,
                o.produto_bruto,
                o.marca,
                o.preco_regular,
                o.preco_promocional,
                o.preco_clube,
                COALESCE(
                    LEAST(
                        NULLIF(o.preco_promocional, 0),
                        NULLIF(o.preco_clube, 0)
                    ),
                    o.preco_promocional,
                    o.preco_clube,
                    o.preco_regular
                ) AS menor_preco,
                o.clube_fidelidade,
                o.programa_clube,
                o.validade_fim,
                o.requer_revisao,
                NULL::INTEGER AS pagina,
                ROW_NUMBER() OVER (
                    PARTITION BY o.produto_norm, o.unidade
                    ORDER BY
                        COALESCE(
                            LEAST(
                                NULLIF(o.preco_promocional, 0),
                                NULLIF(o.preco_clube, 0)
                            ),
                            o.preco_promocional,
                            o.preco_clube,
                            o.preco_regular
                        ) ASC NULLS LAST,
                        o.mercado_id ASC
                ) AS pos
            FROM offers o
            JOIN latest_runs lr
              ON lr.run_id = o.run_id
             AND lr.mercado_id = o.mercado_id
            WHERE (%s OR COALESCE(o.requer_revisao, FALSE) = FALSE)
        )
        SELECT
            produto_norm,
            unidade,
            mercado_id,
            produto_bruto,
            marca,
            preco_regular,
            preco_promocional,
            preco_clube,
            menor_preco,
            clube_fidelidade,
            programa_clube,
            validade_fim,
            requer_revisao,
            pagina
        FROM ranked
        WHERE pos = 1
        ORDER BY menor_preco ASC NULLS LAST, produto_norm ASC
        LIMIT %s
    """
    with psycopg.connect(_get_database_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (include_review, limit))
            rows = cur.fetchall()
    return [dict(r) for r in rows]


def main() -> int:
    parser = argparse.ArgumentParser(description="Consulta menores preços por produto/unidade")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--include-review", action="store_true")
    args = parser.parse_args()

    result = fetch_lowest_prices(limit=args.limit, include_review=args.include_review)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())