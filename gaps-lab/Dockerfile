FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202
ENV NG_CLI_ANALYTICS=false NG_BUILD_MAX_WORKERS=2 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 PATH="/opt/venv/bin:$PATH" LANG=C.UTF-8 TZ=Europe/Paris
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium ca-certificates fonts-liberation python3 python3-venv tzdata \
    && rm -rf /var/lib/apt/lists/* && python3 -m venv /opt/venv
WORKDIR /opt/lab
COPY backend/requirements.txt backend/
COPY gaps-lab/requirements.txt gaps-lab/
RUN python -m pip install --no-cache-dir -r backend/requirements.txt -r gaps-lab/requirements.txt && python -m pip check
COPY --chown=node:node frontend/package*.json frontend/
RUN chown node:node frontend
USER node
RUN cd frontend && npm_config_allow_remote=root npm ci --ignore-scripts --no-audit --no-fund
COPY --chown=node:node frontend/ frontend/
COPY backend/ backend/
COPY gaps-lab/ gaps-lab/
USER root
RUN sed -i 's/\r$//' gaps-lab/chrome.sh && chmod 755 gaps-lab/chrome.sh
USER node
RUN --network=none cd frontend && npm run build && rm -rf .angular && test -s dist/gaps-2/index.html
ENV HOME=/tmp/lab-home CHROME_BIN=/opt/lab/gaps-lab/chrome.sh \
    PYTHONPATH=/tmp/work/backend:/tmp/work/backend/tests COVERAGE_FILE=/tmp/lab.coverage
ENTRYPOINT ["python","-I","/opt/lab/gaps-lab/launch.py"]
CMD ["all"]
