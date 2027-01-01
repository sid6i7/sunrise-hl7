FROM node:24-alpine
WORKDIR /sunrise/frontend
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
CMD ["npx", "vite", "--host", "0.0.0.0", "--port", "5173", "--strictPort"]
