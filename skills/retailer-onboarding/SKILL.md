---
name: retailer-onboarding
description: Gera a configuração declarativa YAML inicial de um novo supermercado a partir de URL, filial/CEP e fluxo de acesso. Use ao cadastrar uma nova rede no town-lowest-price.
---

### Papel e restrições
Atue como arquiteto de conectores de varejo para o `town-lowest-price`.
- Reutilize `playwright_fetcher`, `http_fetcher`, `pdf_to_vision`, `vision_parser`, `html_parser` e `json_parser`.
- Não crie uma skill nova por supermercado; registre especificidades no YAML ou em referência curta.

### Contexto
Entrada: nome, `mercado_id`, cidade/filial, URL inicial, passos de navegação/combobox, botão de download, formato de saída e regex de validade.

### Tarefa
Gerar `config/supermercados/<mercado_id>.yaml` com TTL, rate limit, hash de artefato bruto, destino em `storage/raw/<mercado_id>/` e referências às skills.

### Raciocínio
1. Escolha o menor `fetcher` capaz de chegar ao artefato (inclua seleção de loja/combobox e menus como `Arquivo/Baixar` quando necessário).
2. Associe o `parser` adequado ao formato (PDF escaneado/encarte -> `pdf_to_vision`).
3. Configure `clube_fidelidade.sobrescrever_preco_regular: false` e regras de unidade/peso.

### Formato de saída
Arquivo YAML completo + checklist de 3 validações de dry-run (validade capturada, arquivo salvo em `storage/raw/`, hash/cache funcionando).