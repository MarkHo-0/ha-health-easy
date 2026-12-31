FROM ghcr.io/home-assistant/base:3.24

RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py schema.sql event.py ha_status_listener.py ./
COPY ble_devices.py ble_service.py ./
COPY devices ./devices
COPY templates ./templates
COPY static ./static
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
