FROM python:3.12-slim
WORKDIR /app
ARG FAIR_HIRE_RETRIEVAL=bm25
RUN pip install --no-cache-dir 'PyMuPDF>=1.24,<2'
RUN if [ "$FAIR_HIRE_RETRIEVAL" = nomic ]; then pip install --no-cache-dir fastembed==0.9.1; fi && mkdir -p /models && chown 10001:10001 /models
COPY --chown=10001:10001 fair_hire_extract ./fair_hire_extract
USER 10001:10001
EXPOSE 8090
CMD ["python", "-m", "fair_hire_extract.analyzer"]
