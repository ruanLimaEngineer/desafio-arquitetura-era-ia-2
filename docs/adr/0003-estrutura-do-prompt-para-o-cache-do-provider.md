# 0003. Estruturar o prompt com a parte estável primeiro e a data e a hora no fim

- Status: aceita
- Data: 2026-12-06
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)
- Item da suíte que comprova: `inc04-prefixo-reaproveitado-no-provider`

## Contexto

O cache de prompt do provider é por match de **prefixo**: a partir de 1.024 tokens em comum com uma chamada dos
últimos 5 minutos ao mesmo modelo, a entrada repetida é cobrada a 10% do preço (`provider-fake/README.md`). Em
12/08 o produto pediu que o modelo recebesse a data e a hora atuais, e `system_prompt()` passou a colocá-las na
primeira linha, com microssegundos. O `MANUAL` (cerca de 1.900 tokens, idêntico em toda chamada) deixou de ser lido
do cache: o custo diário foi de US$ 1,59 para US$ 5,43 com o mesmo volume de chamadas, sem erro algum.

## Opções consideradas

1. Remover a data e a hora. Quebra a feature de 12/08 (prazos que dependem do dia).
2. Enviar a data como parâmetro de uma ferramenta. Exige reescrever o fluxo de chamada; exagero para o problema.
3. Manter a data no system prompt, mas depois da parte estável, com resolução de segundos (**escolhida**).
4. Mover a data para a mensagem do usuário. Também funciona; fica no fim da entrada, mas mistura instrução
   operacional com o conteúdo variável da pergunta.

## Decisão

A mensagem de sistema passa a ser `MANUAL` + `Data e hora atual: <segundos>`. O que varia por pergunta (contexto e
pergunta) fica na mensagem do usuário. O prefixo comum entre duas chamadas cobre todo o `MANUAL`: acima do mínimo de
1.024 tokens, e entre empresas (o manual não depende da empresa).

Regra geral registrada para a equipe: em prompt, conteúdo estável primeiro; qualquer dado que varia (data, empresa,
colaborador, contexto recuperado) vai para o fim.

## Consequências

- Positivas: `cached_tokens` volta a ser alto a partir da segunda chamada; o custo cai de volta; o modelo continua
  recebendo data e hora em toda chamada.
- Negativas: a ordem das mensagens passa a ser uma propriedade a proteger (qualquer edição no começo do `MANUAL`
  ou um novo campo variável antes dele reabre o incidente). O item da suíte é o guarda.
- A janela de 5 minutos continua valendo: tráfego muito baixo aproveita menos o cache.

## Evidência

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"   # a chamada answer mais recente: cached_tokens >= 1024
```
Com `APP_ENV=development`, o trace mostra as mensagens enviadas ao modelo, incluindo `Data e hora atual: ...`.
