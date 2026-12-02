# One image for everything written in Python: the pipeline, the dashboard
# and the tests. docker-compose.yml starts it with a different command for
# each of them.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PREFECT_HOME=/home/app/.prefect \
    PREFECT_SERVER_ANALYTICS_ENABLED=false

# psql is only needed by tests/run_tests.sh (the SQL tests).
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Run as an ordinary user, not root.
RUN useradd --create-home --uid 1000 app \
    && mkdir /app \
    && chown app:app /app
WORKDIR /app

# Dependencies first: Docker reuses this layer until requirements.txt changes,
# so editing the code does not reinstall everything.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app . .
USER app

# Prefect keeps its own small database and web page files here.
RUN mkdir -p /home/app/.prefect

EXPOSE 8501

# The default command starts the dashboard. Run from /app so that
# .streamlit/config.toml (the theme) is picked up.
CMD ["streamlit", "run", "dashboard/app.py", \
     "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
