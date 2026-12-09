FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml requirements.txt alembic.ini ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic ./alembic
COPY app ./app
COPY tests ./tests

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
