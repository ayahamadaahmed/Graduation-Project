# Kidney CT model selection (Folder 18 Part 6)

Run 2026-12-22 15:33:33 - 2026-12-22 15:33:53 on `D:\University\Graduation Project\Agents\Backend\Diagnostic Agent`. Result: **SELECTED_WITHOUT_DATASET**.

Read-only: the project, the models and the dataset were not modified. These are measurements of model artifacts on public research images; they are not clinical validation.

## Candidates

| | file | SHA-256 | static check | reproduction | class mapping | eligible |
|---|---|---|---|---|---|---|
| A2 | `medmind_kidney_ct_model.keras` | `21c428f48326c76c...` | ok | not run | True | True |
| R2 | `kidney_efficientnetb0_final.keras` | `21ed786723feaed2...` | ok | not run | True | True |

**A2** training: MedMind notebook kidney_model_training.ipynb: Kaggle nazmul0087 CT kidney (12,446 images), 517 byte duplicates removed (11,929), split-folders seed 42 70/15/15 (8,348 / 1,788 / 1,793), EfficientNetB0 ImageNet, 224x224 raw 0-255, checkpoint on validation accuracy. Notebook test accuracy 0.9844, macro-F1 0.9806 (historical, from the notebook).

**R2** training: MediScan notebook (git blob fd3075ae): same Kaggle dataset WITHOUT de-duplication (12,446), split-folders seed 42 70/15/15 (8,710 / 1,865 / 1,871), EfficientNetB0 ImageNet, 224x224 raw 0-255, checkpoint on validation accuracy. Notebook test accuracy 0.9786, macro-F1 0.9721 (historical, from the notebook).

## Latency (served wrapper path, CPU)

- A2: model p50 57.8856 ms, p95 60.5641 ms (n=4)
- R2: model p50 57.6309 ms, p95 58.7060 ms (n=4)

## Project samples (smoke test, 4 images - not an evaluation)

- A2: cyst_test.jpg -> cyst (0.9747), normal_test.jpg -> normal (0.6034), stone_test.jpg -> stone (0.7233), tumor_test.jpg -> tumor (0.9067)
- R2: cyst_test.jpg -> cyst (1.0), normal_test.jpg -> normal (0.7984), stone_test.jpg -> stone (0.9998), tumor_test.jpg -> tumor (1.0)

## Decision

1. Step 1 eligibility: A2=True, R2=True
2. Steps 2-4 not applicable: no fair common leakage-free set could be built (see report). Tie-breaks only resolve a measured tie, so none is applied (latency alone is not evidence for replacing the active model).
3. No evidence that the other candidate is better -> keep the active MedMind model A2 (documented fallback; no retraining justified).

**Selected: A2** - `models/radiology/medmind_kidney_ct_model.keras`, SHA-256 `21c428f48326c76c2a1584dab9d64756f7cd43013be9cd3457cb4d63a9f3d041`, decided by fallback: active model kept (no fair comparison possible).
- The dataset has no patient identifiers: patient-level independence of any split cannot be verified.
- Historical numbers are the notebooks' outputs; only the numbers computed above were reproduced here.
