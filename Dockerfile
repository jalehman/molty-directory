FROM python:3.12-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY src/ ./src/
COPY web/ ./web/
COPY data/ ./data/
COPY schema/ ./schema/

EXPOSE 8765

ENV PORT=8765
ENV PYTHONUNBUFFERED=1

CMD ["python", "src/app.py"]
