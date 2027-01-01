FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# A fixed number: Kubernetes can tell that a numbered user is not root.
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --home /app --no-create-home app

COPY requirements.lock ./
RUN pip install -r requirements.lock

FROM base AS dev
COPY requirements-dev.lock ./
RUN pip install -r requirements-dev.lock
COPY . .
USER app
CMD ["sh", "-c", "alembic upgrade head && python -m app.db.roles && python -m app.facts sync && python -m app.params load && uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --reload"]

FROM base AS prod
COPY app ./app
COPY params ./params
COPY notices ./notices
COPY golden ./golden
COPY alembic ./alembic
COPY alembic.ini ./
USER app
EXPOSE 8000
# When told to stop, take no new requests and give those under way as long as nginx waits for them.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--timeout-graceful-shutdown", "60"]
