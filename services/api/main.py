import os
from typing import Optional

import psycopg
from fastapi import FastAPI, Query

app = FastAPI(title="Town Lowest Price API")


def _get_conn() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"])


@app.get("/retailers")
def list_retailers() -> list[dict]:
    with _get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id, s.nome, s.cidade, s.bairro_referencia, s.filial_id,
                   e.validade_texto, e.data_coleta
            FROM supermercados s
            LEFT JOIN LATERAL (
                SELECT validade_texto, data_coleta
                FROM encartes
                WHERE mercado_id = s.id
                ORDER BY data_coleta DESC
                LIMIT 1
            ) e ON TRUE
            ORDER BY s.nome
            """
        )
        rows = cur.fetchall()
    return [
        {
            "id": r[0],
            "nome": r[1],
            "cidade": r[2],
            "bairro_referencia": r[3],
            "filial_id": r[4],
            "ultima_validade": r[5],
            "ultima_coleta": r[6].isoformat() if r[6] else None,
        }
        for r in rows
    ]


@app.get("/offers")
def list_offers(
    q: Optional[str] = Query(default=None),
    mercado_id: Optional[str] = Query(default=None),
) -> list[dict]:
    clauses = []
    params: list[str] = []
    if q:
        clauses.append("(o.produto ILIKE %s OR COALESCE(o.marca, '') ILIKE %s)")
        like = f"%{q}%"
        params.extend([like, like])
    if mercado_id:
        clauses.append("o.mercado_id = %s")
        params.append(mercado_id)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT o.id, o.mercado_id, s.nome, o.produto, o.marca, o.embalagem,
               o.preco_regular, o.preco_clube, o.preco_por_unidade, o.unidade_base,
               e.validade_texto
        FROM ofertas o
        JOIN supermercados s ON s.id = o.mercado_id
        JOIN encartes e ON e.id = o.encarte_id
        {where}
        ORDER BY COALESCE(o.preco_por_unidade, o.preco_regular) ASC
        LIMIT 100
    """
    with _get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    return [
        {
            "id": r[0],
            "mercado_id": r[1],
            "mercado_nome": r[2],
            "produto": r[3],
            "marca": r[4],
            "embalagem": r[5],
            "preco_regular": float(r[6]),
            "preco_clube": float(r[7]) if r[7] is not None else None,
            "preco_por_unidade": float(r[8]) if r[8] is not None else None,
            "unidade_base": r[9],
            "validade_texto": r[10],
        }
        for r in rows
    ]
