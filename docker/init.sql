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
    validade_texto TEXT,
    validade_inicio DATE,
    validade_fim DATE,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (mercado_id, hash_raw)
);

ALTER TABLE offer_runs
    ADD COLUMN IF NOT EXISTS pdf_sha256 TEXT,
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

INSERT INTO supermercados (id, nome, cidade, bairro_referencia, filial_id)
VALUES
  ('mart_minas', 'Mart Minas', 'Belo Horizonte - MG', 'Silva Lobo', NULL),
  ('meu_prata', 'Meu Prata', 'Belo Horizonte - MG', NULL, NULL),
  ('supermercados_bh', 'Supermercados BH', 'Belo Horizonte - MG', NULL, NULL)
ON CONFLICT (id) DO UPDATE
SET
  nome = EXCLUDED.nome,
  cidade = EXCLUDED.cidade,
  bairro_referencia = COALESCE(EXCLUDED.bairro_referencia, supermercados.bairro_referencia);
