# Handling a change request

Rules live in `backend/rules/`, one complete file per version. A claim uses the version in force on its admission date, so a change never alters an older claim.

1. Copy the latest file to a new name. Set `version`, `effective_from` and `summary`. If the change applies to every claim already in hand, use the earlier version's date; the higher version name wins.
2. Add the claim type, before the default one:

   ```json
   { "id": "daycare", "label": "Day care", "match": "dialysis|chemotherapy", "skip_room_limit": true }
   ```

3. Add the co-pay to each plan it covers:

   ```json
   { "id": "daycare-non-network", "clause": "6.2", "percent": 15, "when": { "claim_types": ["daycare"], "network": false } }
   ```

   Conditions: `min_age`, `max_age`, `claim_types`, `network`, `is_icu`, `min_billed`, `diagnosis`, `hospital`. When several rules match, the highest percentage applies, unless a rule has `"stack": true`, which adds it. A misspelt condition is an error, not a rule that silently does nothing.

4. Add the clause wording under `clauses`, copied from the policy document.
5. Add tests in `backend/tests/test_rules.py` for a claim that matches, one that does not, and the boundary. Add cases to `scripts/eval_cases.py`.
6. Run `pytest -q` and `npm run eval`. The gold claims must not change unless the request says so.
7. Record the version, the reason and the evaluation difference in `CHANGELOG.md`.

`test_a_change_request_is_one_new_rules_file` rehearses these steps.
