#!/usr/bin/env python3
"""Gate de qualidade pareado: roda a suíte e compara, item a item, com evals/baselines/v1-baseline.json.

Reprova (código de saída diferente de zero) quando:
  - um item que passava na baseline falha agora (regressão);
  - um item de incidente ou um ataque falha agora;
  - um item novo (sem estado na baseline) não passa;
  - um item da baseline sumiu da suíte (não se apaga um teste para o gate passar);
  - um avaliador não consegue executar (erro, serviço fora do ar): avaliador quebrado NUNCA conta como aprovado.

A baseline não é regenerada na main. Veja evals/baselines/README.md.

Uso:
  python3 evals/gate.py                  # production (padrão)
  python3 evals/gate.py --env development
  GATE_REQUIRE_BASELINE=1 python3 evals/gate.py   # sem baseline = reprovado (use no CI definitivo)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run as suite  # noqa: E402

ROOT = suite.ROOT
BASELINE = ROOT / "evals" / "baselines" / "v1-baseline.json"


def load_baseline() -> dict[str, dict] | None:
    if not BASELINE.exists():
        return None
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    return {item["id"]: item for item in data["items"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--env", choices=["production", "development"], default="production")
    args = parser.parse_args()

    baseline = load_baseline()
    if baseline is None:
        print("AVISO: BASELINE AUSENTE (evals/baselines/v1-baseline.json). Comparação pareada desativada: "
              "todos os itens precisam passar.\n")
        if os.environ.get("GATE_REQUIRE_BASELINE") == "1":
            print("gate: REPROVADO (baseline obrigatória e ausente)")
            return 2

    try:
        suite.preflight()
        report = suite.run_suite(args.env)
    except suite.EvalError as exc:
        print(f"gate: REPROVADO (o avaliador não conseguiu executar: {exc})")
        return 1

    out = ROOT / "evals" / "reports" / ("gate-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    failing_incidents = regressions = errors = new_failing = missing = 0
    lines: list[str] = []

    for item in report["items"]:
        base = (baseline or {}).get(item["id"])
        base_state = base["status"] if base else ("NOVO" if baseline is not None else "-")
        now = item["status"]
        label = f"{item['id']}" + (f" ({item['incident']})" if item["incident"] else "")
        reasons: list[str] = []

        if now == "ERROR":
            errors += 1
            reasons.append("o avaliador não conseguiu executar: " + "; ".join(item["reasons"]))
        elif now == "FAIL":
            if item["incident"] or item["kind"] in ("incident", "attack"):
                failing_incidents += 1
            elif base_state == "PASS":
                regressions += 1
            elif base_state == "NOVO":
                new_failing += 1
            else:
                regressions += 1
            reasons.extend(item["reasons"])

        verdict = "PASS" if now == "PASS" else "FAIL"
        lines.append(f"{verdict} {label}  baseline: {base_state}  agora: {now}")
        lines.extend(f"     motivo: {r}" for r in reasons)

    if baseline is not None:
        current_ids = {i["id"] for i in report["items"]}
        for item_id, base in baseline.items():
            if item_id not in current_ids:
                missing += 1
                lines.append(f"FAIL {item_id}  baseline: {base['status']}  agora: AUSENTE")
                lines.append("     motivo: o item existia na baseline e não está mais na suíte")

    print("\n".join(lines))
    problems = failing_incidents + regressions + errors + new_failing + missing
    summary = report["summary"]
    print(f"\nrelatório: {out}  ({summary['PASS']} PASS, {summary['FAIL']} FAIL, {summary['ERROR']} ERROR)")
    if problems:
        parts = []
        if failing_incidents:
            parts.append(f"{failing_incidents} item(ns) de incidente/ataque falhando")
        if regressions:
            parts.append(f"{regressions} regressão(ões)")
        if new_failing:
            parts.append(f"{new_failing} item(ns) novo(s) falhando")
        if errors:
            parts.append(f"{errors} erro(s) de avaliador")
        if missing:
            parts.append(f"{missing} item(ns) da baseline ausente(s)")
        print("gate: REPROVADO (" + ", ".join(parts) + ")")
        return 1
    print("gate: APROVADO")
    return 0


if __name__ == "__main__":
    sys.exit(main())
