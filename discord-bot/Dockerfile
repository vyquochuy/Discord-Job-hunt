# Sử dụng Node.js 20 Alpine siêu nhẹ
FROM node:20-alpine

WORKDIR /app

# Copy package files và cài đặt dependencies theo lockfile chuẩn xác
COPY package*.json ./
RUN npm ci --no-audit --no-fund

# Copy toàn bộ mã nguồn bot và biên dịch TypeScript
COPY . .
RUN npm run build

# Chạy bản build production đã biên dịch
CMD ["npm", "start"]
