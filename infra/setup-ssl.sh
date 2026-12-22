#!/bin/bash
# Set up Let's Encrypt SSL certificates on the EC2 instance.
# Usage: ./infra/setup-ssl.sh <DOMAIN> <EMAIL>
#
# Run AFTER deploy-init.sh. Requires DNS pointing to the EC2 Elastic IP.

set -euo pipefail

DOMAIN="${1:?Usage: $0 <DOMAIN> <EMAIL>}"
EMAIL="${2:?Usage: $0 <DOMAIN> <EMAIL>}"

echo "=== Setting up SSL for ${DOMAIN} ==="

# Stop nginx temporarily
docker compose -f docker-compose.prod.yml stop nginx 2>/dev/null || true

# Get certificate
certbot certonly --standalone \
    -d "$DOMAIN" \
    --email "$EMAIL" \
    --agree-tos \
    --non-interactive

# Copy certs to docker volume
CERT_DIR="/etc/letsencrypt"

# Update nginx config for HTTPS
cat > /opt/sla/infra/nginx/conf.d/default.conf <<NGINX_EOF
upstream web_ui      { server web-ui:3000; }
upstream agent_api   { server agent-service:8003; }
upstream learning_api { server learning-engine:8002; }
upstream config_api  { server config-service:8001; }
upstream meeting_api { server meeting-bot:8004; }

# HTTP → HTTPS redirect
server {
    listen 80;
    server_name ${DOMAIN};
    location /.well-known/acme-challenge/ {
        root /var/lib/letsencrypt;
    }
    location / {
        return 301 https://\$host\$request_uri;
    }
}

# HTTPS
server {
    listen 443 ssl;
    server_name ${DOMAIN};

    ssl_certificate     /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;

    location / {
        proxy_pass http://web_ui;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }

    location /api/v1/ {
        proxy_pass http://agent_api;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 300s;
    }

    location /api/v1/webhook/ {
        proxy_pass http://learning_api;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }

    location /api/v1/meeting/ {
        proxy_pass http://meeting_api;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
    }

    location /api/v1/oauth/ {
        proxy_pass http://config_api;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }

    location /health {
        proxy_pass http://agent_api/health;
    }
}
NGINX_EOF

# Restart nginx with SSL
docker compose -f docker-compose.prod.yml up -d nginx

# Set up auto-renewal cron
(crontab -l 2>/dev/null; echo "0 3 * * * certbot renew --quiet --deploy-hook 'docker compose -f /opt/sla/docker-compose.prod.yml restart nginx'") | crontab -

echo ""
echo "=== SSL setup complete ==="
echo "https://${DOMAIN}"
