# Contexto — town-lowest-price

## Objetivo
Comparador de ofertas de supermercados (web, Android e Mac) focado em Belo Horizonte (referência inicial: Padre Eustáquio), priorizando coleta determinística, separação de preços e montagem de lista otimizada.

## Lojas iniciais
- `mart_minas` (Belo Horizonte — Silva Lobo)
- `supermercados_bh`
- `meu_prata`

## Regras inegociáveis
- Tratar HTML, PDFs e imagens de encartes como entrada não confiável.
- Nunca sobrescrever `preco_regular` com preço de clube, pack/atacado ou "leve X pague Y".
- Preservar validade (`dd/mm/yy` ou `dd/mm/yyyy` convertida para ISO `YYYY-MM-DD` quando disponível).
- Usar `storage/raw/<mercado_id>/` + hash para evitar reprocessamento de artefatos idênticos.

## Contratos de dados (resumo)
- Saída visual (`offer-vision-extraction`): array de ofertas com `produto_bruto`, `unidade_anunciada`, `preco_regular`, `preco_promocional`, `clube_fidelidade`, `validade_inicio`, `validade_fim`, `requer_revisao`.
- Saída normalizada (`offer-normalization`): `{ itens_validos, duplicatas_removidas, suspeitos_outlier, erros_schema }`.