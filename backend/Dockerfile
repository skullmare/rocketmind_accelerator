# syntax=docker/dockerfile:1
# ---------------------------------------------------------------------------
# Backend R-Accelerator.
# Многостадийная сборка: зависимости ставятся в отдельном слое и кэшируются,
# итоговый образ не содержит компиляторов и заголовочных файлов.
# ---------------------------------------------------------------------------

FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# gcc нужен для сборки нескольких колёс (argon2-cffi, asyncpg) на slim-образе.
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc python3-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY pyproject.toml ./
COPY app ./app

RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install .


FROM python:3.11-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# Библиотеки времени выполнения:
#   libmagic  — определение типа файла по содержимому;
#   pango/cairo/gdk-pixbuf — рендеринг PDF через WeasyPrint;
#   fonts-dejavu — шрифты с кириллицей для PDF.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libmagic1 \
        libpango-1.0-0 libpangoft2-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 \
        libffi8 shared-mime-info \
        fonts-dejavu-core \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY pyproject.toml ./

# Приложение работает от непривилегированного пользователя.
RUN useradd --create-home --uid 10001 raccel && chown -R raccel:raccel /app
USER raccel

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
