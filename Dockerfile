FROM python:3.11-slim

ENV PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY pyproject.toml setup.cfg setup.py MANIFEST.in LICENSE NOTICE README.md ./
COPY src ./src

RUN pip install --no-cache-dir --no-deps .

WORKDIR /work
ENTRYPOINT ["receipt"]
CMD ["--help"]
