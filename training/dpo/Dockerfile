FROM python:3.12-slim AS jobs
WORKDIR /app
RUN pip install --no-cache-dir 'psycopg[binary]==3.2.9' 'PyMuPDF>=1.24,<2'
COPY fair_hire_extract ./fair_hire_extract
COPY scripts ./scripts
COPY training ./training
ENV PYTHONDONTWRITEBYTECODE=1
USER 10001:10001

FROM pytorch/pytorch:2.7.1-cuda12.8-cudnn9-runtime AS trainer
WORKDIR /app
COPY training/dpo/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 fairhire \
    && useradd --uid 10001 --gid 10001 --create-home fairhire \
    && mkdir /artifacts /models \
    && chown 10001:10001 /artifacts /models
COPY training ./training
ENV HF_HOME=/models PYTHONDONTWRITEBYTECODE=1
USER 10001:10001

FROM jobs AS converter
USER root
ADD https://codeload.github.com/ggml-org/llama.cpp/tar.gz/c22473b580807929fd9e3a3344a48e8cfbe6c88f /tmp/llama.cpp.tgz
RUN mkdir -p /opt/llama.cpp \
    && tar -xzf /tmp/llama.cpp.tgz --strip-components=1 -C /opt/llama.cpp \
    && rm /tmp/llama.cpp.tgz \
    && pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 \
    && pip install --no-cache-dir 'numpy==1.26.4' 'sentencepiece==0.2.0' 'protobuf==4.25.8' 'transformers==4.57.1'
USER 10001:10001
