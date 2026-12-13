# BillWakeel backend (SCRUM-47). Build from the repository root:
#   docker build -t billwakeel-backend .
#   docker run -p 8000:8000 --env-file .env billwakeel-backend
# The frontend is a static site built separately (see docs/deployment.md).
FROM python:3.12-slim

ENV HF_HOME=/opt/hf \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# CPU-only torch keeps the image small; sentence-transformers needs it.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

# Download the embedding model now, so the first request does not. HF_HOME is a
# shared folder, because the app runs as a different user from the build.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" \
    && chmod -R a+rX /opt/hf

COPY backend backend
COPY prompts prompts
COPY data/tariffs data/tariffs
COPY data/routing data/routing

# History lives in a SQLite file and uploads are short-lived. Set DATABASE_PATH
# to a file on a mounted volume (for example /var/lib/billwakeel/billwakeel.db)
# if history must survive a redeploy; see docs/deployment.md.
RUN mkdir -p data/uploads /var/lib/billwakeel && useradd --create-home app \
    && chown -R app /app /var/lib/billwakeel
USER app

WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.getenv('PORT','8000'))"
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
