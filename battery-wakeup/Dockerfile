FROM python:3.13-alpine
RUN pip install --no-cache-dir 'Pillow>=11,<14'
WORKDIR /app
COPY wake_protocol.py server.py alarm_receiver.py ./
CMD ["python", "-u", "/app/server.py"]
