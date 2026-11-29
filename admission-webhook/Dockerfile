FROM python:3.11-slim

WORKDIR /app

# Copy application files
COPY server.py .
COPY data_service.py .
COPY heuristic.py .
COPY rl.py .
COPY requirements.txt .

# Install dependencies with longer timeout for large packages
RUN pip install --no-cache-dir --timeout=600 -r requirements.txt

# Create directory for TLS certs (will be mounted as volume)
RUN mkdir -p /etc/webhook/certs

# Create directory for data (will be mounted from Phase 1.2 operator)
RUN mkdir -p /data

# Run as non-root user
RUN useradd -m -u 1000 webhook && chown -R webhook:webhook /app
USER webhook

# Expose HTTPS port
EXPOSE 8443

# Run webhook server
CMD ["python", "-u", "server.py"]
