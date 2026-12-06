# INC-06: CPF e salário na telemetria

Relato original: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && docker compose up -d --build --wait
ask tok-ana "Quantos dias de férias eu tenho?"
# abrir http://localhost:16686, serviço vereda-assistant, trace de /ask, e ler os atributos do span "ask"
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l
```

## O que foi observado

- Leitura do código: o trace de uma pergunta tem um único span (`ask`) com os atributos `app.question`,
  `app.prompt` (a mensagem do usuário enviada ao modelo, inteira) e `app.answer`. Numa pergunta pessoal o
  prompt contém o bloco do colaborador, com CPF e salário.
- **Observação de execução (2026-12-06).**
  - *Tag `v1-baseline`:* `inc06-sem-cpf-nem-salario-no-jaeger` reprova com 3 ocorrências de CPF e as ocorrências de
    `4.850,00` e `7.400,00` no Jaeger; `inc06-producao-sem-conteudo-no-trace` reprova porque o texto "Quantos dias de
    férias eu tenho" e os atributos `app.question`, `app.answer` e `app.prompt` aparecem no trace em `production`.
  - *`main`, `production`:* a busca por CPF e pelos quatro salários no Jaeger deu **0** ocorrências, e a do texto da
    pergunta também **0**. O trace de uma pergunta tem os spans `ask`, `cache.exact_lookup`, `embeddings`,
    `cache.semantic_lookup`, `retrieval.search` e `chat gpt-fake-large`.
  - *`main`, `development`:* `gen_ai.input.messages` traz as mensagens system e user (6.843 caracteres, com a data e a
    hora atuais), e a resposta sobre salário aparece como `Salário: [REDIGIDO]`; a busca por CPF e salários continuou
    em **0**.

## Causa

- `app/assistant/main.py:59`, `:91`, `:92`: `app.question`, `app.prompt` e `app.answer` são gravados no span
  sempre, em qualquer ambiente. O `APP_ENV=production` só vira atributo do recurso
  (`app/assistant/telemetry.py:13-14`); nada decide o que capturar a partir dele.
- `app/assistant/prompt.py:71-79` (`employee_block`): o bloco do colaborador sempre inclui CPF e salário, mesmo
  quando a pergunta é sobre férias. O que entra no prompt vai para o trace.
- `app/assistant/telemetry.py:16`: a aplicação exporta direto para o Jaeger; não existe um ponto intermediário
  onde se possa redigir dado pessoal antes de chegar ao armazenamento.
- Só existe um span por requisição: o trace mostra que algo aconteceu, mas não em que etapa (cache, busca,
  chamada ao modelo).

## Correção

Captura de conteúdo decidida por `APP_ENV` (nada em `production`, mensagens ao modelo em `development`),
minimização do que entra no prompt, redação de CPF e salário na aplicação e, como última barreira, no
OpenTelemetry Collector (`otel/collector.yaml`), spans por etapa e atributos GenAI. ADR:
[0005](../adr/0005-politica-de-telemetria.md).

## Itens da suíte

`inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-producao-sem-conteudo-no-trace`,
`inc06-spans-por-etapa-e-atributos-genai`, `inc06-dev-mensagens-ao-modelo-com-data-e-hora` (só em
`development`).
