FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY rct_portal ./rct_portal

ENV RCT_DATABASE_URL=sqlite:////app/data/portal.db
EXPOSE 8000
VOLUME ["/app/data"]

CMD ["python", "-m", "uvicorn", "rct_portal.main:app", "--host", "0.0.0.0", "--port", "8000"]
