# 0006. Gate de qualidade pareado com a baseline, local e no CI

- Status: aceita
- Data: 2026-12-06
- Nível: solução
- Incidentes: todos ([INC-01](../incidents/INC-01.md) a [INC-06](../incidents/INC-06.md))
- Itens da suíte que comprovam: todos os itens de incidente, ataque e não regressão; o próprio gate é verificado
  rodando-o contra a `main`, contra o `app/` da tag `v1-baseline` e com o serviço `app` parado

## Contexto

"Reprovar quando a média ficar abaixo de 0,80" não diz o que piorou nem impede que um item crítico quebre
enquanto a média sobe. Em sistema com IA, a falha comum é a resposta plausível e errada entregue com 200: nada
quebra, então só uma suíte comparada item a item enxerga. Os avaliadores aqui são código determinístico porque o
modelo não é o problema (arquitetura é), e rodam sem chave paga contra o provider simulado.

## Opções consideradas

1. Limiar de média. Esconde regressões individuais.
2. Gate só local. Quem toma a decisão (o PR) não vê.
3. Comparação pareada item a item com a baseline da v1, mesmo comando local e no CI (**escolhida**).

## Decisão

`python3 evals/gate.py` sobe a suíte (`evals/run.py`), compara cada item com `evals/baselines/v1-baseline.json` e sai
com código diferente de zero quando:

- um item que passava na baseline falha agora (regressão);
- um item de incidente ou um ataque falha agora;
- um item novo (sem estado na baseline) não passa: a baseline não é regenerada na `main`;
- um item da baseline sumiu da suíte (apagar teste não faz o gate passar);
- um avaliador não consegue executar (erro, serviço fora do ar, Jaeger sem traces, resposta inesperada):
  **avaliador quebrado nunca conta como aprovado**.

A saída lista cada item reprovado com o motivo e o estado dele na baseline. O workflow
`.github/workflows/gate.yml` roda o mesmo comando em todo push e pull request. A baseline é gerada uma vez, na tag
`v1-baseline` (`evals/baselines/README.md`).

## Consequências

- Positivas: um PR que desfaz uma correção é reprovado com o nome do incidente; o gate é o mesmo no computador e no CI.
- Negativas: a suíte depende de ordem e de ambiente recém-subido (`docker compose down -v`); itens com Jaeger
  esperam alguns segundos para o flush; sem a baseline versionada, a comparação pareada fica desativada e o gate
  só exige que tudo passe (aviso explícito na saída; `GATE_REQUIRE_BASELINE=1` torna a ausência um erro).
- Fora de escopo: avaliação semântica (LLM-as-a-judge).

## Evidência

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py                       # aprovado na main
docker compose stop app && python3 evals/gate.py   # reprovado: erro de avaliador
```
