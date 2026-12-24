# Online demo image: the web app plus the finished results for the built-in dataset.
#
# The "results" stage starts a temporary PostgreSQL 18, downloads the UCI file (checked by
# SHA-256) and runs the same pipeline as on a PC. Only the saved results are copied into the
# final image, so the running app needs no database, no disk and no data in Git.

FROM python:3.13-slim-trixie AS base
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pyproject.toml README.md ./
COPY src src
COPY config config
COPY datasets datasets
COPY migrations migrations
RUN pip install --no-cache-dir --no-deps -e .

FROM postgres:18-trixie AS results
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libffi8 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Same Debian release, so the Python installation of the base stage runs here unchanged.
COPY --from=base /usr/local /usr/local
COPY --from=base /app /app
WORKDIR /app
RUN ldconfig
# This database exists only while the image is built and is reachable only through 127.0.0.1.
RUN set -eu; \
    export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5432 POSTGRES_DB=cri POSTGRES_USER=cri POSTGRES_PASSWORD=build-only; \
    install -d -o postgres -g postgres /tmp/pg; \
    gosu postgres initdb -D /tmp/pg -U cri --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null; \
    gosu postgres pg_ctl -D /tmp/pg -w -o "-c listen_addresses=127.0.0.1" start; \
    gosu postgres createdb -U cri cri; \
    python -m cri init-db; \
    python -m cri fetch; \
    python -m cri phase1; \
    python -m cri phase2; \
    python -m cri phase3; \
    gosu postgres pg_ctl -D /tmp/pg -w stop; \
    rm -rf /tmp/pg

FROM base AS app
RUN useradd --system --no-create-home cri && mkdir -p logs data && chown cri logs data
COPY web/dist web/dist
# The app runs as an ordinary user, so the results must belong to it.
COPY --from=results --chown=cri /app/artefacts artefacts
USER cri
ENV CRI_READ_ONLY=1 CRI_PUBLIC_DEMO=1 PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
# The host sets PORT. This copy is view-only and holds only the public UCI data, so it is open to
# everyone. To ask for a password, set CRI_PUBLIC_DEMO=0 and CRI_APP_PASSWORD on the host.
CMD ["sh", "-c", "exec python -m cri serve --host 0.0.0.0 --port \"$PORT\""]
