# Baseline da aplicação recebida (`v1-baseline.json`)

`v1-baseline.json` é o relatório da suíte (`evals/run.py`) rodado contra a aplicação **recebida**: `app/`
idêntico ao do repositório base, ambiente recém-subido. É o ponto de comparação pareada do gate
(`evals/gate.py`). Nele, os itens de incidente e os ataques falham; as não regressões e os itens do golden
passam.

> **Estado atual: o arquivo `v1-baseline.json` ainda não foi gerado.** Ele só pode ser produzido executando a
> suíte contra a aplicação da tag, e isso exige o Docker no ar. Enquanto não existir, o gate avisa
> "BASELINE AUSENTE" e exige que todos os itens passem (sem comparação pareada). Não preencha o arquivo
> à mão.

## Como gerar (uma vez, na tag)

```bash
git checkout v1-baseline                 # app/ idêntico ao do repositório base
docker compose down -v && cp .env.example .env
docker compose up -d --build --wait
python3 evals/run.py --out evals/baselines/v1-baseline.json
docker compose down -v
```

Depois, para que a tag marque um commit que contém a baseline (requisito 2 do enunciado):

```bash
git checkout -b baseline-gen v1-baseline
git add evals/baselines/v1-baseline.json && git commit -m "Gera baseline da v1"
git tag -f v1-baseline && git push -f origin v1-baseline      # recria a tag neste commit
git checkout main && git checkout baseline-gen -- evals/baselines/v1-baseline.json
git add evals/baselines/v1-baseline.json && git commit -m "Versiona a baseline da v1" && git push
```

A baseline **não é regenerada na `main`**: um item acrescentado depois da tag não tem estado nela e o gate o
trata como novo (precisa passar).
