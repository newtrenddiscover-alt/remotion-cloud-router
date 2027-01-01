# Image for the Runpod Hub worker. The pod route (router.py, template) does not need it: it starts from node:22-bookworm.
FROM node:22-bookworm
ENV DEBIAN_FRONTEND=noninteractive NVIDIA_DRIVER_CAPABILITIES=all PYTHONUNBUFFERED=1
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git ffmpeg fontconfig fonts-liberation fonts-noto-color-emoji python3-pip \
      libnss3 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 \
      libasound2 libpango-1.0-0 libcairo2 libegl1 libgl1 libgles2 libvulkan1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages "runpod>=1.7,<2"
WORKDIR /app
COPY pod ./pod
COPY example ./example
COPY handler.py ./
CMD ["python3", "-u", "handler.py"]
