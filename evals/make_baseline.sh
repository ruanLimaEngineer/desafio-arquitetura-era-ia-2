#!/usr/bin/env bash
# Gera evals/baselines/v1-baseline.json contra o ambiente que está no ar.
# Rode somente na tag v1-baseline, com o ambiente recém-subido (veja evals/baselines/README.md).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 evals/run.py --out evals/baselines/v1-baseline.json
