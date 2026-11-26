FROM python:3.12-slim-bookworm AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends g++ \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY engine/engine.cpp engine/engine.cpp
RUN g++ -O3 -std=c++17 -shared -fPIC engine/engine.cpp -o engine/libsnake.so

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PORT=8000 \
    HOST=0.0.0.0 \
    SNAKE_THINK_MS=220
COPY --from=build /app/engine/libsnake.so engine/libsnake.so
COPY bot.py fallback.py server.py ./
COPY params.json ./
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"
CMD ["python", "-u", "server.py"]
