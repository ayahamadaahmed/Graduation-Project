# Samples

There are no real patient data in this folder. Every image either comes from a public demo report with a fictitious patient or from a public, de-identified research dataset. Real-provider tests never send these images: they draw their own synthetic reports (see `scripts/real_provider_benchmark.py`).

## Lab report images (pathology)

These are public vendor demo reports. The patients are fictitious, and no licence is recorded. Each panel's rows were transcribed by hand into `tests/fixtures/pathology/golden_panels.json`; the transcription was checked row by row against the image in Folder 19 P2.

| file | what it is | panel |
| --- | --- | --- |
| `cbc_sample.png` | GNU Health demo laboratory report (GNU Solidario Hospital), fictitious patient | cbc |
| `glycemic_sample.png` | LabCorp "SAMPLE REPORT" (Hemoglobin A1c), fictitious patient | glycemic |
| `renal_sample.png` | Labsmart Software "Sample Letterhead" kidney function test, fictitious patient | renal |
| `liver_sample.png` | Labsmart Software "Sample Letterhead" liver function test, fictitious patient | liver |
| `lipid_sample.png` | Labsmart Software "Sample Letterhead" lipid profile, fictitious patient | lipid |

## Radiology images

| folder | source (see the model cards in `docs/folder18/`) | used by |
| --- | --- | --- |
| `kidney_ct/cyst_test.jpg`, `normal_test.jpg`, `stone_test.jpg`, `tumor_test.jpg` | Kaggle nazmul0087 CT kidney dataset (no patient identifiers; licence not stated: research/education use only) | acceptance, kidney contract |
| `chest_xray/validation/NORMAL/`: `IM-0001-0001.jpeg`, `IM-0007-0001.jpeg`, `IM-0129-0001.jpeg`, `NORMAL2-IM-1436-0001.jpeg` | Kaggle paultimothymooney chest-xray-pneumonia (Kermany et al.), CC BY 4.0, de-identified | acceptance |
| `chest_xray/validation/PNEUMONIA/`: `person1000_virus_1681.jpeg`, `person100_bacteria_475.jpeg`, `person100_bacteria_481.jpeg`, `person109_bacteria_528.jpeg` | same dataset | acceptance |
| `chest_xray/smoke/TestImages/IM-0001-0001.jpeg`, `person15_virus_46.jpeg` | same dataset | smoke checks, chest X-ray contract |
| `brain_mri/` | no image is kept; acceptance and the brain contract use synthetic images | — |

## Sample persistence contracts

Each contract file states its `evidence`, how it was made and from what input. Regenerate them with `scripts/regenerate_sample_contracts.py`.

| file | evidence | made from |
| --- | --- | --- |
| `pathology/cbc_persistence_contract.json` | MOCKED | golden transcription of `cbc_sample.png` → real API and pipeline, fake vision provider |
| `pathology/glycemic_persistence_contract.json` | MOCKED | same, `glycemic_sample.png` |
| `pathology/renal_persistence_contract.json` | MOCKED | same, `renal_sample.png` |
| `pathology/liver_persistence_contract.json` | MOCKED | same, `liver_sample.png` |
| `pathology/lipid_persistence_contract.json` | MOCKED | same, `lipid_sample.png` |
| `kidney_ct/kidney_real_persistence_contract.json` | REAL-MODEL | frozen Kidney CT model on `kidney_ct/normal_test.jpg` |
| `chest_xray/chest_xray_real_persistence_contract.json` | REAL-MODEL | frozen chest X-ray model on `chest_xray/smoke/TestImages/IM-0001-0001.jpeg` |
| `brain_mri/brain_mri_real_persistence_contract.json` | REAL-MODEL | frozen Brain MRI V2 model on a synthetic gradient (its classification means nothing) |

Only the release machine regenerates the REAL-MODEL contracts: the installer's `--contracts` stage does it with the frozen models. Their `inference_latency_ms` changes from run to run.

No contract here comes from a real vision provider. The unlabelled `cbc_real_persistence_contract.json`, of unknown date and model, was archived in Folder 19 P3.

Nothing here is clinical validation.
