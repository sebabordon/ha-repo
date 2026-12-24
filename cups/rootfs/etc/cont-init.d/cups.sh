#!/usr/bin/env bash
# Create CUPS data directories for persistence
mkdir -p /data/cups/cache
mkdir -p /data/cups/logs
mkdir -p /data/cups/state
mkdir -p /data/cups/config
mkdir -p /data/cups/config/ppd
mkdir -p /data/cups/config/ssl
# Set proper permissions
chown -R root:lpadmin /data/cups
chmod -R 775 /data/cups
# Create CUPS configuration directory if it doesn't exist
mkdir -p /etc/cups
# Usuario administrador de la interfaz web. CUPS valida contra /etc/shadow y
# el contenedor se recrea en cada arranque, así que se crea siempre.
ADMIN_USER=$(jq -r '.admin_username // empty' /data/options.json)
ADMIN_PASS=$(jq -r '.admin_password // empty' /data/options.json)
getent group lpadmin > /dev/null || addgroup -S lpadmin
sed -i '/^SystemGroup/d' /etc/cups/cups-files.conf
echo "SystemGroup lpadmin" >> /etc/cups/cups-files.conf
if [ -z "${ADMIN_USER}" ] || [ -z "${ADMIN_PASS}" ]; then
    echo "[cups] admin_username o admin_password vacíos: la administración queda bloqueada"
elif { id "${ADMIN_USER}" > /dev/null 2>&1 || adduser -D -H -s /sbin/nologin "${ADMIN_USER}"; } \
    && addgroup "${ADMIN_USER}" lpadmin \
    && printf '%s:%s\n' "${ADMIN_USER}" "${ADMIN_PASS}" | chpasswd -c sha512; then
    [ "${ADMIN_PASS}" != "admin" ] || echo "[cups] admin_password es la de fábrica: cambiala"
else
    echo "[cups] no se pudo crear el usuario administrador: la administración queda bloqueada"
fi
# CUPS configuration
cat > /data/cups/config/cupsd.conf << EOL
# Listen on all interfaces
Listen 0.0.0.0:631
# Allow access from local network
<Location />
  Order allow,deny
  Allow localhost
  Allow 10.0.0.0/8
  Allow 172.16.0.0/12
  Allow 192.168.0.0/16
</Location>
# Administración: usuario y contraseña de las opciones del add-on
<Location /admin>
  AuthType Basic
  Require user @SYSTEM
  Order allow,deny
  Allow localhost
  Allow 10.0.0.0/8
  Allow 172.16.0.0/12
  Allow 192.168.0.0/16
</Location>
# Job management permissions
<Location /jobs>
  Order allow,deny
  Allow localhost
  Allow 10.0.0.0/8
  Allow 172.16.0.0/12
  Allow 192.168.0.0/16
</Location>
# Imprimir no pide contraseña; administrar impresoras y colas sí
<Policy default>
  JobPrivateAccess default
  JobPrivateValues default
  SubscriptionPrivateAccess default
  SubscriptionPrivateValues default
  <Limit Create-Job Print-Job Print-URI Validate-Job>
    Order deny,allow
  </Limit>
  <Limit Send-Document Send-URI Hold-Job Release-Job Restart-Job Purge-Jobs Set-Job-Attributes Create-Job-Subscription Renew-Subscription Cancel-Subscription Get-Notifications Reprocess-Job Cancel-Current-Job Suspend-Current-Job Resume-Job Cancel-My-Jobs Close-Job CUPS-Move-Job>
    Require user @OWNER @SYSTEM
    Order deny,allow
  </Limit>
  <Limit CUPS-Get-Document>
    AuthType Basic
    Require user @OWNER @SYSTEM
    Order deny,allow
  </Limit>
  <Limit CUPS-Add-Modify-Printer CUPS-Delete-Printer CUPS-Add-Modify-Class CUPS-Delete-Class CUPS-Set-Default CUPS-Get-Devices Create-Local-Printer>
    AuthType Basic
    Require user @SYSTEM
    Order deny,allow
  </Limit>
  <Limit Pause-Printer Resume-Printer Enable-Printer Disable-Printer Pause-Printer-After-Current-Job Hold-New-Jobs Release-Held-New-Jobs Deactivate-Printer Activate-Printer Restart-Printer Shutdown-Printer Startup-Printer Promote-Job Schedule-Job-After Cancel-Jobs CUPS-Accept-Jobs CUPS-Reject-Jobs>
    AuthType Basic
    Require user @SYSTEM
    Order deny,allow
  </Limit>
  <Limit Cancel-Job CUPS-Authenticate-Job>
    Require user @OWNER @SYSTEM
    Order deny,allow
  </Limit>
  <Limit All>
    Order deny,allow
  </Limit>
</Policy>
# Enable web interface
WebInterface Yes
# Default settings
DefaultAuthType None
DefaultPolicy default
JobSheets none,none
PreserveJobHistory No
EOL
# Create a symlink from the default config location to our persistent location
ln -sf /data/cups/config/cupsd.conf /etc/cups/cupsd.conf
ln -sf /data/cups/config/printers.conf /etc/cups/printers.conf
ln -sf /data/cups/config/ppd /etc/cups/ppd
ln -sf /data/cups/config/ssl /etc/cups/ssl
# Start CUPS service
/usr/sbin/cupsd -f
