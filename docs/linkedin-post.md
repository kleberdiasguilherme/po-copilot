# LinkedIn post — draft (EN + PT)

> **Draft for the author to edit before posting.** Every number has its source next to it, and the
> same rule as the case study applies: no number without a source (checked in CI by
> `case/tests/test_portfolio.py`). The pilot result is **pending**: this draft makes no claim
> about time saved. When the pilot has data (F9-S4), replace the "What I don't know yet" paragraph
> with its numbers and their source.

---

## English

**I built an AI assistant for Product Owners — and the most useful thing it learned to say is "not enough evidence".**

The problem: a generic AI chat writes fluent user stories that turn guesses into requirements ("the user is logged in") and hide where each claim came from. A story that reads well but carries an invented requirement costs more in refinement than one written by hand.

So PO Copilot follows three rules: every claim cites a source or is marked `[confirm]`; code does the arithmetic (rankings, clusters, quote checks) and the model only drafts and explains; nothing leaves the tool without a person approving it.

**Cost decisions.** One person, free hosting, a small prepaid credit. I committed the decision rule before every paid eval. With thinking disabled, the cheaper model scored 4.68 against 4.82 on a 1–5 rubric, at US$0.0009 against US$0.0214 per story _(source: docs/evals/2026-12-thinking-disabled.md)_ — so the free demo runs on it, capped at about US$0.07 per day in the worst case _(source: ADR-016)_.

**Evals.** A prompt or model change cannot merge without an eval report; a regression on a main criterion blocks it in CI _(source: ADR-013)_. The first judged story run, 22 synthetic cases, scored 4.76 on "assumptions marked" _(source: docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md)_. Some features stayed off the screen because they failed their own rule — a better-looking prompt reached 7 of 8 planted themes against a rule of 8 of 8, and stayed out _(source: docs/evals/2026-12-feedback-themes-v2.md)_.

**What I don't know yet.** Whether it saves a PO time. The pilot (invite codes, entry and exit forms, a cost cap in code) is built and has not run — and its only user is me, the author, so it will show usability and time, not demand. The case study says so: https://po-copilot-kleberdias.vercel.app/case

Live demo, evals and the cost panel: https://po-copilot-kleberdias.vercel.app · Code and every decision record: https://github.com/kleberdiasguilherme/po-copilot

#ProductManagement #AI #LLMOps #RAG

---

## Português

**Construí um assistente de IA para Product Owners — e a coisa mais útil que ele aprendeu a dizer é "não há evidência suficiente".**

O problema: um chat de IA genérico escreve user stories fluentes que transformam palpite em requisito ("o usuário está logado") e escondem de onde veio cada afirmação. Uma story bem escrita com um requisito inventado custa mais no refinamento do que uma escrita à mão.

Por isso o PO Copilot segue três regras: toda afirmação cita uma fonte ou vem marcada `[confirm]`; o código faz a conta (ranking, agrupamento, conferência de citações) e o modelo só redige e explica; nada sai da ferramenta sem uma pessoa aprovar.

**Decisões de custo.** Uma pessoa, hospedagem gratuita, um crédito pré-pago pequeno. Antes de cada eval paga, a regra de decisão foi commitada. Com o raciocínio desligado, o modelo mais barato tirou 4.68 contra 4.82 numa rubrica de 1 a 5, a US$0.0009 contra US$0.0214 por story _(source: docs/evals/2026-12-thinking-disabled.md)_ — então o demo gratuito roda nele, com teto de cerca de US$0.07 por dia no pior caso _(source: ADR-016)_.

**Evals.** Uma mudança de prompt ou de modelo não entra sem relatório de eval; uma piora num critério principal é barrada na CI _(source: ADR-013)_. A primeira rodada julgada das stories, com 22 casos sintéticos, tirou 4.76 em "premissas marcadas" _(source: docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md)_. Algumas funções ficaram fora da tela porque reprovaram na própria regra — um prompt melhor na aparência chegou a 7 of 8 temas plantados contra uma regra de 8 of 8, e ficou de fora _(source: docs/evals/2026-12-feedback-themes-v2.md)_.

**O que ainda não sei.** Se ele economiza tempo de um PO. O piloto (códigos de convite, formulários de entrada e saída, teto de custo no código) está pronto e ainda não rodou — e o único usuário sou eu, o autor, então ele vai mostrar usabilidade e tempo, não demanda. O case diz isso: https://po-copilot-kleberdias.vercel.app/case

Demo, evals e o painel de custo: https://po-copilot-kleberdias.vercel.app · Código e todas as decisões registradas: https://github.com/kleberdiasguilherme/po-copilot

#ProductManagement #IA #LLMOps #RAG
