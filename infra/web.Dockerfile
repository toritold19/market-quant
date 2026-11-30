FROM node:22-alpine

WORKDIR /srv
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web ./

EXPOSE 8742
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "8742"]
