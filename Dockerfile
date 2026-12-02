# Dev/run image: dependencies only. The source is mounted at /work (see Makefile), so nothing is
# installed on the host (ADR-0001).
FROM python:3.13.13-slim
RUN pip install --no-cache-dir pyserial==3.5 pytest==8.3.5
ENV PYTHONPATH=/work/src PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
