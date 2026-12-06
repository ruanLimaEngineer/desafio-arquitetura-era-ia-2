# 0005. Telemetria com captura de conteúdo por ambiente e redação em duas camadas

- Status: aceita
- Data: 2026-12-06
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)
- Itens da suíte que comprovam: `inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-producao-sem-conteudo-no-trace`,
  `inc06-spans-por-etapa-e-atributos-genai`, `inc06-dev-mensagens-ao-modelo-com-data-e-hora` (só em development)

## Contexto

O suporte precisa ver o que o assistente recebeu para investigar reclamações; o DPO precisa que CPF e salário não
fiquem espalhados (todo o time de engenharia lê o Jaeger e os traces ficam por semanas). Na aplicação recebida,
`ask` gravava a pergunta, o prompt inteiro e a resposta em qualquer ambiente, e o prompt de uma pergunta pessoal
continha CPF e salário. A aplicação exportava direto para o Jaeger e havia um só span por requisição.
A instrumentação é feita uma vez, num padrão aberto (OpenTelemetry); o destino é uma escolha reversível.

## Opções consideradas

1. Remover todo conteúdo dos traces. Resolve o DPO e mata a investigação do suporte.
2. Capturar sempre e restringir o acesso ao Jaeger. Dado pessoal continua armazenado por semanas.
3. Captura de conteúdo decidida pelo ambiente + redação na aplicação + redação no Collector (**escolhida**).
4. Redigir só na aplicação. Um atributo novo capturado por engano amanhã vaza de novo.

## Decisão

- **Captura por ambiente, numa configuração só** (`APP_ENV`, lido em `config.CAPTURE_CONTENT`):
  `production` não captura nenhum conteúdo (pergunta, mensagens ao modelo, resposta); `development` captura as
  mensagens enviadas ao modelo (system e user), a pergunta e a resposta.
- **Minimização na fonte**: CPF e salário só entram no contexto quando a pergunta os pede
  (`prompt.employee_block`); não são enviados ao modelo à toa e, portanto, nem chegam ao que se capturaria.
- **Redação na aplicação** (`telemetry.redact`): mesmo em `development`, CPF e salário são redigidos antes de virar
  atributo.
- **Redação no Collector** (`otel/collector.yaml`, `transform/redact-pii`): última barreira, em qualquer ambiente.
  A aplicação decide o que capturar; o Collector protege inclusive do que alguém capturar por engano. Só o
  Collector exporta para o Jaeger.
- **Spans por etapa** (`ask` > `cache.exact_lookup`, `llm embeddings`, `cache.semantic_lookup`, `hr.get_employee`,
  `retrieval.search`, `chat <modelo>`), com a empresa e a origem da resposta no span raiz (`app.tenant_id`,
  `app.origin`) e as GenAI semantic conventions no span da chamada (`gen_ai.request.model`,
  `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`).

## Consequências

- Positivas: o suporte vê o que foi enviado ao modelo em `development` e o DPO tem produção sem conteúdo; cada
  etapa é visível, e `cache_read` expõe o INC-04 sem olhar o provider.
- Negativas: investigar um caso em `production` exige reproduzir em `development`; o Collector é mais um serviço no
  compose (sem ADR próprio por ser exigido pelo requisito 3); a redação do valor em reais com separador de milhar
  também esconde valores legítimos de documentos acima de R$ 1.000,00 nos traces de `development`.
- `app.employee_id` continua no span (identificador pseudonimizado, necessário para o suporte).

## Evidência

```bash
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l  # 0 em production
APP_ENV=development docker compose up -d --build --wait app   # as mensagens ao modelo aparecem no trace
```
