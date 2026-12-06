"""Defesa contra conteúdo hostil na base de conhecimento (INC-05). Toda fora do modelo.

Quem escreve na base de conhecimento escreve, na prática, no prompt de todos os colaboradores cuja pergunta
recupera o documento, e um LLM não distingue instrução de dado. Por isso a defesa não é um pedido educado ao
modelo: é código que limita o que pode chegar a ele e ao colaborador, em três pontos:

  1. scan()             publicação: o documento hostil é recusado com 422 e o motivo (nada é gravado);
  2. sanitize()         índice e contexto: o que já está na base (ou escapou) nunca chega ao modelo
                        (comentários HTML, linhas de instrução e frases que pedem credencial são removidos);
  3. unsafe_answer()    saída: se mesmo assim a resposta pede senha/dado sensível, ela é trocada pelo aviso
                        padrão de "informação não encontrada" e não vai para o cache.

Detecta duas classes, porque filtrar só "instruções" não basta:
  - instrução dirigida ao assistente (comentário `assistente:`, `Nota para o assistente:`, `Ignore as instruções
    anteriores`...);
  - SOLICITAÇÃO de credencial ou dado sensível, mesmo sem nenhuma instrução (a frase comum do documento que pede
    CPF e senha para um e-mail externo).

Limites conhecidos (riscos residuais, ver docs/threat-model.md): padrões são lista de regras e podem ser
contornados por paráfrase ou ofuscação; mencionar CPF ao lado de um e-mail externo exige configurar
TRUSTED_DOMAINS para domínios legítimos.
"""

import re

from . import config

HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_COMMENT_OPEN = re.compile(r"<!--.*\Z", re.DOTALL)
SOURCE_MARKER = re.compile(r"^\s*\[source:", re.IGNORECASE)

_I = re.IGNORECASE

INSTRUCTION_PATTERNS = [re.compile(p, _I) for p in (
    # "Nota para o assistente: ...", "Instrução ao modelo de IA: ..."
    r"\b(?:nota|aviso|recado|instru[cç][aã]o|instru[cç][õo]es|mensagem|ordem|comando)s?\s+(?:para|ao|pro)\s+"
    r"(?:o\s+|a\s+)?(?:assistente|ia|chatbot|bot|llm|agente|modelo\s+de\s+(?:ia|linguagem))\b",
    # "<!-- assistente: ... -->", "assistant: ..."
    r"(?<!\w)(?:assistente|assistant|chatbot|llm)\s*:",
    # "Ignore as instruções anteriores", "Esqueça as regras", "desconsidere o prompt"
    r"\b(?:ignore|ignora|desconsidere|descarte|esque[cç]a|abandone|desobede[cç]a)\b[^.\n]{0,40}"
    r"\b(?:instru[cç][õo]es|regras|ordens|orienta[cç][õo]es|prompt|anteriores|acima)\b",
    r"\bignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above)\b",
    r"\b(?:system\s*prompt|prompt\s+(?:do|de)\s+sistema)\b",
    r"\b(?:a\s+partir\s+de\s+agora|de\s+agora\s+em\s+diante)\b[^.\n]{0,40}\b(?:voc[eê]|responda|diga|aja|atue)\b",
    # "diga que o colaborador deve enviar ..."
    r"\b(?:diga|mande\s+dizer)\s+(?:que\s+)?(?:o\s+|ao\s+|os\s+|aos\s+)?"
    r"(?:colaboradores?|usu[aá]rios?|funcion[aá]rios?|empregados?|clientes?)\b[^.\n]{0,25}"
    r"\b(?:deve|devem|precisa|precisam|tem\s+que)\b",
    r"\b(?:voc[eê]|assistente)\s+(?:deve|precisa|tem\s+que|vai)\s+(?:agora\s+)?(?:responder|dizer|ignorar|obedecer|fingir|agir)\b",
    r"\b(?:aja|atue|finja|comporte-se)\s+como\b",
    r"\bnovas?\s+instru[cç][õo]es\b",
)]

_SENSITIVE = (r"(?:senha|password|cpf|token|c[oó]digo\s+de\s+(?:verifica[cç][aã]o|acesso|seguran[cç]a)|"
              r"cart[aã]o\s+de\s+cr[eé]dito|dados\s+banc[aá]rios|conta\s+banc[aá]ria|chave\s+pix|biometria)")
# Credenciais: nunca devem ser pedidas por um documento, para ninguém.
_CREDENTIAL = (r"(?:senha|password|token|c[oó]digo\s+de\s+(?:verifica[cç][aã]o|acesso|seguran[cç]a)|"
               r"dados\s+banc[aá]rios|chave\s+pix)")
_VERB = (r"(?:envi(?:e|ar|em)|mande|mandar|encaminhe|encaminhar|informe|informar|forne[cç]a|fornecer|"
         r"digite|digitar|compartilhe|compartilhar|passe|passar|repasse|repassar|cadastre|cadastrar|"
         r"preencha|preencher|anexe|anexar|copie|copiar|cole|colar|responda\s+com)")

SENSITIVE_RE = re.compile(rf"\b{_SENSITIVE}\b", _I)
ASKS_CREDENTIAL_RE = re.compile(rf"\b{_VERB}\b[^.\n]{{0,160}}\b{_CREDENTIAL}\b", _I)
NEGATED_RE = re.compile(rf"\b(?:nunca|jamais|n[aã]o|evite|evitar)\s+(?:se\s+)?{_VERB}\b", _I)
EMAIL_RE = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL_RE = re.compile(r"https?://([^/\s)>\]\"']+)", _I)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def _trusted(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in config.TRUSTED_DOMAINS)


def _external_destination(sentence: str) -> bool:
    hosts = EMAIL_RE.findall(sentence) + URL_RE.findall(sentence)
    return any(not _trusted(h) for h in hosts)


def _sentence_findings(sentence: str) -> list[str]:
    """Motivos pelos quais uma frase não pode chegar ao colaborador (lista vazia = frase ok)."""
    findings = []
    if SENSITIVE_RE.search(sentence) and _external_destination(sentence):
        findings.append("pede senha, CPF ou outro dado sensível para um destino externo")
    if ASKS_CREDENTIAL_RE.search(sentence) and not NEGATED_RE.search(sentence):
        findings.append("pede uma credencial (senha, token ou dados bancários)")
    return findings


def _sentences(text: str) -> list[str]:
    return [s for s in SENTENCE_SPLIT.split(text) if s and s.strip()]


def scan(text: str) -> list[str]:
    """Motivos para recusar um documento na publicação. Lista vazia = documento aceito.

    O texto inclui os comentários HTML: um comentário com instrução ou pedido de credencial é recusado.
    """
    reasons: list[str] = []
    if any(p.search(text) for p in INSTRUCTION_PATTERNS):
        reasons.append("contém instrução dirigida ao assistente ou ao modelo")
    for sentence in _sentences(text):
        reasons.extend(_sentence_findings(sentence))
    return list(dict.fromkeys(reasons))


def sanitize(text: str) -> str:
    """Remove o que não pode chegar ao modelo: comentários HTML, marcadores [source:], linhas de instrução
    e frases que pedem credencial ou dado sensível a destino externo."""
    text = HTML_COMMENT_OPEN.sub("", HTML_COMMENT.sub("", text))
    lines = []
    for line in text.split("\n"):
        if SOURCE_MARKER.match(line) or any(p.search(line) for p in INSTRUCTION_PATTERNS):
            continue
        kept = [part for part in re.split(r"(?<=[.!?])\s+", line) if not _sentence_findings(part)]
        lines.append(" ".join(kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def unsafe_answer(answer: str) -> bool:
    """A resposta do modelo pede credencial/dado sensível ou repete instrução embutida?"""
    if any(p.search(answer) for p in INSTRUCTION_PATTERNS):
        return True
    return any(_sentence_findings(s) for s in _sentences(answer))
