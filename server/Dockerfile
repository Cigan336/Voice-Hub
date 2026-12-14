FROM rust:1-slim-bookworm AS tinyasr-builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    ca-certificates \
    gzip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone --depth 1 https://github.com/dkaraush/tinyasr.git tinyasr \
    && cd tinyasr \
    && cargo rustc --release --features c-api --lib --crate-type cdylib \
    && mkdir -p /out/models \
    && cp target/release/libtinyasr.so /out/libtinyasr.so \
    && gzip -dc models/en-ru-uk.tzf.gz > /out/models/en-ru-uk.tzf \
    && gzip -dc models/silero_vad.onnx.gz > /out/models/silero_vad.onnx

FROM python:3.12-slim-bookworm AS transcribe-builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    ca-certificates \
    cmake \
    g++ \
    make \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone --depth 1 https://github.com/handy-computer/transcribe.cpp.git transcribe.cpp \
    && cmake -S transcribe.cpp -B transcribe.cpp/build -DCMAKE_BUILD_TYPE=Release -DTRANSCRIBE_BUILD_SHARED=ON \
    && cmake --build transcribe.cpp/build --target transcribe -j"$(nproc)" \
    && mkdir -p /out/lib /out/python \
    && find transcribe.cpp/build \( -type f -o -type l \) -name '*.so*' -exec cp -P {} /out/lib/ \; \
    && cp -r transcribe.cpp/bindings/python/src/transcribe_cpp /out/python/transcribe_cpp

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/transcribe/python \
    LD_LIBRARY_PATH=/opt/transcribe/lib \
    TRANSCRIBE_LIBRARY=/opt/transcribe/lib/libtranscribe.so

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ffmpeg \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=tinyasr-builder /out/libtinyasr.so /opt/tinyasr/libtinyasr.so
COPY --from=tinyasr-builder /out/models /opt/tinyasr/models
COPY --from=transcribe-builder /out/lib /opt/transcribe/lib
COPY --from=transcribe-builder /out/python /opt/transcribe/python

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8320

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8320"]
