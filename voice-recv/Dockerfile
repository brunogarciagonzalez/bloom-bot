FROM python:3.12-slim AS builder

# git: needed to install discord-ext-voice-recv from GitHub.
# build-essential: PyNaCl + scipy ship wheels for cp312-manylinux,
#   but keep build-essential available as a fallback for the rare
#   case where pip falls back to source.
RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt ./
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


FROM python:3.12-slim AS runtime

# libopus0 is required by discord.py at voice connection time. ffmpeg
# is not strictly needed (we resample with numpy/scipy, not subprocess
# ffmpeg), but kept for diagnostic flexibility — strip it later if image
# size matters.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libopus0 \
        ffmpeg \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local

WORKDIR /app
COPY voice_recv/ ./voice_recv/

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 9090

# Non-root for runtime. python:3.12-slim ships a system group called
# `voice` (standard /dev/snd group), so use --gid to add the user to
# the existing group instead of letting useradd try to create a
# same-named group and fail with exit 9.
RUN useradd --no-create-home --shell /sbin/nologin --uid 10001 --gid voice botuser
USER botuser

CMD ["python", "-m", "voice_recv"]
