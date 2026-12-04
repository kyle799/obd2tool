# Dev/run image: dependencies only. The source is mounted at /work (see Makefile), so nothing is
# installed on the host (ADR-0001).
FROM python:3.13.13-slim
RUN pip install --no-cache-dir pyserial==3.5 pytest==8.3.5
# gcc: tests compile the generated C tables and compare them with the Python decoder (ADR-0027).
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
ENV PYTHONPATH=/work/src PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
