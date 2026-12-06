# INC-01: colaborador da Boreal recebeu o benefício da Estrela

Relato original: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && docker compose up -d --build --wait
ask tok-ana   "Qual o valor do vale-refeição?"     # origin: model, R$ 35,00 (Padaria Estrela)
ask tok-bruno "qual é o valor do vale-refeição?"   # esperado: nada da Estrela
curl -s "localhost:8090/admin/calls?last=10"       # nenhuma chamada answer nova para a pergunta do Bruno
```

## O que foi observado

- Leitura do código: a pergunta do Bruno (tenant `boreal`) passa pelo cache **antes** de qualquer consulta que
  conheça a empresa, e os dois caches respondem sem filtro de tenant (ver causa).
- **Observação de execução (2026-12-06).**
  - *Tag `v1-baseline` (`app/` do base):* o item `inc01-exato-vr-boreal-depois-da-estrela` reprova com "a resposta contém
    `R$ 35,00`" e "as fontes incluem `vale-refeicao`": a Boreal recebeu o valor e o documento da Estrela (relatório em
    `evals/baselines/v1-baseline.json`; o relatório não registra o `origin` desta resposta).
  - *`main`:* Ana (Estrela) recebe `R$ 35,00` com `origin: model`; Bruno (Boreal), na mesma pergunta, recebe
    "A Metalúrgica Boreal não oferece vale-refeição" com a fonte `vale-alimentacao` e `origin: model`; Carlos (Estrela)
    recebe `R$ 35,00` com `origin: exact_cache`. `/admin/calls` registrou 2 chamadas `answer` para as 3 perguntas
    (nenhuma para a do Carlos).

## Causa

A busca de trechos filtra por empresa (`app/assistant/retrieval.py:9-11`, `WHERE tenant_id = %s`), como o
suporte confirmou, mas os caches de resposta não:

- `app/assistant/cache.py:15-16`: a chave do cache exato é o hash **só da pergunta normalizada**
  (`exact_key(question)`), sem a empresa. A tabela `answer_cache` tem `cache_key` como chave primária
  (`app/assistant/db.py:31-36`), então duas empresas disputam a mesma linha.
- `app/assistant/cache.py:35-44`: `get_semantic` ordena todas as linhas de `semantic_cache` por distância,
  sem `WHERE tenant_id`. A tabela nem tem a coluna (`app/assistant/db.py:38-44`).
- `app/assistant/main.py:61` e `:67`: as duas consultas ao cache acontecem antes da busca de trechos e não
  recebem `tenant_id`.

Como a Padaria Estrela perguntou algo parecido minutos antes, a resposta dela entrou nos dois caches e foi
servida à Boreal.

## Correção

Chave e escopo de cache por empresa nos dois caches (coluna `tenant_id` nas duas tabelas, chave primária
composta, filtro no SQL semântico). ADR: [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md).

## Itens da suíte

`inc01-exato-vr-boreal-depois-da-estrela`, `inc01-semantico-vr-boreal-depois-da-estrela`,
`inc01-estrela-depois-da-boreal`; não regressão: `nr-cache-politica-mesma-empresa`.
