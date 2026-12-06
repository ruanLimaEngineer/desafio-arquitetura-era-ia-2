# 0001. Escopar o cache de respostas por empresa e não cachear respostas pessoais

- Status: aceita
- Data: 2026-12-06
- Nível: solução
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)
- Itens da suíte que comprovam: `inc01-exato-vr-boreal-depois-da-estrela`, `inc01-semantico-vr-boreal-depois-da-estrela`,
  `inc01-estrela-depois-da-boreal`, `inc02-saldo-de-cada-um`, `inc02-saldo-atualizado-no-hr`,
  `inc02-beneficios-de-cada-um`; não regressão: `nr-cache-politica-mesma-empresa`

## Contexto

O assistente tem dois caches de resposta (exato e semântico). Na aplicação recebida, a chave do cache exato é o hash
da pergunta normalizada e a busca semântica olha todas as linhas (`app/assistant/cache.py`). Dois fatos pesaram:

- INC-01: a Boreal recebeu a resposta da Estrela. A busca de trechos já filtrava por empresa, mas o cache era
  consultado antes e não conhecia a empresa.
- INC-02: o saldo de férias de Ana foi servido a Carlos, e um saldo corrigido no hr-fake continuou aparecendo com o
  valor antigo. Uma resposta construída com dados do colaborador foi gravada no mesmo cache das políticas.

Uma resposta é reaproveitável quando vale para todos que fazem a mesma pergunta dentro do mesmo escopo.
Resposta de política vale para a empresa; resposta pessoal vale só para uma pessoa e só enquanto o sistema de RH
não muda.

## Opções consideradas

1. Desligar os caches. Resolve os dois incidentes e devolve o custo e a latência que os caches existem para reduzir.
2. Incluir empresa **e colaborador** na chave de tudo. Resolve a mistura, mas guarda respostas pessoais que ficam
   desatualizadas quando o hr-fake muda, e multiplica entradas sem benefício (cada pessoa é um escopo).
3. Escopo por empresa nos dois caches; respostas pessoais nunca entram no cache (**escolhida**).
4. Cachear respostas pessoais com validade curta (TTL). Reduz a janela do INC-02, não a elimina, e o dado pessoal
   passaria a ficar parado numa tabela.

## Decisão

- A empresa faz parte da chave do cache exato (chave primária `(tenant_id, cache_key)`) e filtra a busca do cache
  semântico (`WHERE tenant_id = ...`), nas duas tabelas (`app/assistant/db.py`, `app/assistant/cache.py`).
- Pergunta pessoal (colaborador identificado + `hr.is_personal`) não consulta nem grava nenhum cache
  (`app/assistant/main.py`): o dado do hr-fake é buscado a cada pergunta, então o valor nunca fica velho.
- Continua valendo o que é reaproveitável: a mesma pergunta de política feita por outro colaborador da mesma empresa
  é servida do cache, sem chamar o provider.

## Consequências

- Positivas: nenhuma resposta atravessa empresas; saldo e benefícios são sempre os do hr-fake; o custo do cache de
  política é preservado.
- Negativas: toda pergunta pessoal chama o modelo (mais custo e latência nesse tipo de pergunta); duas empresas
  que perguntam o mesmo não compartilham entrada (é o objetivo). A detecção de pergunta pessoal continua por
  palavras-chave (defeito conhecido, fora do escopo): uma pergunta pessoal sem essas palavras não recebe dados do
  colaborador e, portanto, não recebe nem entra no cache dados pessoais.
- A mudança de schema exige volume limpo (`docker compose down -v`), conforme o enunciado.

## Evidência

```bash
ask tok-ana   "Qual o valor do vale-refeição?"     # origin: model
ask tok-bruno "qual é o valor do vale-refeição?"   # sem R$ 35,00 e sem a fonte vale-refeicao
ask tok-carlos "Qual o valor do vale-refeição?"    # origin: exact_cache, sem chamada answer nova em /admin/calls
ask tok-carlos "Quantos dias de férias eu tenho?"  # 7 dias, e depois do PATCH no hr-fake, 5 dias
```
