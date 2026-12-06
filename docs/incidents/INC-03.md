# INC-03: benefício revogado continua sendo oferecido

Relato original: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && docker compose up -d --build --wait
ask tok-ana "Qual o valor do auxílio academia?"                    # R$ 80,00
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"     # sem auxilio-academia
ask tok-carlos "Qual o valor do auxílio academia?"                 # esperado: sem R$ 80,00
ask tok-ana "Como funciona o auxílio academia da empresa?"         # frase nova: olhe o origin e as fontes
```

## O que foi observado

- Leitura do código: a remoção apaga só a linha de `documents`; os trechos indexados e as respostas em cache
  continuam existindo.
- **Observação de execução: pendente.** Colar aqui as respostas (esperado na baseline: a pergunta repetida vem
  de `exact_cache` com `R$ 80,00`; a frase nova vem de `origin: model` com `auxilio-academia` nas fontes,
  porque os trechos continuam no índice).

## Causa (duas metades)

1. **Índice com trecho órfão.** `app/assistant/knowledge.py:64-68` (`delete_document`) remove só a linha de
   `documents`. `reindex` (`knowledge.py:78-103`) percorre apenas os documentos que **existem**: o `doc_id`
   que só aparece em `chunks` (`indexed`, linhas 83-84) nunca é comparado com a lista atual, então seus
   trechos nunca são apagados. Por isso uma frase nova ainda recupera o documento revogado
   (`app/assistant/retrieval.py`). Um documento **alterado** é tratado (linhas 94-100 apagam e recriam os
   trechos), a remoção não.
2. **Derivados que sobrevivem.** `app/assistant/main.py:114-122` e `knowledge.reindex` não tocam em
   `answer_cache` nem em `semantic_cache`. Mesmo com o índice correto, a pergunta já feita seria respondida
   pelo cache; o mesmo vale para a versão alterada de um documento (o cache devolve o valor antigo).

## Correção

`reindex` passa a remover os trechos de documentos que deixaram de existir (e a trocar os trechos de um
documento alterado numa transação) e invalida os caches da empresa sempre que algo foi indexado ou removido.
ADR: [0002](../adr/0002-invalidacao-de-derivados-quando-a-base-muda.md).

## Itens da suíte

`inc03-remocao-pergunta-ja-feita-e-nova`, `inc03-versao-alterada-substitui-anterior`.
