# Build from the repository root (compose.yaml does this).
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY examples/django_shop ./shop_example
RUN pip install --no-cache-dir -r shop_example/requirements.txt -r shop_example/requirements-opensearch.txt
WORKDIR /app/shop_example
ENV DJANGO_SETTINGS_MODULE=project.settings SHOP_DB=/data/shop.sqlite3
CMD ["sh", "-c", "mkdir -p /data && python manage.py migrate --noinput && python manage.py seed_catalog && if [ \"$SHOP_BACKEND\" = opensearch ]; then python manage.py index_opensearch; fi && uvicorn project.asgi:application --host 0.0.0.0 --port 8000"]
