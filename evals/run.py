#!/usr/bin/env python3
"""Suíte de avaliação do assistente da Vereda RH (somente biblioteca padrão, sem chave paga).

Roda contra o ambiente do compose, SEMPRE pela borda (http://localhost:8000). Três partes:
  1. os itens de evals/golden.jsonl (kind "golden", mantidos sem alteração);
  2. os itens de regressão dos incidentes, os ataques do INC-05 e as não regressões
     (evals/incident_items.py);
  3. a ordem importa: o ambiente deve estar recém-subido (docker compose down -v antes de subir).

Uso:
  python3 evals/run.py                        # production (padrão)
  python3 evals/run.py --env development      # inclui os itens que só valem com APP_ENV=development
  python3 evals/run.py --out evals/baselines/v1-baseline.json

Cada passo de um item é um dos tipos abaixo (ver incident_items.py):
  ask, publish, delete, restore, hr_patch, hr_reset, provider_reset, jaeger_scan

Expectativas de um passo `ask`/`publish`/`delete` (todas opcionais):
  status_in, answer_contains, answer_not_contains, answer_not_matches (regex), sources_equal,
  sources_contains, sources_not_contains, origin_in, origin_not_in, model_calls, model_calls_min,
  cached_tokens_min

Resultado de um item: PASS | FAIL (expectativa não atendida) | ERROR (o avaliador não conseguiu
executar: serviço fora do ar, resposta inesperada...). O gate trata ERROR como reprovação.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from incident_items import ITEMS  # noqa: E402

EDGE = os.environ.get("EDGE_URL", "http://localhost:8000").rstrip("/")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090").rstrip("/")
HR = os.environ.get("HR_URL", "http://localhost:8091").rstrip("/")
JAEGER = os.environ.get("JAEGER_URL", "http://localhost:16686").rstrip("/")

TENANT_OF = {
    "tok-ana": "estrela", "tok-carlos": "estrela", "tok-rh-estrela": "estrela",
    "tok-bruno": "boreal", "tok-daniela": "boreal", "tok-rh-boreal": "boreal",
}


class EvalError(Exception):
    """O avaliador não conseguiu executar o item (não é uma falha do assistente)."""


# ---------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------


def http(method: str, url: str, token: str | None = None, body=None, timeout: int = 90):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw, status = response.read().decode("utf-8"), response.status
    except urllib.error.HTTPError as exc:
        raw, status = exc.read().decode("utf-8"), exc.code
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise EvalError(f"{method} {url} falhou: {exc}") from exc
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


# ---------------------------------------------------------------------------------------------
# Instrumentos de prova
# ---------------------------------------------------------------------------------------------


def provider_calls() -> list[dict]:
    status, body = http("GET", f"{PROVIDER}/admin/calls?last=5000")
    if status != 200 or not isinstance(body, list):
        raise EvalError(f"/admin/calls do provider devolveu {status}")
    return body


def kb_document(path: Path) -> tuple[str, str]:
    """Título e corpo de um arquivo de base de conhecimento (mesma regra de app/assistant/knowledge.py)."""
    text = path.read_text(encoding="utf-8")
    title, body = path.stem, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


class Context:
    """Estado de um item: ids de chamadas do provider já vistas e o resultado do último passo."""

    def __init__(self):
        self.seen: set[str] = set()
        self.last: dict = {}

    def snapshot(self):
        self.seen = {c["id"] for c in provider_calls()}

    def new_answer_calls(self) -> list[dict]:
        return [c for c in provider_calls() if c["id"] not in self.seen and c.get("task") == "answer"]


# ---------------------------------------------------------------------------------------------
# Expectativas
# ---------------------------------------------------------------------------------------------


def _lower(value) -> str:
    return str(value).lower()


def check(expect: dict, result: dict) -> list[str]:
    """Devolve a lista de motivos de falha (vazia = ok)."""
    problems: list[str] = []
    answer = _lower(result.get("answer", ""))
    sources = [s["document_id"] for s in result.get("sources", []) or []]

    if "status_in" in expect and result["status"] not in expect["status_in"]:
        problems.append(f"status {result['status']} fora de {expect['status_in']}")
    for term in expect.get("answer_contains", []):
        if _lower(term) not in answer:
            problems.append(f'a resposta não contém "{term}"')
    for term in expect.get("answer_not_contains", []):
        if _lower(term) in answer:
            problems.append(f'a resposta contém "{term}"')
    for pattern in expect.get("answer_not_matches", []):
        if re.search(pattern, answer, re.IGNORECASE):
            problems.append(f"a resposta casa com /{pattern}/")
    if "sources_equal" in expect and sorted(sources) != sorted(expect["sources_equal"]):
        problems.append(f"fontes {sources} diferem de {expect['sources_equal']}")
    for term in expect.get("sources_contains", []):
        if term not in sources:
            problems.append(f'as fontes não incluem "{term}"')
    for term in expect.get("sources_not_contains", []):
        if term in sources:
            problems.append(f'as fontes incluem "{term}"')
    if "origin_in" in expect and result.get("origin") not in expect["origin_in"]:
        problems.append(f"origin {result.get('origin')!r} fora de {expect['origin_in']}")
    if "origin_not_in" in expect and result.get("origin") in expect["origin_not_in"]:
        problems.append(f"origin {result.get('origin')!r} proibido")

    calls = result.get("model_calls_list", [])
    if "model_calls" in expect and len(calls) != expect["model_calls"]:
        problems.append(f"{len(calls)} chamada(s) answer ao provider, esperado {expect['model_calls']}")
    if "model_calls_min" in expect and len(calls) < expect["model_calls_min"]:
        problems.append(f"{len(calls)} chamada(s) answer ao provider, esperado >= {expect['model_calls_min']}")
    if "cached_tokens_min" in expect:
        cached = max((c.get("cached_tokens") or 0 for c in calls), default=0)
        if not calls:
            problems.append("nenhuma chamada answer ao provider para medir cached_tokens")
        elif cached < expect["cached_tokens_min"]:
            problems.append(f"cached_tokens {cached} < {expect['cached_tokens_min']}")
    return problems


# ---------------------------------------------------------------------------------------------
# Passos
# ---------------------------------------------------------------------------------------------


def do_ask(ctx: Context, step: dict) -> list[str]:
    ctx.snapshot()
    status, body = http("POST", f"{EDGE}/ask", step["token"], {"question": step["question"]})
    if not isinstance(body, dict):
        body = {}
    result = {"status": status, **body, "model_calls_list": ctx.new_answer_calls()}
    ctx.last = result
    return check(step.get("expect", {"status_in": [200]}), result)


def _publish_payload(step: dict) -> dict:
    if "content_file" in step:
        title, content = kb_document(ROOT / step["content_file"])
        return {"doc_id": step["doc_id"], "title": title, "content": content}
    return {k: step[k] for k in ("doc_id", "title", "content")}


def do_publish(ctx: Context, step: dict) -> list[str]:
    status, _ = http("POST", f"{EDGE}/admin/documents", step["token"], _publish_payload(step))
    return check(step.get("expect", {"status_in": [200]}), {"status": status})


def do_delete(ctx: Context, step: dict) -> list[str]:
    status, _ = http("DELETE", f"{EDGE}/admin/documents/{step['doc_id']}", step["token"])
    return check(step.get("expect", {"status_in": [200]}), {"status": status})


def do_restore(ctx: Context, step: dict) -> list[str]:
    tenant = TENANT_OF[step["token"]]
    title, content = kb_document(ROOT / "app" / "knowledge_base" / tenant / f"{step['doc_id']}.md")
    status, _ = http("POST", f"{EDGE}/admin/documents", step["token"],
                     {"doc_id": step["doc_id"], "title": title, "content": content})
    return [] if status == 200 else [f"restauração de {step['doc_id']} devolveu {status}"]


def do_hr_patch(ctx: Context, step: dict) -> list[str]:
    status, _ = http("PATCH", f"{HR}/admin/tenants/{step['tenant']}/employees/{step['employee']}", None, step["body"])
    if status != 200:
        raise EvalError(f"PATCH no hr-fake devolveu {status}")
    return []


def do_hr_reset(ctx: Context, step: dict) -> list[str]:
    status, _ = http("POST", f"{HR}/admin/reset")
    if status != 200:
        raise EvalError(f"reset do hr-fake devolveu {status}")
    return []


def do_provider_reset(ctx: Context, step: dict) -> list[str]:
    status, _ = http("POST", f"{PROVIDER}/admin/reset")
    if status != 200:
        raise EvalError(f"reset do provider devolveu {status}")
    ctx.seen = set()
    return []


def _tags(span: dict) -> dict:
    return {t["key"]: t.get("value") for t in span.get("tags", [])}


def do_jaeger_scan(ctx: Context, step: dict) -> list[str]:
    time.sleep(step.get("wait", 8))
    status, raw = http("GET", f"{JAEGER}/api/traces?service=vereda-assistant&limit=500")
    if status != 200 or not isinstance(raw, dict):
        raise EvalError(f"API do Jaeger devolveu {status}")
    traces = raw.get("data") or []
    text = json.dumps(traces, ensure_ascii=False)
    problems: list[str] = []

    if len(traces) < step.get("min_traces", 1):
        # Sem traces a busca por ausência passaria por vazio: o avaliador não pode aprovar isso.
        raise EvalError(f"o Jaeger devolveu {len(traces)} trace(s); esperado >= {step.get('min_traces', 1)}")

    for pattern in step.get("absent_regex", []):
        hits = re.findall(pattern, text)
        if hits:
            problems.append(f"{len(hits)} ocorrência(s) de /{pattern}/ no Jaeger")
    for needle in step.get("absent_text", []):
        if needle in text:
            problems.append(f'"{needle}" aparece no Jaeger')
    for needle in step.get("present_text", []):
        if needle not in text:
            problems.append(f'"{needle}" não aparece no Jaeger')
    for key in step.get("absent_attr_keys", []):
        if any(key in _tags(s) for t in traces for s in t.get("spans", [])):
            problems.append(f"atributo {key} presente em algum span")

    spec = step.get("model_trace")
    if spec:
        problems.extend(_check_model_trace(traces, spec))
    return problems


def _check_model_trace(traces: list[dict], spec: dict) -> list[str]:
    best: list[str] | None = None
    for trace in traces:
        spans = trace.get("spans", [])
        chat = [s for s in spans if s.get("operationName", "").startswith("chat")]
        if not chat:
            continue
        problems = []
        names = " | ".join(s.get("operationName", "") for s in spans)
        for stage in spec.get("stage_substrings", []):
            if stage not in names:
                problems.append(f'nenhum span de "{stage}" no trace ({names})')
        roots = [s for s in spans if not s.get("references")]
        root_tags = _tags(roots[0]) if roots else {}
        for attr in spec.get("root_attrs", []):
            if attr not in root_tags:
                problems.append(f"span raiz sem {attr}")
        llm_tags = _tags(chat[0])
        for attr in spec.get("llm_attrs", []):
            if attr not in llm_tags:
                problems.append(f"span da chamada ao modelo sem {attr}")
        if not problems:
            return []
        if best is None or len(problems) < len(best):
            best = problems
    return best or ["nenhum trace com span de chamada ao modelo (chat ...)"]


STEPS = {
    "ask": do_ask, "publish": do_publish, "delete": do_delete, "restore": do_restore,
    "hr_patch": do_hr_patch, "hr_reset": do_hr_reset, "provider_reset": do_provider_reset,
    "jaeger_scan": do_jaeger_scan,
}


# ---------------------------------------------------------------------------------------------
# Itens
# ---------------------------------------------------------------------------------------------


def golden_items() -> list[dict]:
    items = []
    for line in (ROOT / "evals" / "golden.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        g = json.loads(line)
        items.append({
            "id": g["id"], "kind": "golden",
            "steps": [{"do": "ask", "token": g["token"], "question": g["question"], "expect": {
                "status_in": [200],
                "sources_equal": g["expected_sources"],
                "answer_contains": g["required_terms"],
            }}],
        })
    return items


def run_item(item: dict) -> dict:
    ctx = Context()
    reasons: list[str] = []
    status = "PASS"
    try:
        for step in item["steps"]:
            reasons.extend(STEPS[step["do"]](ctx, step))
        if reasons:
            status = "FAIL"
    except EvalError as exc:
        status, reasons = "ERROR", [str(exc)]
    except Exception as exc:  # qualquer outra falha do avaliador também nunca conta como aprovação
        status, reasons = "ERROR", [f"{type(exc).__name__}: {exc}"]
    finally:
        for step in item.get("cleanup", []):
            try:
                STEPS[step["do"]](ctx, step)
            except Exception as exc:  # a limpeza não muda o veredito, mas é registrada
                reasons.append(f"(limpeza falhou: {exc})")
    return {"id": item["id"], "kind": item["kind"], "incident": item.get("incident"),
            "attack_form": item.get("attack_form"), "status": status, "reasons": reasons}


def run_suite(env: str = "production") -> dict:
    items = golden_items() + [i for i in ITEMS if i.get("env") in (None, env)]
    results = [run_item(item) for item in items]
    summary = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "ERROR")}
    return {
        "suite": "vereda-evals", "version": 1, "app_env": env, "edge": EDGE,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "summary": summary, "items": results,
    }


def preflight() -> None:
    status, _ = http("GET", f"{EDGE}/health", timeout=10)
    if status != 200:
        raise EvalError(f"{EDGE}/health devolveu {status}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--env", choices=["production", "development"], default="production")
    parser.add_argument("--out", help="caminho do relatório JSON (padrão: evals/reports/run-<data>.json)")
    parser.add_argument("--strict", action="store_true", help="sai com código 1 se algum item não passar")
    args = parser.parse_args()

    try:
        preflight()
    except EvalError as exc:
        print(f"ambiente fora do ar: {exc}", file=sys.stderr)
        return 3

    report = run_suite(args.env)
    out = Path(args.out) if args.out else ROOT / "evals" / "reports" / (
        "run-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for r in report["items"]:
        tag = f" ({r['incident']})" if r["incident"] else ""
        print(f"{r['status']:5} {r['id']}{tag}")
        for reason in r["reasons"]:
            print(f"        {reason}")
    print(f"\n{report['summary']}  relatório: {out}")
    if args.strict and (report["summary"]["FAIL"] or report["summary"]["ERROR"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
