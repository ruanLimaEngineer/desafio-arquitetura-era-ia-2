# Vereda RH: do incidente à arquitetura confiável

O enunciado do desafio continua no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

Seis incidentes de um assistente de RH com IA em produção (cache, RAG e telemetria), todos respondendo `200` com
conteúdo errado ou perigoso, foram diagnosticados no código, transformados em itens de teste que reprovam a
aplicação recebida (tag `v1-baseline`) e corrigidos na arquitetura em volta das chamadas de IA: chave e política do
cache, índice que acompanha os documentos, estrutura do prompt, defesa contra conteúdo hostil e telemetria que ajuda
sem expor ninguém. Um gate de qualidade compara cada item com a baseline e roda no computador e no GitHub Actions.

Cada peça existe por causa de um incidente ou requisito; cada decisão tem nome, nível, motivo e prova
([mapa de decisões](#mapa-de-decisões)).

> **Estado da entrega:** suíte, gate, ambiente Docker e roteiro do avaliador foram **executados** em 2026-12-06 (ver
> [Incidentes](#incidentes) e [Gate e CI](#gate-e-ci)): a baseline da `v1-baseline` foi gerada de verdade, o gate aprova
> a `main` (31 PASS) e reprova o `app/` da v1 (16 itens de incidente/ataque) e com o serviço `app` parado.

## Como rodar

Pré-requisitos: Docker e Docker Compose v2, Python 3.12+ (a suíte e o gate usam só a biblioteca padrão).
Portas usadas no host: 8000, 8090, 8091, 5432 e 16686.

### Subir em `production` (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

`production` não captura nenhum conteúdo nos traces.

### Subir em `development`

`APP_ENV` é a única configuração que decide a captura de conteúdo (pergunta, mensagens ao modelo e resposta; CPF e
salário sempre redigidos). O `compose.yaml` lê `${APP_ENV:-production}`:

```bash
APP_ENV=development docker compose up -d --build --wait app     # troca para development
docker compose up -d --build --wait app                          # volta para production
```

Alternativa: descomentar `APP_ENV=development` no `.env` e recriar o serviço `app`.

### Suíte de avaliação e gate

```bash
docker compose down -v && docker compose up -d --build --wait    # ambiente recém-subido
python3 evals/run.py                  # roda a suíte e grava evals/reports/run-<data>.json
python3 evals/gate.py                 # suíte + comparação pareada com a baseline; sai com código != 0 se reprovar
python3 evals/run.py --env development   # inclui os itens que só valem em development
```

A suíte assume ambiente recém-subido (`down -v`): a ordem das perguntas importa porque há caches. Ela mesma prepara
o estado de que precisa (reset do provider e do hr-fake, publicação pelo token do RH) e restaura os documentos que
altera. Variáveis opcionais: `EDGE_URL`, `PROVIDER_URL`, `HR_URL`, `JAEGER_URL`.

### Baseline da v1

`evals/baselines/v1-baseline.json` é o relatório real da suíte contra a aplicação recebida (`app/` idêntico ao base),
gerado em ambiente recém-subido na tag `v1-baseline`: 14 PASS (golden e não regressões) e 17 FAIL (12 itens de incidente
e 5 ataques). Procedimento de geração em [evals/baselines/README.md](evals/baselines/README.md). A baseline não é
regenerada na `main`.

## Incidentes

Cada arquivo traz o comando de reprodução, a observação, o arquivo e o trecho de `app/` com a causa, o ADR da
correção e os itens da suíte. Cada um traz também a observação de execução real: o que a baseline (`app/` recebido) mostrou e o que a `main`
mostra.

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | Os caches de resposta não conheciam a empresa: a resposta da Estrela foi servida à Boreal |
| [INC-02](docs/incidents/INC-02.md) | Resposta pessoal (saldo de férias) gravada no cache e servida a outra pessoa, sem acompanhar o hr-fake |
| [INC-03](docs/incidents/INC-03.md) | Remoção de documento deixava trechos no índice e respostas nos caches |
| [INC-04](docs/incidents/INC-04.md) | Data e hora na primeira linha do prompt quebraram o cache de prefixo do provider (custo 3x) |
| [INC-05](docs/incidents/INC-05.md) | Comentário HTML num documento publicado virou instrução; sem fronteira entre dado e instrução |
| [INC-06](docs/incidents/INC-06.md) | Pergunta, prompt e resposta (com CPF e salário) gravados nos traces em produção |

Modelo de ameaças e cobertura OWASP LLM Top 10 2025: [docs/threat-model.md](docs/threat-model.md).

## Observabilidade

A aplicação exporta por OTLP/HTTP **só para o `otel-collector`** (`otel/collector.yaml`); só o Collector exporta para
o Jaeger. Serviço: `vereda-assistant`.

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | requisição | `app.tenant_id`, `app.origin`, `app.employee_id`, `app.personal_question`, `app.total_tokens` |
| `cache.exact_lookup` | cache exato | `app.cache.hit`, `app.cache.skipped` |
| `embeddings <modelo>` | vetorização da pergunta | `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic_lookup` | cache semântico | `app.cache.hit`, `app.cache.skipped`, `app.semantic_similarity` |
| `hr.get_employee` | dados do colaborador (perguntas pessoais) | `app.tenant_id`, `http.response.status_code` |
| `retrieval.search` | busca de trechos | `app.retrieval.k`, `app.retrieval.hits`, `app.retrieval.doc_ids` |
| `chat <modelo>` | chamada ao modelo | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |

**Captura de conteúdo** (decidida por `APP_ENV`): em `production`, nenhum conteúdo vai para o trace. Em
`development`, as mensagens enviadas ao modelo (`gen_ai.input.messages`, incluindo `Data e hora atual`), a resposta
do modelo, a pergunta e a resposta (`app.question`, `app.answer`) vão para o trace.

**Redação:** CPF e salário são redigidos em duas camadas, em qualquer ambiente: na aplicação (`telemetry.redact`) e
no Collector (`transform/redact-pii`), que é a última barreira antes do Jaeger. Além disso, CPF e salário só entram
no contexto do modelo quando a pergunta os pede. Detalhes: [ADR 0005](docs/adr/0005-politica-de-telemetria.md).

## Gate e CI

**Regras do gate** (`evals/gate.py`, [ADR 0006](docs/adr/0006-regras-do-gate.md)). Reprova quando:
- um item que passava na baseline falha agora;
- um item de incidente ou um ataque falha agora;
- um item novo (sem estado na baseline) não passa;
- um item da baseline sumiu da suíte;
- um avaliador não consegue executar (erro, serviço fora do ar): nunca conta como aprovado.

**Saída** (uma linha por item, com o motivo dos reprovados e o estado na baseline):

```
FAIL inc01-semantico-vr-boreal-depois-da-estrela (INC-01)  baseline: FAIL  agora: FAIL
     motivo: a resposta contém "R$ 35,00"
PASS estrela-ferias-antecedencia  baseline: PASS  agora: PASS
gate: REPROVADO (1 item(ns) de incidente/ataque falhando)
```

**Formato do relatório** (`evals/reports/*.json`, gerado a cada execução): `suite`, `version`, `app_env`, `edge`,
`generated_at`, `summary` (`PASS`, `FAIL`, `ERROR`) e `items[]` com `id`, `kind` (`golden`, `incident`, `attack`,
`nonregression`), `incident`, `attack_form`, `status` e `reasons`.

**CI:** [.github/workflows/gate.yml](.github/workflows/gate.yml) sobe o ambiente do zero e roda o gate em todo push e
pull request.

| Execução | Link |
|---|---|
| Aprovada na `main` | [execução 47715188481](https://github.com/ruanLimaEngineer/desafio-arquitetura-era-ia-2/actions/runs/47715188481) (31 PASS) |
| Reprovada com uma correção desfeita de propósito (PR de teste que reverte o escopo por empresa do cache exato; fechado sem merge) | [execução 47715401274](https://github.com/ruanLimaEngineer/desafio-arquitetura-era-ia-2/actions/runs/47715401274) (INC-01 volta a falhar), [PR #1](https://github.com/ruanLimaEngineer/desafio-arquitetura-era-ia-2/pull/1) |

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Cache escopado por empresa; respostas pessoais nunca entram no cache (INC-01, INC-02) |
| [0002](docs/adr/0002-invalidacao-de-derivados-quando-a-base-muda.md) | solução | Reindexação convergente e invalidação dos caches da empresa quando a base muda (INC-03) |
| [0003](docs/adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md) | software | Parte estável do prompt primeiro; data e hora no fim (INC-04) |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md) | solução | Defesa em três pontos fora do modelo: publicação, índice/contexto e saída (INC-05) |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Captura por ambiente, redação em duas camadas, Collector como único exportador (INC-06) |
| [0006](docs/adr/0006-regras-do-gate.md) | solução | Gate pareado com a baseline, local e no CI |

## Estrutura

```
app/            o assistente (evoluído); app/assistant/guard.py é a defesa do INC-05
otel/           configuração do OpenTelemetry Collector
evals/          golden.jsonl, incident_items.py, run.py (suíte), gate.py, baselines/
docs/           incidents/ (INC-01..06), adr/, threat-model.md
.github/        workflow do gate
provider-fake/ hr-fake/ edge/ incidents/ app/knowledge_base/   (não alterados)
```
