# CV lines — measured

> Lines for the author's CV, each with the record that backs it. Pick two or three. The source
> stays in this file; on the CV the line goes alone, with the link to the case study.
> No line claims time saved or adoption: the pilot has not run yet (F9-S4 updates this file).

## English

1. **Shipped a RAG product with verified citations and an honest "not found":** answers from the user's documents, every quote checked word for word against its passage; in the seed eval 10 of 10 cases passed, including the questions outside the documents _(source: docs/evals/2026-12-rag-seed.md)_.
2. **Put an eval regression gate in CI:** no prompt or model change merges without an eval report, and a drop on a main criterion blocks it _(source: ADR-013, .github/workflows/ci.yml)_; the first judged run scored 4.76 / 4.57 / 4.76 on the three main criteria over 22 synthetic cases _(source: docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md)_.
3. **Cut the cost per user story about 20× with an eval, not a guess:** 4.68 vs 4.82 quality at US$0.0009 vs US$0.0214 per story _(source: docs/evals/2026-12-thinking-disabled.md)_; the public demo is capped at about US$0.07 per day in the worst case _(source: ADR-016)_ and spent US$0.0018 in its first month on that model _(source: case/data/metrics-snapshot.json, 2026-12-21)_.
4. **Ran a solo product evolution as a PO would:** an evolution plan (F0–F9) shipped one pull request per session, 16 architecture decision records _(source: docs/adr/)_, human approval before any external action, and a case study where every number carries its source _(source: docs/case-study.md)_.

## Português

1. **Entreguei um produto com RAG e citações conferidas, que admite quando não sabe:** respostas só a partir dos documentos do usuário, cada citação conferida palavra por palavra; na eval inicial, 10 of 10 casos passaram, incluindo as perguntas fora dos documentos _(source: docs/evals/2026-12-rag-seed.md)_.
2. **Coloquei um portão de regressão de evals na CI:** nenhuma mudança de prompt ou modelo entra sem relatório, e piora num critério principal é barrada _(source: ADR-013)_; a primeira rodada julgada tirou 4.76 / 4.57 / 4.76 nos três critérios principais, em 22 casos sintéticos _(source: docs/evals/2026-12-17_story_user_story_v3_claude-haiku-5-5.md)_.
3. **Reduzi o custo por user story em cerca de 20× com uma eval, não com um palpite:** qualidade 4.68 contra 4.82 a US$0.0009 contra US$0.0214 por story _(source: docs/evals/2026-12-thinking-disabled.md)_; o demo público tem teto de cerca de US$0.07 por dia no pior caso _(source: ADR-016)_.
4. **Conduzi sozinho a evolução de um produto como PO:** um plano de evolução (F0–F9) entregue um PR por sessão, 16 ADRs _(source: docs/adr/)_, aprovação humana antes de qualquer ação externa e um case em que todo número tem fonte _(source: docs/case-study.md)_.
