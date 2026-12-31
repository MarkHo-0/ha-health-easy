FROM ghcr.io/home-assistant/base:3.24

RUN apk add --no-cache bluez python3 py3-pip \
    && python3 -m venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py schema.sql ./
COPY devices ./devices
COPY templates ./templates
COPY static ./static
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
