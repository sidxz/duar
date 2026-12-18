FROM node:26-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY src/ src/
COPY public/ public/
COPY index.html tsconfig*.json vite.config.ts ./

RUN npm run build

# ──────────────────────────────────────────────────────────────────────

FROM nginx:alpine

RUN apk upgrade --no-cache

RUN rm /etc/nginx/conf.d/default.conf
COPY nginx.conf.template /etc/nginx/nginx.conf.template
COPY --from=build /app/dist /usr/share/nginx/html

ENV DUAR_BACKEND=duar:9003
# Path prefix the admin is served under (e.g. /duar-admin). Applied at start, no rebuild.
ENV DUAR_ADMIN_BASE_PATH=/
# "true" when a reverse proxy in front of this container already appends the
# client address to X-Forwarded-For: the header is then passed on as received,
# so the service sees the same proxy chain for panel requests as for direct
# ones. "false" (the panel is the first hop): this nginx appends the client itself.
ENV DUAR_ADMIN_BEHIND_PROXY=false
# DNS resolver nginx uses to re-resolve DUAR_BACKEND. Empty or blank: the first nameserver in
# /etc/resolv.conf (Docker's embedded DNS under Compose, the cluster DNS service in
# Kubernetes), else 127.0.0.11. nginx does not apply resolv.conf search domains, so
# in Kubernetes DUAR_BACKEND must be a fully qualified service name.
ENV NGINX_RESOLVER=

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1/health || exit 1

LABEL org.opencontainers.image.source="https://github.com/sidxz/identity-service"
LABEL org.opencontainers.image.description="Duar Admin Panel"

# Normalise to "/prefix/" then inject as <base href> so relative asset URLs resolve under it.
# An auto-detected IPv6 nameserver is bracketed, as nginx's resolver directive requires.
CMD p="${DUAR_ADMIN_BASE_PATH%/}/" && p="/${p#/}" \
  && sed -i "s|<base href=\"/\"|<base href=\"$p\"|" /usr/share/nginx/html/index.html \
  && if [ "$DUAR_ADMIN_BEHIND_PROXY" = "true" ]; then f='$http_x_forwarded_for'; else f='$proxy_add_x_forwarded_for'; fi \
  && r="$(echo $NGINX_RESOLVER)" \
  && if [ -z "$r" ]; then r="$(awk '$1 == "nameserver" { print $2; exit }' /etc/resolv.conf 2>/dev/null)"; case "$r" in *:*) r="[$r]" ;; esac; fi \
  && NGINX_RESOLVER="${r:-127.0.0.11}" DUAR_ADMIN_FORWARDED_FOR="$f" envsubst '$DUAR_BACKEND $NGINX_RESOLVER $DUAR_ADMIN_FORWARDED_FOR' < /etc/nginx/nginx.conf.template > /etc/nginx/conf.d/default.conf \
  && nginx -g 'daemon off;'
