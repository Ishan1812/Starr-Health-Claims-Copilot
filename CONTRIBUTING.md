# Contributing

## Set up

Follow the [quick start](README.md#quick-start). Python 3.12+ and Node 22 are used in CI.

## Before you push

```bash
npm run lint && npm run check && npm run build
pytest -q
npm run eval
```

CI runs the same checks. `npm run eval` rewrites `evals/latest-results.json` and `public/eval-report.json`. Commit them when results change on purpose.

## Rules of the codebase

- **Amounts and decisions belong in `adjudicator.py` or a rules file.** Never take them from the language model.
- **Never edit a released rules file.** Add a new version, as described in [change requests](docs/CHANGE_REQUESTS.md).
- **Keep the source.** A new extracted value needs its file, page and position.
- **Prefer a query to a guess** when evidence is missing.
- **A bug fix comes with a test** that fails without it. If it affects extraction or fraud, add a case to `scripts/eval_cases.py`.
- **The gold claims must stay correct** unless a change request says otherwise.
- **Do not commit secrets or real claimant data.** `.env` is ignored. Sample claims must be fictitious.

Record user-visible changes in the [changelog](CHANGELOG.md), with the evaluation result before and after for a rules change.
