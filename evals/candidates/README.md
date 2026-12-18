# Candidate cases (not in the dataset)

Written by `apps/api/scripts/collect_eval_candidates.py --write` from "not useful" votes
whose users ticked "allow this example to be used to improve quality". Each line is a case
in the dataset format, anonymized by the personal data detector (e-mail, CPF, phone).

Nothing here is loaded by `evals.check`, `evals.generate` or the gate. To accept one:

1. Read the text: remove anything personal the detector does not know (names,
   addresses, company names).
2. Set `expected` for what the right output is (see `evals/README.md`, "A case").
3. Move the line into `evals/cases/<module>.jsonl` and run
   `python -m evals.check --validate-cases`, in a pull request.

Delete a candidate you do not accept. Do not commit a candidate file without that review.
