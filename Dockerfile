FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY strata ./strata
COPY tests ./tests
EXPOSE 8002
CMD ["uvicorn", "strata.app:app", "--host", "0.0.0.0", "--port", "8002"]
