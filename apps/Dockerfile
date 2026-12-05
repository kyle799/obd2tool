# App build image (ADR-0051): Flutter plus what its Linux desktop build needs. Nothing is installed on the host.
FROM ghcr.io/cirruslabs/flutter:3.44.0
RUN apt-get update && apt-get install -y --no-install-recommends clang cmake ninja-build pkg-config \
      libgtk-3-dev liblzma-dev libstdc++-12-dev && rm -rf /var/lib/apt/lists/*
RUN flutter config --no-analytics --enable-linux-desktop >/dev/null && flutter precache --linux >/dev/null
WORKDIR /work/apps/obd2tool_app
