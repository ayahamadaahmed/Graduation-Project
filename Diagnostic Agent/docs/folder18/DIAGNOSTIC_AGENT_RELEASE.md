# MedMind Diagnostic Agent - final release (Folder 18)

Installed 2026-12-22 15:35:26 by `MedMind Folder 18 Part 6 - final Diagnostic Agent release (2026-12-22)`. Decision-support demo; no model is clinically validated.

## Active radiology models (exactly three)

| modality | file | served model_version | model_name |
|---|---|---|---|
| brain_mri | `models/radiology/medmind_brain_mri_model_v2.keras` | `medmind_brain_mri_model_v2.keras@sha256:5ae9022d3c6945fa` | `medmind-brain-mri-efficientnetb0-v2` |
| kidney_ct | `models/radiology/medmind_kidney_ct_model.keras` | `medmind_kidney_ct_model.keras@sha256:21c428f48326c76c` | `medmind-kidney-ct-efficientnetb0` |
| chest_xray | `models/radiology/chest_xray_mediscan_efficientnetb3.keras` | `chest_xray_mediscan_efficientnetb3.keras@sha256:661ea0f12aa1fd8d` | `mediscan-efficientnetb3-pneumonia` |

Each wrapper resolves its file against the project root and refuses to load it unless its SHA-256 matches `models/radiology/MODEL_MANIFEST.json` (fail closed). Every API result reports `<file>@sha256:<16 hex>` so a stored EHR row identifies the exact weights.

## Folder structure (release)

```
models/radiology/
  MODEL_MANIFEST.json
  medmind_brain_mri_model_v2.keras
  medmind_kidney_ct_model.keras
  chest_xray_mediscan_efficientnetb3.keras
src/diagnostics/radiology/      wrappers, types, processor, persistence contract
src/api/app.py                  POST /v1/radiology/analyze (unchanged)
samples/kidney_ct/  samples/chest_xray/{validation,smoke}/  samples/brain_mri/
training/brain_mri/v2/          Brain MRI V2 code + notebook (Part 5)
training/kidney_ct/             kidney notebooks (MedMind + original MediScan) + README
training/chest_xray/            X-ray notebook + README
docs/folder18/                  model cards, this file, evidence/<modality>/
tests/                          unit, wrapper, release and API tests
(no model_review/ - archived outside the project after acceptance)
```

## Archive

`model_review/` (original MediScan files, the rejected kidney model, COVID CT model, review samples) is archived OUTSIDE the project by `install.py --archive`, with per-file SHA-256 verification and `ARCHIVE_MANIFEST.json`. See the manifest's `release` block for the archive location.

## Not changed

Brain MRI V2 (Part 5, frozen), the API module, Booking, RAG / Medical Information and Clinical Notes (incl. its ONNX models).
