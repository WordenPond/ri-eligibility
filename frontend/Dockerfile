FROM node:26-alpine AS deps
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
COPY nginx/16-trusted-proxies.envsh /docker-entrypoint.d/
COPY --from=build /app/dist /usr/share/nginx/html
# The policy manual (#27), generated from the API image by `make build` and passed in with
# --build-context manual=build/manual.
COPY --from=manual . /usr/share/nginx/html/manual/
# host:port of the API and the sign-in service. NGINX_ENTRYPOINT_LOCAL_RESOLVERS has nginx ask the
# container's own DNS for them.
ENV API_UPSTREAM=api:8000 AUTH_UPSTREAM=keycloak:8080 NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
EXPOSE 8080
