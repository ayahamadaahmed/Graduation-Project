# Folder 18 Part 2 - Brain MRI evaluation: MedMind vs original MediScan

Generated 2026-12-21 19:29 on this machine. **Demo test results - not clinical validation.** Acceptance targets below are preliminary graduation-demo targets.

Environment: {'python': '3.11.17', 'platform': 'Windows-10-10.0.26300-SP0', 'numpy': '2.4.6', 'PIL': '12.3.0', 'tensorflow': '2.20.0', 'keras': '3.15.1', 'machine': 'AMD64', 'processor': 'Intel64 Family 6 Model 183 Stepping 1, GenuineIntel'}

## 1. Artifacts

| | MedMind | MediScan |
|---|---|---|
| path | `D:\University\Graduation Project\Agents\Backend\Diagnostic Agent\models\radiology\medmind_brain_mri_model.keras` | `D:\University\Graduation Project\Agents\Backend\Diagnostic Agent\model_review\mediscan_hf_space\best_brain_tumor_model.keras` |
| SHA-256 | `8dd0ab2ce5c8c156d38b72c9b7c3152f42a25051fbdf09013c922033fcdaa32f` | `d49123f8c7781cf1aa802079ea8c6841678b18b994f3f83b668109a9ba25bb95` |
| bytes | `51524830` | `51857930` |
| model name | `MedMind_BrainMRI_EfficientNetB0` | `EfficientNetB0_BrainTumor` |
| Keras version / saved | 3.13.2 / 2026-10-03@16:13:28 | 3.13.2 / 2026-07-02@23:07:31 |
| parameters | `4383655` | `4383655` |
| load + warm-up s | `1.91` | `1.69` |
- MedMind architecture vs its notebook: **match**; zero-input softmax sums to 1: True
- MediScan architecture vs its notebook: **match**; zero-input softmax sums to 1: True
- Unchanged after the run: {'medmind': True, 'mediscan': True}

## 2. Class mapping

- MedMind: wrapper order ['glioma', 'meningioma', 'notumor', 'pituitary'] vs notebook ['glioma', 'meningioma', 'notumor', 'pituitary'] -> same; on the test set the served order is the best of all 24 orders (accuracy 0.9194 vs next best order 0.5387).
- MediScan: wrapper order ['glioma', 'meningioma', 'notumor', 'pituitary'] vs notebook ['glioma', 'meningioma', 'notumor', 'pituitary'] -> same; on the test set the served order is the best of all 24 orders (accuracy 0.9537 vs next best order 0.5244).

## 3. Preprocessing (stratified sample, same images for every variant)

| variant | MedMind acc / macro F1 | MediScan acc / macro F1 |
|---|---|---|
| served_nearest | 0.9275 / 0.9260 | 0.9600 / 0.9590 |
| bilinear | 0.9425 / 0.9414 | 0.9675 / 0.9670 |
| bicubic_mediscan_app | 0.9450 / 0.9440 | 0.9650 / 0.9646 |
| scaled_0_1 | 0.2500 / 0.1000 | 0.2500 / 0.1000 |
| bgr_channels | 0.9275 / 0.9260 | 0.9600 / 0.9590 |
- MedMind: batched served preprocessing agrees with the wrapper on 400/400 images (max prob diff 1.07e-06).
- MediScan: batched served preprocessing agrees with the wrapper on 400/400 images (max prob diff 1.37e-06).
- served_nearest = the production wrapper (and both notebooks' loaders). bicubic = the MediScan app's resize. scaled_0_1 and bgr_channels are deliberate errors: a large drop confirms raw 0-255 RGB is what the models expect.

## 4. Reproduction of historical notebook results (original 1,600 test images)

- **MedMind**: measured accuracy 0.9194 vs historical 0.9194 -> **REPRODUCED exactly**. Measured confusion matrix [[310, 53, 28, 9], [12, 364, 6, 18], [0, 0, 399, 1], [1, 1, 0, 398]].
- **MediScan**: measured accuracy 0.9537 vs historical 0.9531 -> **REPRODUCED within 0.5 points**. Measured confusion matrix [[331, 38, 25, 6], [1, 395, 1, 3], [0, 0, 400, 0], [0, 0, 0, 400]].

## 5. Leakage audit (Training vs Testing)

- Pixel-identical test images: 114
- Mirrored/rotated/re-encoded duplicates: 1077 (by class {'glioma': 119, 'meningioma': 270, 'notumor': 393, 'pituitary': 295}); related (same-scan) images: 168
- Cross-split label conflicts: 4
- Clean manifests: pixel 1468 {'glioma': 379, 'meningioma': 298, 'notumor': 391, 'pituitary': 400}; transform 407 {'glioma': 269, 'meningioma': 25, 'notumor': 8, 'pituitary': 105}; strict 259 {'glioma': 217, 'meningioma': 14, 'pituitary': 28}
- MediScan's checkpoints were selected on the Testing folder, so even the internal clean subsets are not independent of MediScan's model selection. MedMind selected on a validation split of Training (which itself overlaps Training heavily).

## 6. Paired comparisons on identical images

### Original test set (1,600) - LEAKY: most images duplicate training images

n = 1600 images; per class: {'glioma': 400, 'meningioma': 400, 'notumor': 400, 'pituitary': 400}

| metric | MedMind | MediScan |
|---|---|---|
| accuracy | 0.9194 | 0.9537 |
| balanced accuracy | 0.9194 | 0.9537 |
| accuracy 95% CI | 0.9062-0.9319 | 0.9431-0.9637 |
| macro precision | 0.9216 | 0.9565 |
| macro recall | 0.9194 | 0.9537 |
| **macro F1** | **0.9173** | **0.9525** |
| macro F1 95% CI | 0.9037-0.9297 | 0.9419-0.9627 |
| weighted F1 | 0.9173 | 0.9525 |
| ECE / Brier | 0.0629 / 0.1187 | 0.0224 / 0.0738 |
| model.predict p50 / p95 ms | 55.1 / 59.5 | 55.0 / 59.6 |
| end-to-end p50 / p95 ms | 56.4 / 60.9 | 56.2 / 60.8 |
| meets demo targets | True | True |

Per class (precision / recall / F1; support):

| class | MedMind | MediScan | recall diff (95% CI) |
|---|---|---|---|
| glioma | 0.960 / 0.775 / 0.858 (400) | 0.997 / 0.828 / 0.904 (400) | -0.052 (-0.077..-0.031) |
| meningioma | 0.871 / 0.910 / 0.890 (400) | 0.912 / 0.988 / 0.948 (400) | -0.078 (-0.107..-0.052) |
| notumor | 0.921 / 0.998 / 0.958 (400) | 0.939 / 1.000 / 0.969 (400) | -0.002 (-0.008..+0.000) |
| pituitary | 0.934 / 0.995 / 0.964 (400) | 0.978 / 1.000 / 0.989 (400) | -0.005 (-0.013..+0.000) |

Confusion matrices (rows = true, columns = predicted):

MedMind:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 310 | 53 | 28 | 9 |
| meningioma | 12 | 364 | 6 | 18 |
| notumor | 0 | 0 | 399 | 1 |
| pituitary | 1 | 1 | 0 | 398 |

MediScan:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 331 | 38 | 25 | 6 |
| meningioma | 1 | 395 | 1 | 3 |
| notumor | 0 | 0 | 400 | 0 |
| pituitary | 0 | 0 | 0 | 400 |

Paired: macro-F1 difference (MedMind - MediScan) = -0.0352 (95% CI -0.0451..-0.0265) -> MediScan higher (CI excludes 0); accuracy difference -0.0344; McNemar exact p = 6.144e-15 (only MedMind right: 2, only MediScan right: 57); prediction agreement 0.953.
Demo targets for MedMind: macro F1 >= 0.85 -> True; classes below recall 0.7: none; too small to judge (< 30 images): none.
Demo targets for MediScan: macro F1 >= 0.85 -> True; classes below recall 0.7: none; too small to judge (< 30 images): none.

### Internal clean - pixel twins removed

n = 1468 images; per class: {'glioma': 379, 'meningioma': 298, 'notumor': 391, 'pituitary': 400}

| metric | MedMind | MediScan |
|---|---|---|
| accuracy | 0.9244 | 0.9550 |
| balanced accuracy | 0.9217 | 0.9557 |
| accuracy 95% CI | 0.9108-0.9373 | 0.9441-0.9653 |
| macro precision | 0.9224 | 0.9544 |
| macro recall | 0.9217 | 0.9557 |
| **macro F1** | **0.9191** | **0.9525** |
| macro F1 95% CI | 0.9049-0.9326 | 0.9414-0.9629 |
| weighted F1 | 0.9227 | 0.9541 |
| ECE / Brier | 0.0621 / 0.1104 | 0.0217 / 0.0711 |
| model.predict p50 / p95 ms | 55.1 / 59.5 | 54.9 / 59.4 |
| end-to-end p50 / p95 ms | 56.3 / 60.8 | 56.1 / 60.7 |
| meets demo targets | True | True |

Per class (precision / recall / F1; support):

| class | MedMind | MediScan | recall diff (95% CI) |
|---|---|---|---|
| glioma | 0.965 / 0.789 / 0.868 (379) | 0.997 / 0.836 / 0.910 (379) | -0.047 (-0.071..-0.026) |
| meningioma | 0.849 / 0.903 / 0.875 (298) | 0.894 / 0.987 / 0.938 (298) | -0.084 (-0.115..-0.053) |
| notumor | 0.938 / 1.000 / 0.968 (391) | 0.944 / 1.000 / 0.971 (391) | +0.000 (+0.000..+0.000) |
| pituitary | 0.939 / 0.995 / 0.966 (400) | 0.983 / 1.000 / 0.991 (400) | -0.005 (-0.013..+0.000) |

Confusion matrices (rows = true, columns = predicted):

MedMind:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 299 | 47 | 24 | 9 |
| meningioma | 10 | 269 | 2 | 17 |
| notumor | 0 | 0 | 391 | 0 |
| pituitary | 1 | 1 | 0 | 398 |

MediScan:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 317 | 35 | 22 | 5 |
| meningioma | 1 | 294 | 1 | 2 |
| notumor | 0 | 0 | 391 | 0 |
| pituitary | 0 | 0 | 0 | 400 |

Paired: macro-F1 difference (MedMind - MediScan) = -0.0334 (95% CI -0.0432..-0.0235) -> MediScan higher (CI excludes 0); accuracy difference -0.0307; McNemar exact p = 6.821e-13 (only MedMind right: 1, only MediScan right: 46); prediction agreement 0.958.
Demo targets for MedMind: macro F1 >= 0.85 -> True; classes below recall 0.7: none; too small to judge (< 30 images): none.
Demo targets for MediScan: macro F1 >= 0.85 -> True; classes below recall 0.7: none; too small to judge (< 30 images): none.

### Internal clean - pixel, mirrored/rotated copies and augmented files removed

n = 407 images; per class: {'glioma': 269, 'meningioma': 25, 'notumor': 8, 'pituitary': 105}

| metric | MedMind | MediScan |
|---|---|---|
| accuracy | 0.8034 | 0.8477 |
| balanced accuracy | 0.8698 | 0.9152 |
| accuracy 95% CI | 0.7641-0.8403 | 0.8108-0.8796 |
| macro precision | 0.6116 | 0.6507 |
| macro recall | 0.8698 | 0.9152 |
| **macro F1** | **0.6532** | **0.7029** |
| macro F1 95% CI | 0.5867-0.7152 | 0.6352-0.7638 |
| weighted F1 | 0.8336 | 0.8715 |
| ECE / Brier | 0.0954 / 0.2584 | 0.0560 / 0.2272 |
| model.predict p50 / p95 ms | 55.1 / 59.9 | 55.0 / 60.3 |
| end-to-end p50 / p95 ms | 56.4 / 61.3 | 56.3 / 61.5 |
| meets demo targets | False | False |

Per class (precision / recall / F1; support):

| class | MedMind | MediScan | recall diff (95% CI) |
|---|---|---|---|
| glioma | 0.990 / 0.729 / 0.839 (269) | 1.000 / 0.781 / 0.877 (269) | -0.052 (-0.082..-0.026) |
| meningioma | 0.317 / 0.760 / 0.447 (25) | 0.407 / 0.880 / 0.557 (25) | -0.120 (-0.263..+0.000) |
| notumor | 0.235 / 1.000 / 0.381 (8) | 0.258 / 1.000 / 0.410 (8) | +0.000 (+0.000..+0.000) |
| pituitary | 0.904 / 0.990 / 0.945 (105) | 0.938 / 1.000 / 0.968 (105) | -0.010 (-0.031..+0.000) |

Confusion matrices (rows = true, columns = predicted):

MedMind:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 196 | 41 | 24 | 8 |
| meningioma | 1 | 19 | 2 | 3 |
| notumor | 0 | 0 | 8 | 0 |
| pituitary | 1 | 0 | 0 | 104 |

MediScan:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 210 | 32 | 22 | 5 |
| meningioma | 0 | 22 | 1 | 2 |
| notumor | 0 | 0 | 8 | 0 |
| pituitary | 0 | 0 | 0 | 105 |

Paired: macro-F1 difference (MedMind - MediScan) = -0.0497 (95% CI -0.0777..-0.0252) -> MediScan higher (CI excludes 0); accuracy difference -0.0442; McNemar exact p = 4.005e-05 (only MedMind right: 1, only MediScan right: 19); prediction agreement 0.914.
Demo targets for MedMind: macro F1 >= 0.85 -> False; classes below recall 0.7: none; too small to judge (< 30 images): ['meningioma', 'notumor'].
Demo targets for MediScan: macro F1 >= 0.85 -> False; classes below recall 0.7: none; too small to judge (< 30 images): ['meningioma', 'notumor'].

### Internal clean STRICT - also related (same-scan) images removed

n = 259 images; per class: {'glioma': 217, 'meningioma': 14, 'notumor': 0, 'pituitary': 28}

| metric | MedMind | MediScan |
|---|---|---|
| accuracy | 0.7066 | 0.7722 |
| balanced accuracy | 0.7615 | 0.8648 |
| accuracy 95% CI | 0.6486-0.7607 | 0.7220-0.8224 |
| macro precision | 0.6414 | 0.7092 |
| macro recall | 0.7615 | 0.8648 |
| **macro F1** | **0.6458** | **0.7293** |
| macro F1 95% CI | 0.5769-0.7114 | 0.6571-0.7948 |
| weighted F1 | 0.7799 | 0.8332 |
| ECE / Brier | 0.1136 / 0.3761 | 0.1041 / 0.3464 |
| model.predict p50 / p95 ms | 55.1 / 59.9 | 55.1 / 60.8 |
| end-to-end p50 / p95 ms | 56.3 / 61.2 | 56.4 / 62.0 |
| meets demo targets | False | False |

Per class (precision / recall / F1; support):

| class | MedMind | MediScan | recall diff (95% CI) |
|---|---|---|---|
| glioma | 0.987 / 0.677 / 0.803 (217) | 1.000 / 0.737 / 0.849 (217) | -0.060 (-0.095..-0.028) |
| meningioma | 0.188 / 0.643 / 0.290 (14) | 0.279 / 0.857 / 0.421 (14) | -0.214 (-0.462..+0.000) |
| notumor | 0.000 / 0.000 / 0.000 (0) | 0.000 / 0.000 / 0.000 (0) | - |
| pituitary | 0.750 / 0.964 / 0.844 (28) | 0.848 / 1.000 / 0.918 (28) | -0.036 (-0.115..+0.000) |

Confusion matrices (rows = true, columns = predicted):

MedMind:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 147 | 39 | 24 | 7 |
| meningioma | 1 | 9 | 2 | 2 |
| notumor | 0 | 0 | 0 | 0 |
| pituitary | 1 | 0 | 0 | 27 |

MediScan:

| | glioma | meningioma | notumor | pituitary |
|---|---|---|---|---|
| glioma | 160 | 31 | 22 | 4 |
| meningioma | 0 | 12 | 1 | 1 |
| notumor | 0 | 0 | 0 | 0 |
| pituitary | 0 | 0 | 0 | 28 |

Paired: macro-F1 difference (MedMind - MediScan) = -0.0835 (95% CI -0.1344..-0.0351) -> MediScan higher (CI excludes 0); accuracy difference -0.0656; McNemar exact p = 7.629e-05 (only MedMind right: 1, only MediScan right: 18); prediction agreement 0.869.
Demo targets for MedMind: macro F1 >= 0.85 -> False; classes below recall 0.7: ['glioma']; too small to judge (< 30 images): ['meningioma', 'notumor', 'pituitary'].
Demo targets for MediScan: macro F1 >= 0.85 -> False; classes below recall 0.7: none; too small to judge (< 30 images): ['meningioma', 'notumor', 'pituitary'].

## 7. Pre-registered selection rule - PROVISIONAL outcome (decision at gate G3)

- Eligibility: MedMind: eligible; MediScan: eligible
- Primary set: internal_clean_strict
- Provisional pick: MediScan (higher macro F1 (paired CI excludes 0))
- Result: **PROVISIONAL ONLY: no external set yet; the internal strict set lacks no-tumour images and favours MediScan (selected on Testing)**

## 8. Limits

- No patient identifiers exist for this dataset: patient-level independence is approximated (related-image exclusion), never proven.
- Latency was measured on this machine with single-image requests through the production wrapper after warm-up; it is comparative, not a deployment benchmark.
- These are measurements of two demo models on named image sets. They are not clinical validation.
