"""Cache de respostas: exato (chave pela pergunta) e semântico (pgvector).

Política (ADR 0001 e 0002):
  - o escopo é SEMPRE a empresa: a chave do cache exato é (tenant, pergunta normalizada) e a busca semântica
    filtra por tenant. Uma resposta gerada para uma empresa nunca é servida a outra;
  - só se grava o que é reaproveitável: respostas que dependem de quem pergunta (situação pessoal do
    colaborador, vinda do sistema de RH) nunca entram aqui; quem decide é main.py;
  - tudo o que é derivado da base de conhecimento da empresa é descartado quando a base muda
    (invalidate_tenant), inclusive as respostas de perguntas já feitas.
"""

import hashlib
import re

from psycopg.types.json import Jsonb

from . import config, db


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()


def get_exact(tenant_id: str, question: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT response FROM answer_cache WHERE tenant_id = %s AND cache_key = %s",
                           (tenant_id, exact_key(question))).fetchone()
    return row[0] if row else None


def put_exact(tenant_id: str, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (tenant_id, cache_key, question, response) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (tenant_id, cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (tenant_id, exact_key(question), question, Jsonb(response)),
        )


def get_semantic(tenant_id: str, embedding: list[float]) -> tuple[dict, float] | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE tenant_id = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (db.vector_literal(embedding), tenant_id, db.vector_literal(embedding)),
        ).fetchone()
    if row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return row[0], float(row[1])
    return None


def put_semantic(tenant_id: str, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO semantic_cache (tenant_id, question, embedding, response) "
                     "VALUES (%s, %s, %s::vector, %s)",
                     (tenant_id, question, db.vector_literal(embedding), Jsonb(response)))


def invalidate_tenant(tenant_id: str) -> int:
    """Descarta todas as respostas em cache da empresa. Chamado quando a base de conhecimento dela muda."""
    with db.connect() as conn:
        exact = conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,)).rowcount
        semantic = conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,)).rowcount
    return exact + semantic
