FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential python3-dev swig pkg-config \
    libpcsclite-dev pcscd libccid libusb-1.0-0 libudev-dev \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /var/run/pcscd

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5000

# pcscd ko background me bina auto-exit ke chalao
#CMD bash -c "rm -rf /var/run/pcscd/* && pcscd --foreground & sleep 3 && python app.py"
# Tumhare Dockerfile me CMD change karo:
CMD ["bash", "-c", "rm -rf /var/run/pcscd/* && mkdir -p /var/run/pcscd && service dbus start && pcscd --foreground --disable-polkit --apdu & sleep 3 && python app.py"]