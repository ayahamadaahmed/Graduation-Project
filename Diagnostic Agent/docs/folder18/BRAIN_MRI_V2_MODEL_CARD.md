# MedMind Brain MRI V2 - model card

**Research / graduation-demo decision-support model. Not clinically validated. Not a diagnosis.**

| field | value |
|---|---|
| active file | `models/radiology/medmind_brain_mri_model_v2.keras` (the only Brain MRI artifact in the project after Folder 18 Part 5) |
| SHA-256 | registered in `models/radiology/MODEL_MANIFEST.json`; the wrapper refuses to load a file with any other hash |
| served as | `model_name = medmind-brain-mri-efficientnetb0-v2`; `model_version = medmind_brain_mri_model_v2.keras@sha256:<first 16 hex>` |
| architecture | EfficientNetB0 (ImageNet initialisation; 238-layer ImageNet graph including its second Rescaling layer) -> GAP -> BN -> Dense 256 relu -> Dropout 0.5 -> Dense 4 softmax; Keras model name `MedMind_BrainMRI_EfficientNetB0`; float32 |
| input | 224x224 RGB, raw 0-255; PIL NEAREST resize (the wrapper and the training cache use the same preprocessing) |
| classes (order) | glioma, meningioma, notumor, pituitary |
| training code | `training/brain_mri/v2/` (`prepare_dataset.py`, `train_brain_mri_v2.py`, `export_utils.py`, `export_v2.py`, notebook `medmind_brain_mri_training_v2.ipynb`) |
| data | the project's 7,201 Kaggle brain-MRI images, cleaned: exact and mirrored/rotated duplicates removed, augmented `aug` files removed, 91 label-conflicting images quarantined -> 3,657 unique images; related images grouped; stratified 70/15/15 split by group with 0 detected cross-split duplicates (manifest SHA-256 `d7a518c6...` on the reviewed copy) |
| training | phase 1 head only (Adam 1e-3), phase 2 fine-tuning from backbone layer 100 with BatchNorm frozen (Adam 1e-5); label smoothing 0.1; class weights; train-only augmentation; checkpoint on validation macro-F1; test split never used for selection |
| internal results (reported from the WSL run, after the export repair) | validation accuracy 90.00%, macro F1 89.33%; test accuracy 89.27%, macro F1 88.89%; all preliminary demo targets met |
| what these results are | development results on an internal split drawn from the same public collection; no patient identifiers exist, so independence is image-level, not patient-level |
| replaced models (archived outside the project) | MedMind V1 `medmind_brain_mri_model.keras`; original MediScan `best_brain_tumor_model.keras` - see the archive manifest under `D:\MedMind_Archive\Brain_MRI\` |
| known limits | public research images only; single collection; class performance not uniform; requires qualified clinical review |
