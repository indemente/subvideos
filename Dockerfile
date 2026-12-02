FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-dejavu-core \
    fontconfig \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-descarga el modelo 'tiny' (~75 MB) durante el build para evitar picos de RAM al iniciar
RUN python -c "from pywhispercpp.model import Model; Model('tiny')"

COPY . .

CMD ["python", "app.py"]
