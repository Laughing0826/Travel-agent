FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY start.sh .
RUN useradd --uid 10001 --create-home agent && mkdir /data && chown agent /data
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8000
# Starts as root only to take over the storage folder; the app itself runs as "agent".
ENTRYPOINT ["/srv/start.sh"]
# One process only: the fare monitor runs inside it.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
