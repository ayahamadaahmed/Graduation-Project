# Brain MRI - independent external evaluation: MediScan vs MedMind V1 vs MedMind V2

Generated 2026-12-22 13:51:10. **Demo test results - not clinical validation.** Targets are preliminary graduation-demo targets.

## Artifacts

| | MediScan | MedMindV1 | MedMindV2 |
|---|---|---|---|
| SHA-256 | `d49123f8c7781cf1...` | `8dd0ab2ce5c8c156...` | `5ae9022d3c6945fa...` |
| model name | EfficientNetB0_BrainTumor | MedMind_BrainMRI_EfficientNetB0 | MedMind_BrainMRI_EfficientNetB0 |
| architecture vs notebook | match | match | match |
| ImageNet backbone (238 layers, 2 Rescaling) | ok | ok | ok |
| class order | verified | verified | verified |
| zero-input softmax sums to 1 | True | True | True |

Unchanged after the run: {'MediScan': True, 'MedMindV1': True, 'MedMindV2': True}

## External set audit

- 5941 images; decisions {'transform_duplicate_of_reference': 1570, 'byte_identical_to_reference': 3315, 'related_to_reference': 524, 'kept': 525, 'pixel_identical_to_reference': 7}
- kept (new to every candidate): 525 {'glioma': 223, 'meningioma': 109, 'notumor': 80, 'pituitary': 113}

## External set - images new to every candidate (PRIMARY)

525 images

| metric | MediScan | MedMindV1 | MedMindV2 |
|---|---|---|---|
| accuracy | 0.8914 | 0.8229 | 0.8838 |
| accuracy 95% CI | 0.8667-0.9181 | 0.7905-0.8552 | 0.8571-0.9124 |
| balanced accuracy | 0.9032 | 0.8402 | 0.8917 |
| macro precision | 0.8844 | 0.8592 | 0.8854 |
| macro recall | 0.9032 | 0.8402 | 0.8917 |
| **macro F1** | **0.8855** | **0.8246** | **0.8823** |
| macro F1 95% CI | 0.8571-0.9136 | 0.7907-0.8561 | 0.8538-0.9100 |
| ECE | 0.0480 | 0.0517 | 0.0812 |
| model p50 / p95 ms | 450.5 / 505.1 | 449.8 / 501.8 | 415.9 / 500.1 |
| end-to-end p50 / p95 ms | 452.2 / 511.2 | 452.4 / 509.8 | 421.2 / 504.3 |
| meets demo targets | True | False | True |

Per class - precision / recall / F1 (support):

| class | MediScan | MedMindV1 | MedMindV2 |
|---|---|---|---|
| glioma | 0.980 / 0.861 / 0.916 (223) | 0.978 / 0.785 / 0.871 (223) | 0.929 / 0.883 / 0.906 (223) |
| meningioma | 0.762 / 1.000 / 0.865 (109) | 0.580 / 1.000 / 0.734 (109) | 0.744 / 0.908 / 0.818 (109) |
| notumor | 0.806 / 0.938 / 0.867 (80) | 0.880 / 0.912 / 0.896 (80) | 0.868 / 0.988 / 0.924 (80) |
| pituitary | 0.989 / 0.814 / 0.893 (113) | 1.000 / 0.664 / 0.798 (113) | 1.000 / 0.788 / 0.881 (113) |

Confusion matrices (rows true, columns predicted; glioma, meningioma, notumor, pituitary):

- MediScan: [[192, 21, 10, 0], [0, 109, 0, 0], [3, 1, 75, 1], [1, 12, 8, 92]]
- MedMindV1: [[175, 41, 7, 0], [0, 109, 0, 0], [3, 4, 73, 0], [1, 34, 3, 75]]
- MedMindV2: [[197, 20, 6, 0], [8, 99, 2, 0], [1, 0, 79, 0], [6, 14, 4, 89]]

| pair | macro-F1 difference (95% CI) | verdict | McNemar p (Holm) | agreement |
|---|---|---|---|---|
| MediScan - MedMindV1 | +0.0609 (+0.0341..+0.0891) | MediScan higher (CI excludes 0) | 6.095e-06 | 0.865 |
| MediScan - MedMindV2 | +0.0032 (-0.0280..+0.0330) | no clear difference (CI includes 0) | 0.708 | 0.861 |
| MedMindV1 - MedMindV2 | -0.0577 (-0.0899..-0.0254) | MedMindV2 higher (CI excludes 0) | 0.0004154 | 0.851 |

## V2 internal test split (550) - CONTEXT ONLY: unfair to V1/MediScan, which trained on most of these images

550 images

| metric | MediScan | MedMindV1 | MedMindV2 |
|---|---|---|---|
| accuracy | 0.9782 | 0.9636 | 0.8909 |
| accuracy 95% CI | 0.9655-0.9891 | 0.9473-0.9782 | 0.8636-0.9164 |
| balanced accuracy | 0.9861 | 0.9683 | 0.8931 |
| macro precision | 0.9723 | 0.9591 | 0.8870 |
| macro recall | 0.9861 | 0.9683 | 0.8931 |
| **macro F1** | **0.9786** | **0.9635** | **0.8868** |
| macro F1 95% CI | 0.9657-0.9893 | 0.9457-0.9783 | 0.8571-0.9145 |
| ECE | 0.0297 | 0.0783 | 0.0511 |
| model p50 / p95 ms | 476.2 / 504.4 | 477.7 / 499.9 | 475.4 / 500.7 |
| end-to-end p50 / p95 ms | 482.3 / 512.3 | 483.2 / 508.8 | 481.9 / 507.8 |
| meets demo targets | True | True | True |

Per class - precision / recall / F1 (support):

| class | MediScan | MedMindV1 | MedMindV2 |
|---|---|---|---|
| glioma | 1.000 / 0.944 / 0.971 (216) | 0.976 / 0.935 / 0.955 (216) | 0.932 / 0.889 / 0.910 (216) |
| meningioma | 0.930 / 1.000 / 0.964 (120) | 0.943 / 0.967 / 0.955 (120) | 0.871 / 0.733 / 0.796 (120) |
| notumor | 0.959 / 1.000 / 0.979 (70) | 0.944 / 0.971 / 0.958 (70) | 0.893 / 0.957 / 0.924 (70) |
| pituitary | 1.000 / 1.000 / 1.000 (144) | 0.973 / 1.000 / 0.986 (144) | 0.851 / 0.993 / 0.917 (144) |

Confusion matrices (rows true, columns predicted; glioma, meningioma, notumor, pituitary):

- MediScan: [[204, 9, 3, 0], [0, 120, 0, 0], [0, 0, 70, 0], [0, 0, 0, 144]]
- MedMindV1: [[202, 7, 4, 3], [4, 116, 0, 0], [1, 0, 68, 1], [0, 0, 0, 144]]
- MedMindV2: [[192, 12, 3, 9], [12, 88, 5, 15], [2, 0, 67, 1], [0, 1, 0, 143]]

| pair | macro-F1 difference (95% CI) | verdict | McNemar p (Holm) | agreement |
|---|---|---|---|---|
| MediScan - MedMindV1 | +0.0151 (+0.0054..+0.0272) | MediScan higher (CI excludes 0) | 0.007812 | 0.976 |
| MediScan - MedMindV2 | +0.0918 (+0.0655..+0.1198) | MediScan higher (CI excludes 0) | 3.302e-11 | 0.893 |
| MedMindV1 - MedMindV2 | +0.0767 (+0.0515..+0.1041) | MedMindV1 higher (CI excludes 0) | 8.42e-09 | 0.904 |

## Pre-registered selection rule - PROVISIONAL outcome (decision at gate G3)

- Eligibility: MediScan: eligible; MedMindV1: eligible; MedMindV2: eligible
- Provenance evidence: {'MedMindV1': {'source': 'Part 2 reproduction', 'verdict': 'REPRODUCED exactly', 'same_file': True}, 'MediScan': {'source': 'Part 2 reproduction', 'verdict': 'REPRODUCED within 0.5 points', 'same_file': True}, 'MedMindV2': {'source': 'CPU parity check', 'verdict': 'PASSED', 'same_file': True}}; missing for: none (supply --part2-state and --v2-parity before the G3 decision)
- Highest macro F1: MediScan; statistically tied with it: ['MediScan', 'MedMindV2']
- Tie-break: never model-selected on test data > higher worst-class recall > lower p95 latency
- Provisional pick: **MedMindV2**
- Result: **pick meets the demo targets on the external set; no retraining indicated**

## Limits

- No patient identifiers: independence from the training data is established by image matching (identical, mirrored/rotated, related), not by patient records.
- One external collection is one population and acquisition setting; it does not establish generalisation.
- These are measurements of demo models on named image sets; they are not clinical validation.
