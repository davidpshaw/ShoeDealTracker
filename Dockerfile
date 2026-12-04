FROM python:3.12-slim

# Set to "true" to include Playwright + Chromium for sources that need JavaScript rendering (~400 MB larger).
ARG INSTALL_PLAYWRIGHT=false

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATABASE_URL=sqlite:////data/shoes.db

WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY app ./app
RUN pip install -c constraints.txt . \
 && if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libatomic1 \
      && pip install -c constraints.txt "playwright>=1.45" && playwright install --with-deps chromium \
      && rm -rf /var/lib/apt/lists/*; \
    fi

VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
