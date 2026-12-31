# Chest X-ray model card - mediscan-efficientnetb3-pneumonia

Decision-support demo model for the MedMind graduation project. **Not clinically validated.**

| | |
|---|---|
| file | `models/radiology/chest_xray_mediscan_efficientnetb3.keras` (byte copy of `model_review/mediscan_hf_space/x-ray.keras`) |
| SHA-256 | `661ea0f12aa1fd8dcf0ab1853c3468eeee4405d2df8f6a3d87569666b38f3912` |
| served version | `chest_xray_mediscan_efficientnetb3.keras@sha256:661ea0f12aa1fd8d` |
| architecture | EfficientNetB3 (ImageNet initialisation) + GAP/BN/Dropout0.4/Dense256/Dropout0.3/Dense1 sigmoid |
| input | 384x384 RGB raw 0-255, PIL default resize (bicubic) |
| output | sigmoid = P(pneumonia); pneumonia if > 0.5 |
| notebook | `training/chest_xray/Xray_Pneumonia_EfficientNetB3.ipynb` (saves Pneumonia_EfficientNetB3_Final.keras) |
| dataset | Kaggle paultimothymooney/chest-xray-pneumonia (Kermany et al.) - paediatric, CC BY 4.0 |

## Validation

- result: **PASSED_WITHOUT_DATASET**
- notebook (historical): accuracy 0.8942, sensitivity 0.9359, ROC-AUC 0.9515 (Kermany test set, 624 images)
- the Kermany test set was not available: artifact, determinism and sample checks only; the historical numbers are NOT reproduced and the link to the notebook's saved file is unverified.

## Limitations

- Paediatric images (Guangzhou, ages 1-5); adult performance not established.
- Served resize is PIL bicubic while training used TensorFlow bilinear; the validation report gives both.
- Binary normal/pneumonia only; no other findings.

Full report: `docs/folder18/evidence/chest_xray/xray_validation.json` and `docs/folder18/evidence/chest_xray/CHEST_XRAY_VALIDATION.md`.
