# Dependencies (Folder 19)

The Diagnostic Agent runs in the conda environment **`medmind-diagnostics311`** (Python 3.11). The release machine writes the exact versions accepted for the release to `ENVIRONMENT_LOCK.txt`, next to this file. That lock file is the authority. The table below explains what each package is for.

## Runtime

| package | used for | version noted in the audit (environment2.yml) |
| --- | --- | --- |
| fastapi (+ starlette) | the API | 0.142.2 |
| pydantic | request/response models | 2.13.5 |
| python-multipart | multipart uploads | from the environment |
| uvicorn | serving the API | from the environment |
| openai | pathology vision (Responses API: `store`, `text.format` json_schema, `timeout`, `max_retries`) | 3.24.0 |
| pillow | upload validation, image loading | 12.3.0 |
| numpy | image arrays | from the environment |
| tensorflow (+ keras) | the three radiology models | 2.20.0 |

No new runtime package was added in Folder 19.

## Tests

`requirements-test.txt` (project root):

- `pytest`
- `httpx==0.29.0`. FastAPI's TestClient needs it. This version was verified on Windows during P1 acceptance.

```powershell
conda activate medmind-diagnostics311
python -m pip install -r requirements-test.txt
python -m pip check
```

## Optional tools

- **`scripts/real_provider_benchmark.py`** needs `OPENAI_API_KEY` and `OPENAI_VISION_MODEL`. It needs no other package.
- **`scripts/regenerate_sample_contracts.py --radiology`** needs TensorFlow and the model files.
