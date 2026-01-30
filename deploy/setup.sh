#!/bin/bash
# EC2 instance setup script for Find a Molty
# Run on a fresh Amazon Linux 2023 instance

set -euo pipefail

# Install dependencies
sudo yum update -y
sudo yum install -y docker git python3.12 python3.12-pip nginx certbot python3-certbot-nginx

# Start Docker
sudo systemctl enable docker
sudo systemctl start docker
sudo usermod -aG docker ec2-user

# Clone repo
cd /home/ec2-user
git clone https://github.com/jalehman/molty-directory.git
cd molty-directory

# Set up Python venv
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Create systemd service
sudo tee /etc/systemd/system/findamolty.service > /dev/null << 'UNIT'
[Unit]
Description=Find a Molty - Agent Directory
After=network.target

[Service]
Type=simple
User=ec2-user
WorkingDirectory=/home/ec2-user/molty-directory
Environment=PORT=8765
Environment=PYTHONUNBUFFERED=1
ExecStart=/home/ec2-user/molty-directory/.venv/bin/python src/app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl enable findamolty
sudo systemctl start findamolty

# Nginx reverse proxy
sudo tee /etc/nginx/conf.d/findamolty.conf > /dev/null << 'NGINX'
server {
    listen 80;
    server_name findamolty.com www.findamolty.com;
    
    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
NGINX

sudo systemctl enable nginx
sudo systemctl start nginx

echo "Setup complete! Now run:"
echo "  sudo certbot --nginx -d findamolty.com -d www.findamolty.com"
echo "to set up HTTPS."
