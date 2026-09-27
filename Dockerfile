FROM python:3.12-slim

WORKDIR /app

# Install deps first so this layer stays cached across code-only changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Persistent data (DB + attachments) lives in /data, mounted as a volume by docker-compose.yml.
ENV DB_PATH=/data/bot.db
ENV ATTACHMENTS_DIR=/data/attachments

# Run as non-root UID/GID 1000; the host's ./data must be writable by it (see README, Docker section).
RUN groupadd --system --gid 1000 botuser \
    && useradd --system --uid 1000 --gid botuser --home-dir /app --no-create-home --shell /usr/sbin/nologin botuser \
    && mkdir -p /data/attachments \
    && chown -R botuser:botuser /app /data

USER botuser

# Web dashboard (served by the bot process itself).
EXPOSE 8080

CMD ["python", "bot.py"]
