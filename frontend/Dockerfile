FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM deps AS dev
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev"]

FROM deps AS build
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:stable-alpine AS prod
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
# The policy manual (#27), generated from the API image by `make build` and passed in with
# --build-context manual=build/manual.
COPY --from=manual . /usr/share/nginx/html/manual/
ENV API_UPSTREAM=http://api:8000
EXPOSE 8080
