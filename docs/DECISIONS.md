# Design decisions

Each entry says what we chose, why, and what it costs.

## 1. Code calculates, the LLM explains

**Chosen:** `adjudicator.py` produces every amount and decision. The language model runs afterwards and receives both as fixed facts.

**Why:** a payable amount has to be the same every time, and an officer must be able to repeat the sum. A model can be right on average and still wrong on the claim in front of you.

**Cost:** a new kind of rule needs a rules file or code. A prompt change is not enough.

**Exception:** if the parser misses a name, date or diagnosis, the model may locate it. The value is accepted only when its quote is on the cited page, and dates are parsed again from the quote. The claim is marked `assisted_extraction`. The rules then use that field, so this is the one indirect route from the model to a result.

## 2. Rules are data, versioned by date

**Chosen:** one complete JSON file per version in `backend/rules/`. A claim uses the version in force on its admission date.

**Why:** the scope is expected to change mid-week, and an older claim must keep its older rules. A misspelt condition raises an error, so a typo cannot quietly switch a rule off.

**Cost:** each file repeats the unchanged rules. In return, any version can be read on its own.

## 3. Uncertain claims become queries

**Chosen:** missing evidence, conflicting dates, an unknown plan or an unreachable core sends the claim to an officer.

**Why:** a wrong payment costs more than a question. Quality problems are also kept apart from fraud flags, so a bad photo is not reported as fraud.

**Cost:** more work for officers when documents are poor.

## 4. An OCR repair needs proof

**Chosen:** a misread amount is corrected only when exactly one plausible reading makes the lines match the printed total. The repair is shown to the officer.

**Why:** a mismatched total is also a sign of tampering. Repairing freely would hide the fraud we are looking for.

**Cost:** some honest misreadings stay as queries.

## 5. The database is the queue

**Chosen:** a worker takes a claim by writing a 45-second lease, and renews it while it lives.

**Why:** there is no broker to install on-prem or on Vercel. If a worker dies, the next poll, dashboard refresh or sweep takes the claim over.

**Cost:** it suits a pilot, not full volume. The route to a managed queue is in [architecture](../ARCHITECTURE.md#scale).

## 6. A core write has a fixed identity

**Chosen:** `RequestId` is a hash of the claim, decision, amount and number of overrides. Remarks are left out.

**Why:** the core is slow and can lose an answer. A retry must not create a second instruction, and neither should a reworded remark. An override does create a new one.

**Cost:** it relies on the core treating a repeated `RequestId` as the same request. Confirming that is a [day 1 question](ROLLOUT.md#what-we-need-to-learn-first).

## 7. Three ways to recognise a bill

**Chosen:** the file's hash, the bill number, and the patient, stay and amounts together. Only the later claim is flagged.

**Why:** a rescan changes the file, and a fraudster can change the number. A short bill number such as INV-00123 counts only together with the hospital's name, because two hospitals can share it. Flagging the original would punish the wrong claim.

**Cost:** two real stays with identical patient, dates and amounts would be queried. A test bill sent again under a new claim ID is also reported, so run `scripts/reset_claims.py` after testing.

## 8. OCR and the model can be replaced

**Chosen:** Azure Document Intelligence and local Tesseract return the same structure. The model is optional.

**Why:** data must stay in India, and some insurers will not allow a cloud service. The on-prem install works with neither.

**Cost:** Tesseract is weaker on phone photos and handwriting.
