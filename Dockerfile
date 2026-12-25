FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN groupadd --system app && useradd --system --gid app app
WORKDIR /app
COPY pyproject.toml README.md ./
COPY mcp_warehouse/ ./mcp_warehouse/
RUN mkdir -p /app/artifacts && chown -R app:app /app
USER app
ENTRYPOINT ["python", "-m", "mcp_warehouse.server"]
CMD ["--db", "/app/demo.db", "--init-demo"]
