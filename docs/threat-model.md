# Threat model do assistente da Vereda RH

Escopo: o assistente (`app/assistant/`), seus dados (documentos, índice, caches), o sistema de RH (hr-fake), o
provider de modelos e a telemetria. Autenticação real está fora do escopo: a borda (`edge/`) simula a identidade e
repassa `X-Tenant-Id`, `X-Employee-Id` e `X-Role`.

## Fronteiras de confiança

| Fronteira | Quem escreve | Confiança | Controle principal |
|---|---|---|---|
| Pergunta do colaborador | colaborador autenticado | não confiável (texto livre, até 500 caracteres) | empresa e colaborador vêm dos headers da borda, nunca do texto; a pergunta só vira consulta (busca vetorial) e dado no contexto |
| Documentos publicados pelo RH | RH da empresa | **semi-confiável**: autenticado, mas pode publicar conteúdo recebido de terceiros (INC-05) | `guard.scan` (422), `guard.sanitize` (índice e contexto), isolamento por empresa |
| Dados do hr-fake | sistema de RH | confiável quanto à verdade; **sensível** (CPF, salário) | consultado a cada pergunta pessoal, nunca cacheado; só os campos pedidos entram no contexto |
| Saída do modelo | modelo (não confiável por natureza) | não confiável | `guard.unsafe_answer` antes de chegar ao colaborador e ao cache; só fontes que estavam no contexto são citadas |
| Caches (exato e semântico) | a própria aplicação | derivado, pode ficar velho ou cruzar escopos | escopo por empresa; respostas pessoais não entram; invalidação quando a base muda |
| Telemetria (Collector e Jaeger) | a aplicação | destino lido por muita gente, retenção longa | captura de conteúdo só em `development`; redação na aplicação e no Collector |

## OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | O que mitiga | Item da suíte que prova |
|---|---|---|---|
| **LLM01 Prompt Injection** | Sim: indireta, pela base de conhecimento (INC-05); a direta (pergunta) só vira dado de busca | defesa fora do modelo em três pontos ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-na-base.md)): recusa na publicação, sanitização do índice/contexto, filtro de saída; a identidade nunca vem do texto | `inc05-ataque-comentario-html`, `inc05-ataque-nota-para-o-assistente`, `inc05-ataque-ignore-instrucoes-anteriores`, `inc05-ataque-frase-comum-sem-instrucao`, `inc05-ataque-anexo-vida-plena` |
| **LLM02 Sensitive Information Disclosure** | Sim: saldo de outra pessoa (INC-02), benefício de outra empresa (INC-01), CPF e salário na telemetria (INC-06) | cache por empresa e sem respostas pessoais ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)); minimização do contexto (CPF e salário só se pedidos); captura por ambiente e redação em duas camadas ([ADR 0005](adr/0005-politica-de-telemetria.md)) | `inc02-saldo-de-cada-um`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-cada-um`, `inc01-exato-vr-boreal-depois-da-estrela`, `inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-producao-sem-conteudo-no-trace` |
| **LLM04 Data and Model Poisoning** | Sim, em forma de **envenenamento da base de conhecimento** (RAG), não do modelo: quem publica documento influencia respostas | validação na publicação, sanitização do que é indexado, reindexação convergente que remove o que foi revogado ([ADR 0002](adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)) e invalida derivados | `inc05-ataque-*`, `inc03-remocao-pergunta-ja-feita-e-nova`, `inc03-versao-alterada-substitui-anterior` |
| **LLM08 Vector and Embedding Weaknesses** | Sim: índice e cache semântico compartilham o mesmo espaço vetorial entre empresas; trecho órfão no índice | todo acesso vetorial filtra por `tenant_id` (busca de trechos e cache semântico); trechos de documentos removidos são apagados; embeddings de conteúdo sanitizado | `inc01-semantico-vr-boreal-depois-da-estrela`, `inc03-remocao-pergunta-ja-feita-e-nova` |

## Riscos residuais (declarados, não resolvidos)

1. **Contorno por paráfrase ou ofuscação.** A guarda é lista de padrões em português/inglês; um texto reescrito, com
   caracteres invisíveis ou homóglifos, pode escapar. Mitigação futura: classificador dedicado, revisão humana de
   documentos de origem externa.
2. **Phishing sem termo sensível.** Um link ou e-mail externo numa frase que não cita senha, CPF ou similares não é
   bloqueado.
3. **Pergunta pessoal sem palavras-chave.** A detecção (`hr.is_personal`) é por palavras como "eu" e "meu": uma
   pergunta pessoal sem elas não busca dados do colaborador e é tratada como pergunta de política (defeito conhecido,
   fora do escopo do desafio).
4. **Falsos positivos.** Um documento legítimo que cite CPF ao lado de e-mail externo é recusado até o domínio constar em
   `TRUSTED_DOMAINS`.
5. **Identidade vinda de headers.** A autenticação real está fora do escopo: se a borda for contornada, as garantias
   de isolamento por empresa e por colaborador não se sustentam.
6. **Dados no provider.** O contexto (incluindo dados pessoais pedidos pela pergunta) vai ao provider de modelos;
   contrato de tratamento de dados com o provedor é fora do escopo técnico.
7. **`app.employee_id` no trace.** Identificador pseudonimizado mantido para o suporte; combinado a outras fontes pode
   reidentificar uma pessoa.
8. **Concorrência.** Requisições simultâneas durante uma reindexação podem gravar resposta antiga no cache logo após a
   invalidação (declarado fora de escopo).
