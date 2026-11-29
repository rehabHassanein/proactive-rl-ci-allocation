FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY operator.py .

ENV DATA_DIR=/data
ENV GITLAB_API_URL=https://gitlab.com/api/v4

RUN mkdir -p /data

CMD ["kopf", "run", "--standalone", "operator.py"]
