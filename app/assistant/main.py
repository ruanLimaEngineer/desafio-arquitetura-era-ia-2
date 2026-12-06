import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException

from . import cache, config, db, guard, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("assistant.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question

    # Pergunta sobre a situação do próprio colaborador: a resposta depende de quem pergunta e de um sistema
    # que muda (hr-fake). Não é reaproveitável: não lê nem grava nenhum cache (INC-02).
    personal = bool(x_employee_id and hr.is_personal(question))

    with telemetry.tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        span.set_attribute("app.personal_question", personal)
        telemetry.capture(span, "app.question", question)

        with telemetry.tracer.start_as_current_span("cache.exact_lookup") as lookup:
            lookup.set_attribute("app.cache.skipped", personal)
            cached = None if personal else cache.get_exact(tenant_id, question)
            lookup.set_attribute("app.cache.hit", cached is not None)
        if cached is not None:
            span.set_attribute("app.origin", "exact_cache")
            return {**cached, "origin": "exact_cache"}

        embedding = llm.embed([question])[0]

        with telemetry.tracer.start_as_current_span("cache.semantic_lookup") as lookup:
            lookup.set_attribute("app.cache.skipped", personal)
            semantic = None if personal else cache.get_semantic(tenant_id, embedding)
            lookup.set_attribute("app.cache.hit", semantic is not None)
            if semantic is not None:
                lookup.set_attribute("app.semantic_similarity", semantic[1])
        if semantic is not None:
            response, similarity = semantic
            span.set_attribute("app.origin", "semantic_cache")
            span.set_attribute("app.semantic_similarity", similarity)
            return {**response, "origin": "semantic_cache"}

        employee = hr.get_employee(tenant_id, x_employee_id) if personal else None

        with telemetry.tracer.start_as_current_span("retrieval.search") as search:
            chunks = retrieval.search(tenant_id, embedding)
            search.set_attribute("app.retrieval.k", config.RETRIEVAL_TOP_K)
            search.set_attribute("app.retrieval.hits", len(chunks))
            search.set_attribute("app.retrieval.doc_ids", [c["doc_id"] for c in chunks])

        messages = build_messages(tenant_id, question, chunks, employee)
        text, usage = llm.chat(messages)
        answer, cited = parse_model_output(text)

        # Última barreira (INC-05): se a resposta pede credencial/dado sensível ou repete instrução embutida,
        # ela não chega ao colaborador nem ao cache.
        blocked = guard.unsafe_answer(answer)
        if blocked:
            log.warning("resposta bloqueada pela guarda de saída tenant=%s", tenant_id)
            answer, cited = config.NOT_FOUND_ANSWER, []
            span.set_attribute("app.guard.output_blocked", True)

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response = {"answer": answer, "sources": sources}

        if not personal and not blocked:
            cache.put_exact(tenant_id, question, response)
            cache.put_semantic(tenant_id, question, embedding, response)

        span.set_attribute("app.origin", "model")
        telemetry.capture(span, "app.answer", answer)
        span.set_attribute("app.total_tokens", usage.get("total_tokens", 0))
        return {**response, "origin": "model"}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    # Defesa na publicação (INC-05): conteúdo hostil é recusado com o motivo e nada é gravado.
    reasons = guard.scan(f"{body.title}\n{body.content}")
    if reasons:
        raise HTTPException(status_code=422, detail={"error": "documento_recusado", "motivos": reasons})
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    return {"doc_id": body.doc_id, "reindex": knowledge.reindex(tenant_id)}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    return {"doc_id": doc_id, "reindex": knowledge.reindex(tenant_id)}
