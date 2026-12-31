# Image recognition card (2026-12-26)

**Question it answers:** which examination is this image: brain MRI, chest X-ray, kidney CT, laboratory report, or none of them. It is not a diagnosis, and its scores are not
medical evidence.

**How:** EfficientNet-Lite0 (Google, ImageNet weights, Apache-2.0, unchanged) describes the image; one linear layer trained for this question decides. It runs on this
computer. It shares nothing with the three frozen diagnostic models, and does not read, run or change them. File: `models/recognition/exam_recognizer.npz` (6.9 MB), registered by hash in
`RECOGNIZER_MANIFEST.json`; a changed or missing file turns recognition off (503) and leaves the analysis endpoints working.

**Answers:** `recognized` (one type, clearly), `uncertain` (the patient is asked), `unsupported` (no model reads it). A sheet of paper that does not look like a laboratory report is
always `uncertain`, never sent anywhere without the patient's answer.

## Measured on labelled images it was not trained on

Public research images and synthetic papers; 3,310 images, each also as a simulated phone photo (tilt, crop, light, blur, compression). Shipped file, code and rules.

| images | n | read as the right type | asked | refused | sent to a wrong model |
|---|---|---|---|---|---|
| brain MRI | 1,171 | 98.3% (phone 92.7%) | 1.5% (6.8%) | 0.3% (0.5%) | 0 |
| chest X-ray, front view | 744 | 98.9% (97.7%) | 1.1% (2.3%) | 0 | 0 |
| kidney CT | 421 | 100% (98.3%) | 0 (1.7%) | 0 | 0 |
| lab report, real layouts | 18 | 15 (14) | 3 (4) | 0 | 0 |
| lab report, photographed paper | 8 | 0 (0) | 7 (8) | 1 (0) | 0 |
| receipts and invoices | 90 | | 100% (92%) | 0 | 0 (7) |
| other synthetic tables and letters | 212 | | 90% (90%) | 0 | 21 (22) |
| photos and other scans | 463 | | 0.2% (0.2%) | 99.8% | 0 |

"Sent to a wrong model" for the papers means: read by the laboratory pipeline, which then finds no results.

Without near-duplicates of training images (public sets repeat some): brain 98.5% of 1,096, chest 98.9% of 711, kidney 100% of 350; none sent to a wrong model.

"Photos and other scans": everyday photos, chest and head CT, knee, hand and elbow X-rays, dental X-rays, side-view chest X-rays, spine MRI, ultrasound.

## Limits

- The share of real laboratory layouts is small (18 images, 4 designs), and the rule for them was chosen while looking at these images, so 15 of 18 is optimistic. An unfamiliar
  layout or a photo of paper usually leads to one question.
- A table that is not a lab report (price list, timetable) is taken for one about 1 time in 10.
- A kind of image that it has never seen can still be accepted when it resembles a supported one. Measured by leaving a kind out of the training: spine MRI and ultrasound 0%, everyday
  photos 0.3%, bone X-ray 0.5%, chest CT 3.6%, dental X-ray 6%, but side-view chest X-ray 40% and head CT 41% (taken for a chest X-ray or a brain MRI). The shipped version was trained
  with all of these and accepted none of the test images. A lookalike that nobody thought of is the main remaining risk, so a doctor's review stays necessary.
- A CT of the abdomen that does not show the kidneys was not tested. The kidney images come from one public collection.
- Phone photos were simulated, except for the 8 photographed reports.

## Training data (none of it is in this package)

Public GitHub copies of: Kaggle brain tumour MRI and Alzheimer MRI, CT kidney (nazmul0087), chest X-ray (Kermany), covid-chestxray-dataset (ieee8023) and COVID-19 X-rays, SARS-CoV-2 and lung
cancer CT, head CT, knee X-ray, MURA hand and elbow, dental panoramas, lumbar MRI, breast ultrasound, ImageNet sample photos, SROIE receipts, an invoice set; and synthetic lab reports and papers.
Splits: chest patients and blocks of neighbouring CT slices were never shared between training and test. Some of these sets state no licence: research use only.
