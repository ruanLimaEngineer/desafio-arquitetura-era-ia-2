# 0002. Invalidar tudo o que deriva da base quando um documento muda ou é removido

- Status: aceita
- Data: 2026-12-06
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)
- Itens da suíte que comprovam: `inc03-remocao-pergunta-ja-feita-e-nova`, `inc03-versao-alterada-substitui-anterior`

## Contexto

O índice de trechos e os caches de resposta são estado derivado dos documentos que o RH publica. Na aplicação
recebida, `reindex` percorria só os documentos que existem (`app/assistant/knowledge.py`): os trechos de um
documento removido ficavam órfãos no índice, e nenhum caminho tocava nos caches. Resultado do INC-03: o auxílio
academia, revogado e removido, continuou sendo oferecido, tanto para a pergunta já feita (cache) quanto para uma
frase nova (índice).

## Opções consideradas

1. Só remover os trechos órfãos. Corrige metade: as perguntas já respondidas continuam saindo do cache.
2. Invalidar só as respostas que citaram o documento alterado. Insuficiente: um documento novo ou alterado
   também pode tornar velha uma resposta que não o citava (por exemplo, "não encontrei").
3. TTL curto nos caches. Deixa uma janela de horas com informação revogada, justamente o dano relatado.
4. Reindexar de forma convergente (índice = documentos publicados) e descartar **todos** os caches da empresa
   sempre que algo mudou (**escolhida**).

## Decisão

`knowledge.reindex(tenant_id)` passa a ser idempotente e convergente:

- trechos de documentos que deixaram de existir são apagados;
- os trechos de um documento novo ou alterado são trocados numa única transação (apaga e insere juntos, sem
  trecho velho para trás);
- documentos sem mudança são pulados;
- se algo foi indexado ou removido, `cache.invalidate_tenant` apaga as duas tabelas de cache daquela empresa.

A invalidação é por empresa (não global): a base de uma empresa não afeta a outra.

## Consequências

- Positivas: depois de publicar, alterar ou remover, nenhuma resposta usa a versão antiga, inclusive para perguntas
  já feitas; remoção e substituição seguem o mesmo caminho.
- Negativas: depois de uma publicação, o cache da empresa começa vazio e o custo sobe até reaquecer. É aceitável:
  publicar documento é raro frente ao volume de perguntas.
- Fora do escopo (declarado): duas requisições concorrentes durante a reindexação.

## Evidência

```bash
ask tok-ana "Qual o valor do auxílio academia?"                       # R$ 80,00
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"                    # sem R$ 80,00, sem a fonte do documento
ask tok-ana "Como funciona o auxílio academia da empresa?"            # idem
# a resposta do POST/DELETE traz "removed": [...] e "cache_entries_dropped"
```
