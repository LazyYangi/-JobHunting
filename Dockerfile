FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 app

COPY --chown=app:app . .
RUN mkdir -p /app/.panel && chown app:app /app/.panel

USER app
EXPOSE 8765
CMD ["python", "panel.py"]
