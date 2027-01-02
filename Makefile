PY ?= python

.PHONY: architecture demo server install test test-legacy figures cover pitch video clean engine help

help:
	@echo "TradeFlow AI — offline make targets"
	@echo "  make demo         print the Core v3 simulated buyer decision"
	@echo "  make architecture check module boundaries and dependency cycles"
	@echo "  make install   install dependencies"
	@echo "  make test      check architecture and run the full pytest suite"
	@echo "  make engine    run the legacy 5-round demo"
	@echo "  make figures   generate 5 demo figures + bench.json"
	@echo "  make cover     generate 1280x720 submission cover"
	@echo "  make pitch     build 10-slide pitch.pptx"
	@echo "  make video     render demo_video.mp4 (no GPU required)"
	@echo "  make server    start FastAPI on :8000"
	@echo "  make clean     remove temporary video and slide previews"

install:
	$(PY) -m pip install -r requirements.txt
	$(PY) -m pip install fastapi httpx imageio imageio-ffmpeg

test: architecture
	$(PY) -m pytest tests -q

# 保留舊的逐檔執行方式，供只改動單一模組時快速回饋。
test-legacy:
	$(PY) tests/test_engine.py
	$(PY) tests/test_evolus.py
	$(PY) tests/test_benchmark.py
	$(PY) tests/test_api.py

architecture:
	$(PY) -S scripts/check_architecture.py

demo:
	@$(PY) -S -m src.pilot demo

engine:
	PYTHONUTF8=1 $(PY) -m src.cli

figures:
	PYTHONUTF8=1 $(PY) -m src.cli --figures

cover:
	PDF_CHARSET=utf-8 $(PY) scripts/make_cover.py

pitch:
	PDF_CHARSET=utf-8 $(PY) scripts/make_pitch.py

video:
	PDF_CHARSET=utf-8 $(PY) scripts/make_demo_video.py

server:
	uvicorn src.app.main:app --host 0.0.0.0 --port $${PORT:-8000}

clean:
	rm -rf results/_frames results/pitch_preview
