.PHONY: test eval eval-text eval-audio demo api install clean

test:
	python3 -m unittest discover -s tests -v

eval:
	python3 evals/run_evals.py

eval-text:
	python3 evals/run_evals.py --text-only

eval-audio:
	python3 evals/run_evals.py --audio-only

demo:
	python3 -m frontdesk.cli demo

api:
	python3 -m frontdesk.cli serve

install:
	uv pip install -r requirements.txt

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -f frontdesk.db frontdesk.db-wal frontdesk.db-shm
