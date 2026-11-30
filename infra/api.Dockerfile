FROM python:3.12-slim

WORKDIR /srv
COPY apps/api /srv
RUN pip install --no-cache-dir .

EXPOSE 8741
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8741"]
