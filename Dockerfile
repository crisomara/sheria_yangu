FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# The API runs as an unprivileged user, not root.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app

WORKDIR /app

COPY requirements.txt .
# The API never imports Streamlit (only the demo does), so the image leaves it
# and its dependencies out.
RUN grep -v '^streamlit==' requirements.txt > /tmp/requirements-api.txt \
    && pip install --no-cache-dir -r /tmp/requirements-api.txt \
    && rm /tmp/requirements-api.txt

COPY config.py .
COPY main.py .
COPY agents/ agents/
COPY knowledge/ knowledge/
COPY mcp_tools/ mcp_tools/
COPY utils/ utils/

# GOOGLE_API_KEY (or OPENAI_API_KEY / OPENROUTER_API_KEY) is supplied at run time via
# -e / --env-file, never baked into the image. See .env.example for the full list.
#
# Behind a reverse proxy, also pass FORWARDED_ALLOW_IPS with the proxy's address so
# uvicorn reads the client address from X-Forwarded-For. Without it the rate limit
# counts every visitor as the proxy. See "Rate limiting" in the README.

USER app

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
