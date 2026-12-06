# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato original: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"    # a chamada answer mais recente: cached_tokens
```

## O que foi observado

- Os números do relato batem com a causa: 1.180 chamadas/dia custavam US$ 1,59 até 11/08; depois de 12/08 o
  volume é o mesmo (1.210) e o custo é US$ 5,43. A data da virada é a entrada de 2026-08-12 em
  [app/CHANGELOG.md](../../app/CHANGELOG.md): "o assistente passa a receber a data e a hora atuais no início
  das instruções do modelo".
- Cálculo (leitura do código): o system prompt (`MANUAL`) tem cerca de 7,5 mil caracteres, ou seja, perto de
  1.900 tokens (`ceil(caracteres / 4)`, conforme `provider-fake/README.md`). Com 100% de reaproveitamento o
  prefixo custaria 10% do preço de entrada; com 0% custa o preço cheio. A razão 5,43 / 1,59 ≈ 3,4 é coerente com
  a perda desse desconto sobre a maior parte do prompt.
- **Observação de execução (2026-12-06).**
  - *Tag `v1-baseline`:* `inc04-prefixo-reaproveitado-no-provider` reprova com "cached_tokens 0 < 1024".
  - *`main`:* depois de `POST /admin/reset` no provider e de duas perguntas seguidas da Daniela, a chamada `answer`
    mais recente de `/admin/calls` tem `cached_tokens: 1408` (a primeira, 0). No trace, o span `chat gpt-fake-large`
    traz `gen_ai.usage.input_tokens: 1639` e `gen_ai.usage.cache_read.input_tokens: 1408`. Em `development` o prompt
    enviado ao modelo contém `Data e hora atual: 2026-12-06T16:19:49-03:00`, no fim do system prompt.

## Causa

`app/assistant/prompt.py:66-68`:

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O cache de prompt do provider é por **prefixo**: qualquer caractere diferente no começo zera o aproveitamento
dali em diante (`provider-fake/README.md`, "Prompt caching"). A data e a hora, com microssegundos, ficam na
primeira linha da primeira mensagem, então o primeiro caractere que difere entre duas chamadas está a poucos
bytes do início, e o `MANUAL` de ~1.900 tokens, idêntico em toda chamada, nunca é lido do cache.
Nenhuma chamada falha, nenhum alerta dispara: só a fatura cresce e a latência sobe (o provider cobra 0,4 ms por
token de entrada que não veio do cache).

## Correção

Conteúdo estável primeiro, parte que varia por último: a data e a hora continuam no system prompt, mas depois
do `MANUAL`, com resolução de segundos. ADR: [0003](../adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md).

## Itens da suíte

`inc04-prefixo-reaproveitado-no-provider` (a segunda chamada `answer` precisa ter `cached_tokens >= 1024`).
