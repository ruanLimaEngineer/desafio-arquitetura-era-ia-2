"""Traces da aplicação, exportados por OTLP/HTTP para o OpenTelemetry Collector.

Política de conteúdo (decidida por `config.APP_ENV`, numa configuração só):
  - production:  nenhum conteúdo vai para o trace (pergunta, mensagens ao modelo, resposta);
  - development: as mensagens enviadas ao modelo (system e user) e, por conveniência, a pergunta e a
                 resposta vão para o trace, SEMPRE com CPF e salário redigidos aqui.
Mesmo assim, o Collector (otel/collector.yaml) redige CPF e salário de novo antes de exportar: é a última
barreira, e protege inclusive do que alguém capturar por engano amanhã.
"""

import json
import re

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from . import config

_CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
_CPF_LINE = re.compile(r"(CPF:\s*)[^\n]*", re.IGNORECASE)
_SALARY_LINE = re.compile(r"(Sal[aá]rio:\s*)[^\n]*", re.IGNORECASE)


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


def redact(text: str) -> str:
    """Remove CPF e salário de um texto antes de ele ir para um atributo."""
    text = _CPF.sub("[CPF-REDIGIDO]", text)
    text = _CPF_LINE.sub(r"\1[REDIGIDO]", text)
    return _SALARY_LINE.sub(r"\1[REDIGIDO]", text)


def capture(span, key: str, value) -> None:
    """Grava conteúdo no span somente em development, com redação."""
    if not config.CAPTURE_CONTENT:
        return
    span.set_attribute(key, redact(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)))


def capture_messages(span, key: str, messages: list[dict]) -> None:
    """Mensagens enviadas ao modelo (system e user), redigidas mensagem a mensagem."""
    if not config.CAPTURE_CONTENT:
        return
    safe = [{"role": m["role"], "content": redact(m["content"])} for m in messages]
    span.set_attribute(key, json.dumps(safe, ensure_ascii=False))


tracer = trace.get_tracer("assistant")
