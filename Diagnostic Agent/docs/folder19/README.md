# MedMind Diagnostic Agent — release guide (Folder 19)

The Diagnostic Agent is a FastAPI service that the MedMind Backend calls for two jobs:

- **Radiology:** it classifies a chest X-ray, brain MRI or kidney CT image with one of three frozen models.
- **Pathology:** it reads a laboratory report image with a vision model. It then flags each value only against the reference range printed on that report.

It is a decision-support demo. **No part of it is clinically validated.**

| Document | Contents |
| --- | --- |
| this file | API contract, error codes, behaviour, privacy, configuration, tests, evidence |
| [RELEASE_NOTES.md](RELEASE_NOTES.md) | what Folder 19 (P0–P3) changed and how it was accepted |
| [DEPENDENCIES.md](DEPENDENCIES.md) | runtime and test packages |
| `ENVIRONMENT_LOCK.txt` | exact versions in the accepted environment (written at release) |
| `FINAL_STRUCTURE.txt` | the project tree after the archive (written at release) |
| `ARCHIVE_PLAN.json` / `ARCHIVE_RECORD.json` | what was archived, why, where, and with which SHA-256 |
| [../folder18/DIAGNOSTIC_AGENT_RELEASE.md](../folder18/DIAGNOSTIC_AGENT_RELEASE.md) | the radiology model release and model cards |
| [../../samples/README.md](../../samples/README.md) | where every sample comes from and what each sample contract is |

## 1. Running the service

```powershell
conda activate medmind-diagnostics311
cd "<Diagnostic Agent folder>"
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 9100
```

The Backend reaches it at `DIAGNOSTIC_AGENT_URL` (default `http://127.0.0.1:9100`). It waits up to `DIAGNOSTIC_AGENT_TIMEOUT_SECONDS` (default 15 s).

## 2. API contract

Every `/v1/*` and `/ready` answer carries `Cache-Control: no-store` and `Pragma: no-cache`. That includes error answers.

### `GET /health`

Returns `{"status": "ok", "service": "medmind-diagnostic-agent"}`. It answers even while a model is running.

### `GET /ready`

- **200** when all three radiology models are loaded from hash-verified files.
- **503** otherwise.
- The body lists each model (`loaded`, `sha256_verified`, `model_version`) and the warm-up state.
- It also reports whether pathology is `enabled` and `configured`, as booleans. The key itself is never included.
- `vision_deadline_seconds` gives the configured deadline.

### `POST /v1/radiology/analyze`

The request is multipart, with:

- `modality`: `chest_xray`, `brain_mri` or `kidney_ct`;
- `file`: a JPEG or PNG image.

A 200 answer has these fields:

| field | type | meaning |
| --- | --- | --- |
| `modality` | string | as requested |
| `classification` | string | the class with the highest probability |
| `probabilities` | object string→number | every class of the model, 0–1 |
| `confidence` | number 0–1 | the probability of `classification` |
| `inference_latency_ms` | number ≥ 0 | model time |
| `model_name` | string | from the model card |
| `model_version` | string | `<file>@sha256:<first 16 hex>`: the exact weights |
| `limitations` | list of strings | shown to clinicians with the result |

The Backend stores this as a radiology persistence contract (`schema_version` "1.0" plus the same fields).

### `POST /v1/pathology/analyze`

The request is multipart, with `file`: a JPEG or PNG image of a lab report.

A 200 answer has these fields:

| field | type | meaning |
| --- | --- | --- |
| `schema_version` | "1.0" | |
| `document_type` | string or null | `cbc`, `glycemic`, `renal`, `liver`, `lipid`, `mixed_lab_report`, `other` |
| `unreadable_fields` | list of strings | notes on anything not interpreted: name and reason only |
| `results[]` | list, report order, at least one | one row per extracted result |

Each row has:

| field | type | meaning |
| --- | --- | --- |
| `result_index` | int | position on the report (0, 1, 2, …) |
| `panel` | string or null | panel the test was mapped to |
| `raw_name` | string ≤ 200 | as printed |
| `canonical_name` | string ≤ 100 or null | MedMind test name |
| `value` | number or null | finite, \|x\| < 1e12, ≤ 6 decimals |
| `unit` | string ≤ 50 or null | as printed |
| `reference_min`, `reference_max` | number or null | bounds actually used for the flag |
| `reference_text` | string ≤ 200 or null | as printed |
| `flag` | `low`, `normal`, `high` or `unknown` | |
| `mapping_status` | `mapped`, `unmapped` or `unreadable` | |

Every 200 answer can be stored by the Backend without changing it. This is checked against the Backend's own schemas and persistence service in the test suite.

### Error answers

The body is `{"detail": {"code": "<CODE>", "message": "...", ...}}`. The Backend raises `DiagnosticAgentRequestError(<CODE>)` for every status ≥ 400.

| HTTP | code | when |
| --- | --- | --- |
| 400 | `EMPTY_DIAGNOSTIC_FILE` | the upload is empty |
| 400 | `UNSUPPORTED_RADIOLOGY_MODALITY` | modality is not one of the three |
| 413 | `DIAGNOSTIC_FILE_TOO_LARGE` | over `DIAGNOSTIC_MAX_IMAGE_BYTES` |
| 415 | `UNSUPPORTED_DIAGNOSTIC_FILE_TYPE` | declared type is not JPEG/PNG |
| 422 | `INVALID_DIAGNOSTIC_IMAGE` | the bytes are not a readable JPEG/PNG of the declared type, have too many pixels, or the model cannot read them. `reason` says which. Nothing reaches a model or the vision provider. |
| 422 | `NO_LAB_RESULTS_FOUND` | no lab result could be read |
| 422 | `PATHOLOGY_RESULT_NOT_PERSISTABLE` | a field could not be stored unchanged. `problems` lists index, field, reason and limit, never the values. Nothing is truncated or rounded. |
| 500 | `RADIOLOGY_ANALYSIS_FAILED` | unexpected radiology failure |
| 500 | `PATHOLOGY_CONTRACT_ERROR` | internal consistency check failed |
| 502 | `PATHOLOGY_EXTRACTION_INVALID` | the vision model's answer was not the required JSON |
| 502 | `PATHOLOGY_PROVIDER_ERROR` | the provider refused the request |
| 503 | `PATHOLOGY_PROVIDER_UNAVAILABLE` | connection error, rate limit or provider 5xx |
| 503 | `PATHOLOGY_SERVICE_DISABLED` | `DIAGNOSTIC_PATHOLOGY_ENABLED=0` |
| 503 | `PATHOLOGY_SERVICE_NOT_CONFIGURED` | no OpenAI key or vision model configured |
| 503 | `PATHOLOGY_ANALYSIS_FAILED` | any other pathology failure |
| 504 | `PATHOLOGY_PROVIDER_TIMEOUT` | the vision deadline passed (`deadline_seconds`) |

## 3. Pathology behaviour: unknown rather than a guess

- **Ranges.** Values are flagged only against the reference range printed on the same report. MedMind never invents a range. No range means the flag is `unknown`.
- **Numbers.** Values must be plain JSON numbers. NaN, infinity, booleans and ambiguous separators ("250,000", "1,234.5") are not interpreted. They are noted in `unreadable_fields`, and the row becomes `unreadable`.
- **Range shapes that are read:** "a - b", "up to b", "<= b", "≤ b", "< b", ">= a", "≥ a" and "> a".
  - "<" and ">" exclude the bound itself.
  - A unit printed after the range is used only when it is the result's unit.
  - Any other wording (for example sex- or age-specific text) gives no bounds.
- **Conflicts.** A range that is inverted, conflicts with the numeric bounds, or is printed in another unit gives `unknown`.
- **Test names.** Names are matched to fixed alias tables after one shared cleaning step (case, spaces, `_ - . :`, brackets).
  - A differential percentage (e.g. "Neutrophils") is mapped only when reported in %.
  - Unknown names stay `unmapped` with flag `unknown`.
- **Persistence.** Rows keep report order (`result_index`).
  - Empty extractions return 422 `NO_LAB_RESULTS_FOUND`.
  - Anything the Backend could not store unchanged returns 422 `PATHOLOGY_RESULT_NOT_PERSISTABLE`.

## 4. Privacy and data flow

- **Lab report image.** It goes to the configured OpenAI vision model, with `store=False`. The whole image is sent, including any name or ID printed on it.
- **No API cache.** The API never caches patient reports. `CachedLabImageExtractor` exists for scripts only. It must live outside the project, its key covers the model and prompt, and it never stores empty results.
- **Temp files.** Uploads are written only to a private temp folder (`DIAGNOSTIC_UPLOAD_TMP_DIR`, files prefixed `medmind_upload_`). They are deleted after each request, including failed and timed-out ones. Leftovers are swept at start-up.
- **Logs.** Logs carry the error code, exception type and code location. They never contain values, names, messages or images (tested).
- **Switch.** `DIAGNOSTIC_PATHOLOGY_ENABLED=0` stops all vision-provider calls (for demos without a key).
- **Tests.** Tests and the benchmark send only synthetic images to a real provider.

## 5. Configuration (environment variables)

| variable | default | |
| --- | --- | --- |
| `OPENAI_API_KEY` | — | needed for pathology |
| `OPENAI_VISION_MODEL` (or `OPENAI_MODEL`) | — | needed for pathology |
| `DIAGNOSTIC_VISION_DEADLINE_SECONDS` | 12 | whole vision call, retries included |
| `DIAGNOSTIC_VISION_MAX_RETRIES` | 0 | |
| `DIAGNOSTIC_VISION_STRUCTURED_OUTPUT` | auto | `auto` (strict schema, falls back if the model refuses it), `on`, `off` |
| `DIAGNOSTIC_PATHOLOGY_ENABLED` | 1 | |
| `DIAGNOSTIC_MAX_IMAGE_BYTES` | 10485760 | |
| `DIAGNOSTIC_MAX_IMAGE_PIXELS` | 40000000 | |
| `DIAGNOSTIC_UPLOAD_TMP_DIR` | `%TEMP%\medmind_diagnostic_uploads` | |
| `DIAGNOSTIC_RADIOLOGY_WARMUP_ENABLED` | 1 | load and warm the three models at start-up |

## 6. Tests and evidence

Install the test packages with `python -m pip install -r requirements-test.txt`.

| tier | marker | runs | evidence label |
| --- | --- | --- | --- |
| unit | — | always | **MOCKED**: fake models and fake vision provider |
| artifact | `artifact` | when `models/radiology` exists; skipped otherwise | **ARTIFACT**: the model files and their SHA-256 |
| real model | `real_model` | `MEDMIND_RUN_REAL_MODEL=1` | **REAL-MODEL**: TensorFlow with the frozen models |
| real provider | `real_provider` | `MEDMIND_RUN_REAL_PROVIDER=1` | **REAL-PROVIDER**: synthetic images only, costs API calls |
| backend | `backend` | `MEDMIND_BACKEND_ROOT=<Backend folder>` (+ `MEDMIND_BACKEND_PYTHON`) | **BACKEND**: the Backend's own code, no database |

Two switches change how the tiers report:

- `MEDMIND_REQUIRE_ARTIFACTS=1` turns a skipped artifact test into a failure. Release acceptance uses it.
- `MEDMIND_TIER_REPORT=<file>` writes the counts per tier.

The pathology data used by the tests:

- `tests/fixtures/pathology/golden_panels.json` holds the five panels with their exact expected answers.
- `edge_cases.json` holds the synthetic edge cases.

**Optional real-provider benchmark:** `scripts/real_provider_benchmark.py`. It uses synthetic images only and writes its report outside the project.

**Sample contracts:** `scripts/regenerate_sample_contracts.py` regenerates them:

- pathology: MOCKED;
- radiology: REAL-MODEL;
- `--check` compares them with the files on disk.
