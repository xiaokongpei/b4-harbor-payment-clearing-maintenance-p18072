FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /workspace

RUN mkdir -p /logs/verifier /logs/agent /workspace/data

COPY requirements.txt /workspace/requirements.txt
RUN pip install --no-cache-dir -r /workspace/requirements.txt

COPY app /workspace/app
COPY tests_baseline /workspace/tests_baseline

ENV PYTHONPATH=/workspace

CMD ["python3", "-m", "pytest", "-v", "tests_baseline/test_clearing_v1_baseline.py"]
