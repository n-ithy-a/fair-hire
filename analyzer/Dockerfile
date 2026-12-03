FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir 'PyMuPDF>=1.24,<2'
COPY --chown=10001:10001 fair_hire_extract ./fair_hire_extract
USER 10001:10001
EXPOSE 8090
CMD ["python", "-m", "fair_hire_extract.analyzer"]
