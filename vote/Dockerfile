FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PYTHONUNBUFFERED=1 PORT=80
EXPOSE 80
USER nobody
# exec: gunicorn receives the stop signal directly
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:$PORT --workers 2 --worker-tmp-dir /dev/shm --access-logfile - app:app"]
