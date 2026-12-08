ARG BUILD_FROM
FROM $BUILD_FROM

# ── Dependencias del sistema ──────────────────────────────────────────────────
# Google Chrome REAL (no Chromium open-source) — Akamai (AMEX/BBVA) rechaza el
# fingerprint del Chromium de Alpine (build open-source, sin códecs propietarios,
# render por software) aunque el login sea manual. Chrome pasa porque es el
# mismo binario que corre en una PC/Mac real.
#
# El chromedriver sale de Chrome for Testing (Google), que ya publica
# linux-arm64: se baja el del MISMO build que el Chrome instalado (major.minor.build).
# Antes se usaba `chromium-driver` de Debian, que quedó atrás (v156 contra
# Chrome 158) y Selenium no levantaba la sesión.
#
# Xvfb: pantalla virtual para correr Chrome CON ventana en el contenedor (modo
# "Chrome local abierto aparte"): el headless lo detecta Akamai en el login frío.
# x11vnc + noVNC: "Navegador en vivo" del panel, para resolver a mano un captcha.
#
# La base cambia de Alpine (apk) a la Debian oficial de HA (con bashio/s6
# intactos) porque el .deb de Chrome no instala en Alpine (musl, no apt/dpkg).
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    ca-certificates \
    fonts-freefont-ttf \
    xvfb \
    x11vnc \
    curl \
 && ARCH="$(dpkg --print-architecture)" \
 && curl -fsSL -o /tmp/chrome.deb \
    "https://dl.google.com/linux/direct/google-chrome-stable_current_${ARCH}.deb" \
 && apt-get install -y --no-install-recommends /tmp/chrome.deb \
 && rm -f /tmp/chrome.deb \
 && BUILD="$(google-chrome-stable --version | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)" \
 && DRV_VER="$(curl -fsSL "https://googlechromelabs.github.io/chrome-for-testing/LATEST_RELEASE_${BUILD}")" \
 && case "$ARCH" in arm64) PLAT=linux-arm64 ;; amd64) PLAT=linux64 ;; *) echo "arch $ARCH sin chromedriver" && exit 1 ;; esac \
 && curl -fsSL -o /tmp/chromedriver.zip \
    "https://storage.googleapis.com/chrome-for-testing-public/${DRV_VER}/${PLAT}/chromedriver-${PLAT}.zip" \
 && python3 -c "import zipfile,sys; z=zipfile.ZipFile('/tmp/chromedriver.zip'); open('/usr/bin/chromedriver','wb').write(z.read('chromedriver-${PLAT}/chromedriver'))" \
 && chmod 755 /usr/bin/chromedriver \
 && rm -f /tmp/chromedriver.zip \
 && echo "Chrome $(google-chrome-stable --version) | chromedriver ${DRV_VER}" \
 && rm -rf /var/lib/apt/lists/*

# noVNC (cliente VNC web), versión fija. Solo se sirven core/ y vendor/ como
# archivos estáticos en /novnc; el websocket lo hace la app (routes/scrapers.py).
ARG NOVNC_VERSION=1.7.0
RUN mkdir -p /opt/novnc \
 && curl -fsSL "https://github.com/novnc/noVNC/archive/refs/tags/v${NOVNC_VERSION}.tar.gz" \
    | tar -xz -C /opt/novnc --strip-components=1 \
 && rm -rf /opt/novnc/docs /opt/novnc/tests /opt/novnc/snap /opt/novnc/utils
ENV NOVNC_DIR=/opt/novnc

# Rutas de los binarios del sistema para Selenium
ENV CHROMIUM_BIN=/usr/bin/google-chrome-stable
ENV CHROMEDRIVER_BIN=/usr/bin/chromedriver

WORKDIR /app

COPY requirements.txt .
RUN pip3 install --break-system-packages -r requirements.txt

COPY rootfs/app/ .
COPY run.sh .
RUN chmod +x run.sh

CMD ["/app/run.sh"]
