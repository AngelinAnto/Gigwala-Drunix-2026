FROM python:3.13-slim

WORKDIR /app

# Install Node.js 22 for Fabric Gateway (@hyperledger/fabric-gateway)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY drunix-gateway/package.json drunix-gateway/package-lock.json* ./drunix-gateway/
RUN npm install --prefix ./drunix-gateway --omit=dev

COPY . .

EXPOSE 8000
CMD ["sh", "-c", "python app/core/database.py && python app/server.py"]
