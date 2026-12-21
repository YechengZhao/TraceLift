FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TRACELIFT_DATA=/srv/data
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home trace && mkdir data && chown trace:trace data
COPY app ./app
COPY examples ./examples
USER trace
EXPOSE 8018
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8018", "--workers", "1"]
