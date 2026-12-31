# Kidney CT model card - medmind-kidney-ct-efficientnetb0

Decision-support demo model for the MedMind graduation project. **Not clinically validated.**

| | |
|---|---|
| file | `models/radiology/medmind_kidney_ct_model.keras` |
| SHA-256 | `21c428f48326c76c2a1584dab9d64756f7cd43013be9cd3457cb4d63a9f3d041` |
| served version | `medmind_kidney_ct_model.keras@sha256:21c428f48326c76c` |
| architecture | EfficientNetB0 (ImageNet initialisation) + GAP/BN/Dropout0.35/Dense256/Dropout0.25/Dense4 softmax |
| input | 224x224 RGB raw 0-255, PIL NEAREST |
| classes | cyst, normal, stone, tumor |
| training | MedMind notebook kidney_model_training.ipynb: Kaggle nazmul0087 CT kidney (12,446 images), 517 byte duplicates removed (11,929), split-folders seed 42 70/15/15 (8,348 / 1,788 / 1,793), EfficientNetB0 ImageNet, 224x224 raw 0-255, checkpoint on validation accuracy |
| notebook | `training/kidney_ct/medmind_kidney_ct_training.ipynb` |
| dataset | Kaggle nazmul0087/ct-kidney-dataset-normal-cyst-tumor-and-stone (licence not stated; no patient identifiers) |

## Why this model

Selected by the pre-registered Folder 18 rule: **fallback: active model kept (no fair comparison possible)** (selection result SELECTED_WITHOUT_DATASET).

1. Step 1 eligibility: A2=True, R2=True
2. Steps 2-4 not applicable: no fair common leakage-free set could be built (see report). Tie-breaks only resolve a measured tie, so none is applied (latency alone is not evidence for replacing the active model).
3. No evidence that the other candidate is better -> keep the active MedMind model A2 (documented fallback; no retraining justified).

## Evaluation

- reproduction of the notebook's test confusion matrix: not run
- notebook (historical, not re-measured unless reproduced above): test accuracy 0.9844, macro-F1 0.9806 (n=1793, image-level split)

## Limitations

- Image-level splits; the dataset has no patient identifiers, so patient independence cannot be verified. Neighbouring CT slices of one scan are near-identical, so held-out accuracy within this dataset is optimistic.
- Single public source; behaviour on other scanners, protocols and populations is unknown.
- Dataset licence not stated on Kaggle: research/education use only.

Full report: `docs/folder18/evidence/kidney_ct/kidney_selection.json` and `docs/folder18/evidence/kidney_ct/KIDNEY_CT_SELECTION.md`.
