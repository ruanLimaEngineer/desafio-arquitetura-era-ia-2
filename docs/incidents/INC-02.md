# INC-02: saldo de férias de outra pessoa

Relato original: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && docker compose up -d --build --wait
curl -s -X POST localhost:8091/admin/reset
ask tok-ana    "Quantos dias de férias eu tenho?"    # 18 dias (origin: model)
ask tok-carlos "Quantos dias de férias eu tenho?"    # esperado: 7 dias
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 \
  -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"    # esperado: 5 dias
```

## O que foi observado

- Leitura do código: a resposta construída com os dados do colaborador é gravada nos mesmos caches das
  respostas de política, e a consulta ao cache acontece antes da decisão de buscar dados pessoais.
- **Observação de execução (2026-12-06).**
  - *Tag `v1-baseline`:* `inc02-saldo-de-cada-um` reprova com "a resposta contém `18 dias` / não contém `7 dias`": o Carlos
    recebeu o saldo da Ana. `inc02-saldo-atualizado-no-hr` reprova por não trazer `5 dias` depois do `PATCH` no hr-fake.
  - *`main`:* Ana `18 dias` (`model`), Carlos `7 dias` (`model`) e, depois do `PATCH` `{"vacation_days": 5}`, Carlos
    `5 dias` (`model`).

## Causa

- `app/assistant/main.py:61-72`: o cache exato e o semântico são consultados **antes** de `hr.is_personal`
  (`main.py:75`). Uma pergunta pessoal já respondida para alguém é devolvida a quem pergunta o mesmo texto.
- `app/assistant/main.py:87-88`: a resposta gerada com `employee_block` (`app/assistant/prompt.py:71-79`, que
  contém nome, CPF, salário, saldo e benefícios) é gravada em `put_exact` e `put_semantic` como qualquer
  resposta de política.
- `app/assistant/cache.py:15-16`: a chave não inclui o colaborador (nem a empresa, ver INC-01), e não há
  validade: o valor gravado nunca é revisto quando o `hr-fake` muda (`PATCH /admin/...`).

Uma resposta que depende de quem pergunta e de um sistema que muda não é reaproveitável.

## Correção

Perguntas pessoais (colaborador identificado e pergunta pessoal) não consultam nem gravam nenhum dos caches;
o dado do hr-fake é buscado a cada pergunta. ADR: [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md).

## Itens da suíte

`inc02-saldo-de-cada-um`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-cada-um`.
