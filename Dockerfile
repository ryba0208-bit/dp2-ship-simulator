FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DP2_DASH_HOST=0.0.0.0 \
    DP2_DASH_PORT=8050 \
    DP2_PLC_BIND=0.0.0.0 \
    DP2_PLC_PORT=5020 \
    DP2_PLC_HOST=127.0.0.1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x scripts/*.sh

EXPOSE 5020 8050

# Domyślnie: PLC (Modbus TCP) + dashboard HMI w jednym kontenerze
CMD ["bash", "scripts/run_stack.sh"]
