# Folder 19 — Diagnostic Agent finalisation (2026-12-22)

Folder 19 began with a read-only audit that found defects D1–D20. It then fixed them in four phases. Each phase was delivered as a package with an installer (`--check`, verified backup, automatic undo), a rollback and a baseline/accept acceptance tool. Each phase was accepted on Windows before the next one started.

**Throughout, nothing touched:**

- the three radiology model files, `MODEL_MANIFEST.json` and the radiology code;
- the API response models;
- Booking, RAG, Clinical Notes, the Backend and every database.

The Backend accepts every new error code: it raises one error type for all statuses ≥ 400 and reads `detail.code`.

## Evidence labels

| label | meaning |
| --- | --- |
| MOCKED | real API and pipeline code, fake vision provider and/or fake models; synthetic or transcribed data |
| ARTIFACT | the model files and their SHA-256 against `MODEL_MANIFEST.json` |
| REAL-MODEL | TensorFlow inference with the frozen models (predictions compared before/after each phase: tolerance 2e-6 per probability; class, `model_version` and hashes identical) |
| REAL-PROVIDER | the real OpenAI vision model, synthetic images only (optional benchmark) |
| BACKEND | the Backend's own schemas, persistence service and HTTP client, with an in-memory stub and no database |
| WINDOWS / SANDBOX | where a result was produced; only WINDOWS acceptance counts for the release |

None of these labels means clinical validation.

## P0 — pathology data safety (D1, D2, D3, D4, D5, D10)

- **Numbers.** One strict number parser (`lab_numbers.py`). NaN, infinity, booleans and ambiguous comma numbers are never interpreted.
- **Ranges.** Inverted, conflicting or ambiguous ranges give no bounds, so the flag is `unknown`.
- **Order.** Rows keep report order (`result_index`), including when names repeat.
- **Persistence.** Empty extractions return 422 `NO_LAB_RESULTS_FOUND`. Anything the Backend could not store unchanged returns 422 `PATHOLOGY_RESULT_NOT_PERSISTABLE`. Nothing is truncated or rounded.
- **Document type.** It is validated, and the legacy `mixed_lab_report` is kept.

Accepted on Windows (two acceptance-tool corrections, carried forward):

- the Backend snapshot excludes only the package's own files inside the nested folder;
- the radiology tolerance is 2e-6.

## P1 — API hardening (D6, D7, D8, D9, D11, D12, D13, D20)

- **Start-up.** Lifespan start-up replaces the deprecated startup event.
- **Uploads.** Every upload's content is validated: magic bytes, declared type, Pillow verify and load, pixel limit. Failures return 422 `INVALID_DIAGNOSTIC_IMAGE`.
- **Concurrency.** Radiology runs in worker threads with one lock per model.
- **Vision call.**
  - A 12 s deadline with no retries gives 504 when it passes.
  - Requests are sent with `store=False`.
  - Output is strict structured output, falling back to local validation only if the model refuses the schema.
  - Errors are typed (502/503/504).
- **Logs** contain no data.
- **Other additions:**
  - model input errors return 422;
  - `Cache-Control: no-store`;
  - `GET /ready`;
  - a private, swept temp folder;
  - the `DIAGNOSTIC_PATHOLOGY_ENABLED` switch.

Accepted on Windows. The test dependency httpx 0.29.0 was added.

## P2 — pathology panels and test tiers (D15, D16, D17, D18)

- **D15.** One name cleaner for all panels; the alias tables are unchanged. A differential % is mapped only when it is reported in %.
- **D16.** Ranges written with `<=`/`>=`, the "≤"/"≥" symbols and `=<` are read. A unit printed after a range is used only when it is the result's unit. "<" and ">" are strict.
- **D17.** One pattern vocabulary for all engines.
- **D18.** Stable `missing_fields` order.
- **Tests.** Test tiers (`tests/conftest.py`), five golden panel tests, 12 synthetic edge cases, a Backend contract tier and `requirements-test.txt`.

Accepted on Windows.

## P3 — cleanup and final release (D14, D19)

- **D14.** The lab-extraction cache (scripts only) is keyed on image, model, prompt, schema and extractor. It never stores empty results and refuses a folder inside the project.
- **D19.** Trailing whitespace was removed from the pathology modules. A test checks there is no trailing whitespace and no duplicate import in `src/` outside the frozen radiology code.
- **Real-provider scripts.** The seven `scripts/test_real_*.py` scripts are replaced by `scripts/real_provider_benchmark.py`. It is optional, sends synthetic reports only, writes its report outside the project and is labelled REAL-PROVIDER.
- **Sample contracts** are regenerated and labelled by `scripts/regenerate_sample_contracts.py`:
  - pathology: five panels, MOCKED;
  - radiology: three modalities, REAL-MODEL, generated on the release machine.
- **Documentation.** This folder and `samples/README.md`. The environment lock is written on the release machine.
- **Archive.** The approved files are archived outside the project (`ARCHIVE_PLAN.json`). Archiving happens only after acceptance, a dependency check, a rehearsal archive-and-rollback, and SHA-256 verification of every copy. `ARCHIVE_RECORD.json` and `FINAL_STRUCTURE.txt` record the result.
