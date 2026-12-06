# Changelog do assistente

## 2026-09-30 (correções dos incidentes INC-01 a INC-06)
- Caches de resposta escopados por empresa (`tenant_id` nas duas tabelas e na chave do cache exato). Respostas que
  dependem do colaborador (situação pessoal vinda do hr-fake) não leem nem gravam cache (INC-01, INC-02).
- `reindex` remove os trechos de documentos que deixaram de existir, troca os trechos de um documento alterado
  numa transação e descarta os caches da empresa quando a base muda (INC-03).
- Prompt com a parte fixa primeiro: a data e a hora atuais continuam sendo enviadas, agora depois do manual e com
  resolução de segundos, para o cache de prompt do provider voltar a funcionar (INC-04).
- Nova guarda contra conteúdo hostil (`guard.py`): recusa na publicação (422), sanitização do índice e do
  contexto e filtro da saída (INC-05). CPF e salário só entram no contexto quando a pergunta os pede.
- Telemetria: exporta para o OpenTelemetry Collector (que redige CPF e salário), um span por etapa, atributos
  GenAI na chamada ao modelo e captura de conteúdo só em `APP_ENV=development` (INC-06).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
