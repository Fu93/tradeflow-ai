# Contributing

## Negotiation lab

Use Python 3.12 from the repository root. No packages, credentials or GPU are needed to rebuild the lab. Edit [the template](research/lab.html) or [the scenario compiler](research/lab.py), then run `python -m research.lab` and commit the regenerated [HTML](docs/demo/negotiation.html). Use `python -S -m research.lab --check` to check for drift.

For a focused regression run after installing the development dependencies and Chromium, use `python -m pytest -q tests/test_negotiation_lab.py tests/test_pilot38.py`. Keep synthetic examples, historical evaluation and live procurement evidence separate.

## Development setup

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest tests -q
python -m src.app.main          # http://localhost:8000
```

`TRADEFLOW_SOLVER_BACKEND` selects NumPy (`numpy`, the default) or a CuPy/ROCm request (`cupy`, `rocm`, `auto`). CuPy falls back to NumPy when it is not installed. `scripts/benchmark_amd_gpu.py` records whether an AMD GPU was actually visible.

`VLLM_API_KEY` and the Evolus keys are optional. Values left as `__FILL_ME__` are ignored, so a copied `.env.example` does not call out.

## Install only the tools you need

The web image and offline quote review use `python -m pip install --require-hashes -r requirements.lock`. Regenerate this lock on Python 3.12 with `pip-compile --generate-hashes --output-file=requirements.lock requirements-runtime.txt`. Run `python -m pip_audit --requirement requirements.lock --disable-pip --strict` to check the locked runtime.

For local charts and `python -m src.cli`, install `requirements.txt`. The development install includes those tools too. Matplotlib pulls in Pillow for local plotting. The development lock includes Pillow 13.0.0, which has an [open advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). Keep that environment separate from the web service and use only trusted inputs until a fixed release is available.
