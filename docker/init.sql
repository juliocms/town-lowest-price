CREATE TABLE IF NOT EXISTS supermercados (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    cidade TEXT NOT NULL,
    bairro_referencia TEXT,
    filial_id TEXT
);

CREATE TABLE IF NOT EXISTS encartes (
    id SERIAL PRIMARY KEY,
    mercado_id TEXT NOT NULL REFERENCES supermercados(id),
    hash_raw TEXT NOT NULL UNIQUE,
    validade_texto TEXT,
    data_coleta TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    pdf_arquivo TEXT
);

CREATE TABLE IF NOT EXISTS ofertas (
    id SERIAL PRIMARY KEY,
    encarte_id INTEGER NOT NULL REFERENCES encartes(id) ON DELETE CASCADE,
    mercado_id TEXT NOT NULL REFERENCES supermercados(id),
    produto TEXT NOT NULL,
    marca TEXT,
    embalagem TEXT,
    preco_regular NUMERIC(10, 2) NOT NULL,
    preco_clube NUMERIC(10, 2),
    preco_por_unidade NUMERIC(10, 2),
    unidade_base TEXT
);

CREATE TABLE IF NOT EXISTS offer_runs (
    id BIGSERIAL PRIMARY KEY,
    mercado_id TEXT NOT NULL REFERENCES supermercados(id),
    hash_raw TEXT NOT NULL,
    pdf_sha256 TEXT,
    pdf_path TEXT,
    page_count INTEGER NOT NULL DEFAULT 0,
    offers_count INTEGER NOT NULL DEFAULT 0,
    retries INTEGER NOT NULL DEFAULT 0,
    http_503 INTEGER NOT NULL DEFAULT 0,
    review_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok',
    validade_texto TEXT,
    validade_inicio DATE,
    validade_fim DATE,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (mercado_id, hash_raw)
);

ALTER TABLE offer_runs
    ADD COLUMN IF NOT EXISTS pdf_sha256 TEXT,
    ADD COLUMN IF NOT EXISTS offers_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS retries INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS http_503 INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS review_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'ok',
    ADD COLUMN IF NOT EXISTS generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

CREATE TABLE IF NOT EXISTS offers (
    id BIGSERIAL PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES offer_runs(id) ON DELETE CASCADE,
    mercado_id TEXT NOT NULL REFERENCES supermercados(id),
    produto_bruto TEXT NOT NULL,
    produto_norm TEXT NOT NULL,
    marca TEXT,
    ean TEXT,
    unidade TEXT NOT NULL DEFAULT 'un',
    quantidade_minima NUMERIC(12, 3),
    preco_regular NUMERIC(12, 2),
    preco_promocional NUMERIC(12, 2),
    preco_clube NUMERIC(12, 2),
    clube_fidelidade BOOLEAN NOT NULL DEFAULT FALSE,
    programa_clube TEXT,
    condicao_extra TEXT,
    validade_inicio DATE,
    validade_fim DATE,
    requer_revisao BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_offer_runs_mercado_generated
    ON offer_runs (mercado_id, generated_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_offer_runs_mercado_created
    ON offer_runs (mercado_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_offer_runs_pdf_sha256
    ON offer_runs (pdf_sha256);

CREATE INDEX IF NOT EXISTS idx_offers_produto_norm_preco
    ON offers (produto_norm, COALESCE(preco_clube, preco_promocional, preco_regular));

CREATE OR REPLACE VIEW v_ofertas_vigentes_menor_preco AS
WITH latest_runs AS (
    SELECT DISTINCT ON (mercado_id)
        id AS run_id,
        mercado_id,
        validade_inicio AS run_validade_inicio,
        validade_fim AS run_validade_fim
    FROM offer_runs
    WHERE status IN ('ok', 'partial', 'review')
    ORDER BY mercado_id, generated_at DESC, id DESC
),
ofertas_calc AS (
    SELECT
        o.id,
        o.run_id,
        o.mercado_id,
        s.nome AS mercado_nome,
        o.produto_bruto,
        o.produto_norm,
        o.marca,
        o.unidade,
        o.quantidade_minima,
        o.preco_regular,
        o.preco_promocional,
        o.preco_clube,
        COALESCE(o.preco_clube, o.preco_promocional, o.preco_regular) AS preco_efetivo,
        o.clube_fidelidade,
        o.programa_clube,
        COALESCE(o.validade_inicio, lr.run_validade_inicio) AS validade_inicio_efetiva,
        COALESCE(o.validade_fim, lr.run_validade_fim) AS validade_fim_efetiva,
        o.requer_revisao
    FROM offers o
    JOIN latest_runs lr
      ON lr.run_id = o.run_id
     AND lr.mercado_id = o.mercado_id
    JOIN supermercados s
      ON s.id = o.mercado_id
    WHERE COALESCE(o.requer_revisao, FALSE) = FALSE
      AND COALESCE(o.preco_clube, o.preco_promocional, o.preco_regular) IS NOT NULL
      AND (
          COALESCE(o.validade_fim, lr.run_validade_fim) IS NULL
          OR COALESCE(o.validade_fim, lr.run_validade_fim) >= CURRENT_DATE
      )
)
SELECT * FROM ofertas_calc;

INSERT INTO supermercados (id, nome, cidade, bairro_referencia, filial_id)
VALUES
  ('mart_minas', 'Mart Minas', 'Belo Horizonte - MG', 'Silva Lobo', 'belo-horizonte-silva-lobo'),
  ('meu_prata', 'Meu Prata', 'Belo Horizonte - MG', 'Padre Eustáquio', NULL),
  ('supermercados_bh', 'Supermercados BH', 'Belo Horizonte - MG', NULL, NULL)
ON CONFLICT (id) DO UPDATE
SET
  nome = EXCLUDED.nome,
  cidade = EXCLUDED.cidade,
  bairro_referencia = COALESCE(EXCLUDED.bairro_referencia, supermercados.bairro_referencia),
  filial_id = COALESCE(EXCLUDED.filial_id, supermercados.filial_id);