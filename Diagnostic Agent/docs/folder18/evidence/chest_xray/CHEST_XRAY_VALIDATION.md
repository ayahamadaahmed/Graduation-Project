# Chest X-ray validation (Folder 18 Part 6)

Run 2026-12-22 15:33:54 - 2026-12-22 15:34:13. Result: **PASSED_WITHOUT_DATASET**.

Read-only. Measurements of a model artifact on public research images (Kermany et al., paediatric); not clinical validation.

## Artifact

- file `D:\University\Graduation Project\Agents\Backend\Diagnostic Agent\model_review\mediscan_hf_space\x-ray.keras`
- SHA-256 `661ea0f12aa1fd8dcf0ab1853c3468eeee4405d2df8f6a3d87569666b38f3912` (49267318 bytes); served version `x-ray.keras (pre-release wrapper)`
- architecture: {'name': 'efficientnetb3', 'layers': 385, 'rescaling_layers': 2}, input [384, 384, 3], output {'units': 1, 'activation': 'sigmoid', 'name': 'dense_1'}; head ['GlobalAveragePooling2D()', 'BatchNormalization()', 'Dropout(0.4)', 'Dense(256)', 'Dropout(0.3)', 'Dense(1)']
- static problems: none

## Project samples (10 images; 8/9 labelled ones correct - a smoke test, not an evaluation)

- `model_review/xray_validation/NORMAL/IM-0001-0001.jpeg`: label normal, P(pneumonia) 0.1306 -> normal
- `model_review/xray_validation/NORMAL/IM-0007-0001.jpeg`: label normal, P(pneumonia) 0.0351 -> normal
- `model_review/xray_validation/NORMAL/IM-0129-0001.jpeg`: label normal, P(pneumonia) 0.0629 -> normal
- `model_review/xray_validation/NORMAL/NORMAL2-IM-1436-0001.jpeg`: label normal, P(pneumonia) 0.1944 -> normal
- `model_review/xray_validation/PNEUMONIA/person1000_virus_1681.jpeg`: label pneumonia, P(pneumonia) 0.9096 -> pneumonia
- `model_review/xray_validation/PNEUMONIA/person100_bacteria_475.jpeg`: label pneumonia, P(pneumonia) 0.7024 -> pneumonia
- `model_review/xray_validation/PNEUMONIA/person100_bacteria_481.jpeg`: label pneumonia, P(pneumonia) 0.9742 -> pneumonia
- `model_review/xray_validation/PNEUMONIA/person109_bacteria_528.jpeg`: label pneumonia, P(pneumonia) 0.9210 -> pneumonia
- `model_review/xray_smoke_samples/TestImages/IM-0001-0001.jpeg`: label None, P(pneumonia) 0.1306 -> normal
- `model_review/xray_smoke_samples/TestImages/person15_virus_46.jpeg`: label pneumonia, P(pneumonia) 0.2164 -> normal

## Latency (CPU, served path): model p50 96.9421 ms, p95 101.6619 ms (n=10)

Historical numbers are the notebook's outputs; the identity of x-ray.keras with the notebook's Pneumonia_EfficientNetB3_Final.keras is supported only if the reproduction above succeeds.
