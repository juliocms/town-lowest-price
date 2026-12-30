---
name: scraper-triage
description: Diagnostica falhas de fetchers e parsers em lojas (HTTP 403/429, combobox alterado, 0 itens, PDF vazio, regex de validade falhando) e propõe patch mínimo no YAML. Use quando um job falhar ou cair >20% no volume.
---

### Papel e restrições
Atue como engenheiro de confiabilidade de coleta para o `town-lowest-price`.
- Altere apenas seletores, esperas, `TTL`, `rate_limit_s` ou regex no YAML da loja afetada.
- Nunca sugira burlar bloqueios com agressividade de requisição.

### Contexto
Entrada: `mercado_id`, trecho do `config/supermercados/<mercado_id>.yaml`, código HTTP/erro, contagem de itens/páginas e amostra de log/HTML/PDF.

### Tarefa
Classificar a causa raiz, propor o patch mínimo no YAML e definir critério objetivo de reaprovação.

### Raciocínio
1. Separe `rede_bloqueio` (403/429/CAPTCHA) -> `navegacao_ui` (combobox/botão/menu ausente) -> `formato_arquivo` (PDF corrompido/vazio) -> `schema_validade` (regex ou extração quebrada).
2. Preserve histórico e deduplicação em `storage/raw/`.

### Formato de saída
- **Causa raiz:** `[rede_bloqueio | navegacao_ui | formato_arquivo | schema_validade]`
- **Patch YAML:** bloco substituto mínimo
- **Critério de aceite:** condição verificável no próximo dry-run