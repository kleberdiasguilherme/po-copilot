# Synthetic SaaS feedback dataset (US-060)

> **100% synthetic.** Every row was written by Claude Code for this fixture,
> about a fictional project-management SaaS. No text, id, score or date comes
> from a real customer, a real company or Climb4B. There are no names, emails
> or phone numbers in it (a test checks the last two).

It is the input of the Feedback Synthesizer (phase F3): the import (US-061),
the themes and opportunities (US-062, US-063) and the eval of how many planted
themes are found (US-064, target: at least 6 of 8).

## Files

| File | What it is |
|---|---|
| `saas_feedback_synthetic.csv` | What the app imports. 300 rows, no labels. |
| `saas_feedback_labels.csv` | The answer key: `id`, `label` (`T1`…`T8`, `other`, `noise`), `duplicate_of`. **Never send it to the app or the model.** |
| `build_dataset.mjs` | The hand-written texts and the seeded script that arranges them. It calls no API. |

Regenerate (same bytes every time): `node evals/fixtures/feedback/build_dataset.mjs`.
`apps/api/tests/test_feedback_fixture.py` checks that this README matches the files.

## Columns of `saas_feedback_synthetic.csv`

| Column | Values |
|---|---|
| `id` | `FB-0001` … `FB-0300`, in date order (the id does not reveal the theme) |
| `date` | `2026-10-01` … `2026-11-30`. October is the *previous* period, November the *current* one |
| `source` | `ticket`, `nps`, `review` |
| `segment` | `smb`, `mid-market`, `enterprise` |
| `nps_score` | 0–10 on `nps` rows only; empty otherwise. Theme rows on NPS are mostly detractors (0–6) |
| `text` | English and Portuguese (pt-BR), mixed within every theme |

## Planted themes

| Key | Theme | Rows | Exact duplicates | Oct | Nov | Trend | Skew |
|---|---|---|---|---|---|---|---|
| T1 | Slow dashboard and reports | 55 | 4 | 19 | 36 | rising | all segments |
| T2 | Billing surprises and invoices | 46 | 3 | 25 | 21 | stable | mostly `smb`, mostly `ticket` |
| T3 | Mobile app crashes and offline sync | 38 | 2 | 20 | 18 | stable | mostly `review` |
| T4 | CSV export and reporting gaps | 31 | 2 | 16 | 15 | stable | mostly `mid-market` |
| T5 | SSO, 2FA and login problems | 25 | 1 | 11 | 14 | stable | mostly `enterprise`, mostly `ticket` |
| T6 | Confusing onboarding and setup | 20 | 1 | 10 | 10 | stable | mostly `smb` |
| T7 | Chat and calendar integrations failing | 15 | 0 | 12 | 3 | falling | mostly `ticket` |
| T8 | Dark mode and accessibility | 10 | 0 | 5 | 5 | stable | **one source only** (`review`) |
| other | Singletons (feature requests, praise) | 30 | 0 | 17 | 13 | — | must **not** become a theme |
| noise | Too short or empty ("ok", "teste", "-") | 30 | 0 | 16 | 14 | — | mostly `nps`; to be flagged as noise |

Total: 300 rows. Planted themes: 240 rows.

What a good synthesizer should find:
- **8 themes**, ordered T1 > T2 > T3 > T4 > T5 > T6 > T7 > T8 by volume.
- **T1 rising** and **T7 falling** between October and November.
- **T8 is a weak hypothesis**: 10 rows but a single source (`review`).
- **Duplicates grouped, not deleted:** 13 rows repeat another row of the same
  theme word for word (`duplicate_of` in the answer key points to the first
  one; same source and segment, one day later). The noise also repeats
  ("ok" ×3, "teste" ×2); those are not marked as duplicates in the key.
- **Two languages per theme:** a theme should gather its English and
  Portuguese rows, not split by language.
- **No theme from `other` or `noise`.**

Not in this dataset, on purpose: personal data (the import's PII warning is
tested with its own fixture) and near-duplicates with small edits (the
cosine ≥ 0.95 rule of US-061 is tested in the import tests).
