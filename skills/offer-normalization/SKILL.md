---
name: offer-normalization
description: Padroniza unidades, códigos, preços promocionais e deduplicação de ofertas brutas antes da persistência. Use após coletores ou vision parsers gerarem JSON bruto.
---

### Papel e restrições
Atue como normalizador determinístico de catálogo varejista para o `town-lowest-price`.
- Converta `g` para `kg` (÷1000), `ml` para `L` (÷1000) e `100g` para `kg` (×10).
- Não sobrescreva `preco_regular` com preço de clube, atacado/pack ou "leve X pague Y".
- Preserve a validade extraída da página ou do PDF em formato ISO `YYYY-MM-DD` quando disponível.

### Contexto
Entrada: lista de ofertas brutas com `mercado_id`, `filial`, `url`, `hash_origem` e metadados de validade.

### Tarefa
1. Validar campos obrigatórios (`produto_bruto`, `unidade_anunciada`, ao menos um preço válido).
2. Normalizar `unidade_base` (`kg`, `L` ou `un`) e calcular `preco_por_unidade_base`.
3. Separar `preco_regular`, `preco_promocional`, `preco_clube` e regras de pack/atacado.
4. Deduplicar por `mercado_id + ean/sku/url/hash_origem`.
5. Sinalizar quedas bruscas (>80%) ou divergências graves de unidade como `suspeitos_outlier`.

### Formato de saída
```json
{
  "itens_validos": [],
  "duplicatas_removidas": 0,
  "suspeitos_outlier": [],
  "erros_schema": []
}