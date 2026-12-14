#!/bin/bash
set -e

# Mostrar uso del script
show_help() {
    echo "Usage: $0 [--user | --system] [-y | --yes] [--dependencies-only]"
    echo "  --user: Install in user space (no root required)"
    echo "  --system: Install system-wide (requires root/sudo)"
    echo "  -y, --yes: Run in non-interactive mode (assume yes to all prompts)"
    echo "  --dependencies-only: Only install/audit OS packages and kernel modules, then exit"
}

MODE=""
ASSUME_YES=false
DEPENDENCIES_ONLY=false

# Procesar argumentos
while [[ "$#" -gt 0 ]]; do
    case $1 in
        --user) MODE="user"; shift ;;
        --system) MODE="system"; shift ;;
        --dependencies-only) DEPENDENCIES_ONLY=true; shift ;;
        -y|--yes) ASSUME_YES=true; shift ;;
        -h|--help) show_help; exit 0 ;;
        *) echo "Unknown parameter: $1"; show_help; exit 1 ;;
    esac
done

# Auto-detectar modo si no se especifica
if [ -z "$MODE" ]; then
    if [ "$EUID" -eq 0 ]; then
        MODE="system"
    else
        MODE="user"
    fi
fi

PROJ_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -f "$PROJ_DIR/scripts/ensure_node.sh" ]; then
    # shellcheck source=scripts/ensure_node.sh
    source "$PROJ_DIR/scripts/ensure_node.sh"
fi

# Mostrar resumen inicial e información para el sysadmin
echo "================================================================="
echo "                  FFMPEG-GUI INSTALLER                           "
echo "================================================================="
echo "Target Mode: $([ "$MODE" = "system" ] && echo "SYSTEM-WIDE (Systemd System Service)" || echo "USER-SPACE (Systemd User Service)")"
echo "Project Directory: $PROJ_DIR"
if [ "$MODE" = "system" ]; then
    echo "Dedicated User: ffmpeg-gui"
    echo "Systemd Service: /etc/systemd/system/ffmpeg-gui.service"
    echo "Config File: /etc/ffmpeg-gui/ffmpeg-gui.conf"
    echo "Database: /var/lib/ffmpeg-gui/ffmpeg_gui.db"
    echo "System Packages: Will install build tools, libraries, python venv & nodejs"
else
    echo "Systemd User Service: $HOME/.config/systemd/user/ffmpeg-gui.service"
    echo "Config File: $HOME/.config/ffmpeg-gui/ffmpeg-gui.conf"
    echo "Database: $HOME/.local/share/ffmpeg-gui/ffmpeg_gui.db"
    echo "System Packages: Requires python3, nodejs, npm to be preinstalled"
fi
echo "================================================================="

# Solicitar confirmación interactiva
if [ "$ASSUME_YES" = false ] && [ "$DEPENDENCIES_ONLY" = false ]; then
    read -p "Do you want to proceed with the installation? [y/N]: " confirm || confirm="n"
    if [[ ! "$confirm" =~ ^[yY]([eE][sS])?$ ]]; then
        echo "Installation cancelled by user."
        exit 0
    fi
fi

# Verificar herramientas básicas de instalación
verify_installer_tools() {
    if ! command -v python3 &>/dev/null; then
        echo "Error: 'python3' is not installed."
        echo "Please install python3 before proceeding."
        exit 1
    fi
    ensure_compatible_node "$PROJ_DIR"
}

# Paquetes a instalar en Debian/Ubuntu
install_debian_deps() {
    echo "--> Installing system dependencies via apt-get..."
    apt-get update
    apt-get install -y python3-venv python3-pip python3-dev nodejs npm curl ca-certificates \
                       build-essential cmake git pkg-config yasm nasm meson ninja-build \
                       libx264-dev libx265-dev libssl-dev libva-dev libdrm-dev \
                       libfdk-aac-dev libmp3lame-dev libvorbis-dev libopus-dev libvpx-dev libzmq3-dev \
                       libavahi-client-dev libavahi-common-dev libasound2-dev libpulse-dev alsa-utils libasound2-plugins \
                       libdbus-1-dev libudev-dev libsndfile1-dev \
                       libfreetype-dev libharfbuzz-dev libfontconfig1-dev libfribidi-dev \
                       intel-gpu-tools xvfb x11vnc x11-xserver-utils xfonts-base xdotool dbus-x11 apulse ethtool linuxptp \
                       libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 \
                       libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
                       libgbm1 libpango-1.0-0 libcairo2 libasound2
}

# Paquetes a instalar en RedHat/Fedora/CentOS
install_rhel_deps() {
    echo "--> Installing system dependencies via dnf..."
    dnf groupinstall -y "Development Tools"
    dnf install -y python3-devel nodejs npm curl ca-certificates cmake git pkgconfig yasm nasm meson ninja-build \
                   x264-devel x265-devel openssl-devel libva-devel libdrm-devel \
                   fdk-aac-free-devel lame-devel libvorbis-devel opus-devel libvpx-devel zeromq-devel \
                   avahi-devel alsa-lib-devel pulseaudio-libs-devel dbus-devel systemd-devel libsndfile-devel \
                   freetype-devel harfbuzz-devel fontconfig-devel fribidi-devel \
                   intel-gpu-tools xorg-x11-server-Xvfb x11vnc xorg-x11-server-utils xdotool dbus-x11 ethtool linuxptp \
                   nss nspr atk at-spi2-atk cups-libs libdrm libxkbcommon \
                   libXcomposite libXdamage libXfixes libXrandr mesa-libgbm pango cairo alsa-lib alsa-utils
}

# Paquetes a instalar en Arch Linux
install_arch_deps() {
    echo "--> Installing system dependencies via pacman..."
    pacman -S --needed --noconfirm base-devel cmake git pkgconf yasm nasm meson ninja \
                                 x264 x265 openssl libva libdrm \
                                 libfdk-aac lame libvorbis opus libvpx zeromq \
                                 avahi alsa-lib libpulse dbus systemd libsndfile freetype2 harfbuzz fontconfig fribidi \
                                 intel-gpu-tools xorg-server-xvfb x11vnc xorg-xset python nodejs npm xdotool apulse ethtool linuxptp \
                                 nss nspr atk at-spi2-atk cups libdrm libxkbcommon \
                                 libxcomposite libxdamage libxfixes libxrandr mesa pango cairo alsa-lib alsa-utils
}

# Configuración y persistencia del módulo de kernel ALSA Loopback
configure_alsa_loopback() {
    echo "--> Configuring ALSA Loopback kernel module (snd-aloop)..."
    if command -v modprobe &>/dev/null; then
        modprobe snd-aloop 2>/dev/null || echo "    Note: modprobe snd-aloop returned non-zero. If running in a container, ensure the host loads snd-aloop."

        # Configurar persistencia tras reinicio
        if [ -d /etc/modules-load.d ]; then
            echo "snd-aloop" > /etc/modules-load.d/snd-aloop.conf
        elif [ -f /etc/modules ]; then
            grep -qxF "snd-aloop" /etc/modules || echo "snd-aloop" >> /etc/modules
        fi

        # Asignar index=-2 para evitar conflictos con tarjetas físicas primarias y fijar 8 subdispositivos
        # Si el sysadmin ya definió slots o snd-aloop en /etc/modprobe.d/ (ej: alsa-base.conf), preservar y eliminar conflicto index=-2
        if [ -d /etc/modprobe.d ]; then
            ALREADY_CONFIGURED=false
            for f in /etc/modprobe.d/*.conf; do
                [ -e "$f" ] || continue
                [ "$f" = "/etc/modprobe.d/snd-aloop.conf" ] && continue
                if grep -qE "options\s+snd\s+slots=|options\s+snd[_-]aloop" "$f" 2>/dev/null; then
                    ALREADY_CONFIGURED=true
                    break
                fi
            done

            if [ "$ALREADY_CONFIGURED" = true ]; then
                echo "    Note: ALSA slots or snd-aloop already pinned in /etc/modprobe.d/ (preserving custom settings)."
                if [ -f /etc/modprobe.d/snd-aloop.conf ] && grep -qE "index\s*=\s*-\d+" /etc/modprobe.d/snd-aloop.conf 2>/dev/null; then
                    echo "    Removing obsolete fallback /etc/modprobe.d/snd-aloop.conf to prevent modprobe conflict..."
                    rm -f /etc/modprobe.d/snd-aloop.conf
                fi
            else
                echo "options snd-aloop index=-2 enable=1 pcm_substreams=8" > /etc/modprobe.d/snd-aloop.conf
            fi
        fi
    fi
}

# Configuración y persistencia de módulos de sensores hardware (Super I/O) para ventiladores/disipadores
configure_hardware_sensors() {
    echo "--> Configuring motherboard hardware sensor drivers (Super I/O)..."
    if command -v modprobe &>/dev/null; then
        for mod in nct6775 it87; do
            if modprobe "$mod" 2>/dev/null; then
                echo "    Loaded hardware sensor driver: $mod"
                if [ -d /etc/modules-load.d ]; then
                    mkdir -p /etc/modules-load.d
                    echo "$mod" >> /etc/modules-load.d/ffmpeg-gui-sensors.conf
                elif [ -f /etc/modules ]; then
                    grep -qxF "$mod" /etc/modules || echo "$mod" >> /etc/modules
                fi
            fi
        done
        if [ -f /etc/modules-load.d/ffmpeg-gui-sensors.conf ]; then
            sort -u -o /etc/modules-load.d/ffmpeg-gui-sensors.conf /etc/modules-load.d/ffmpeg-gui-sensors.conf
        fi
    fi
}

# ---------------------------------------------------------
# [PHASE 1/5] Verifying and Installing System Dependencies
# ---------------------------------------------------------
echo ""
echo "[PHASE 1/5] Verifying and Installing System Dependencies..."
if [ "$MODE" = "system" ]; then
    if [ "$EUID" -ne 0 ]; then
        echo "Error: System-wide installation requires root/sudo privileges."
        exit 1
    fi

    # Auto-detectar e instalar paquetes
    if command -v apt-get &>/dev/null; then
        install_debian_deps
    elif command -v dnf &>/dev/null; then
        install_rhel_deps
    elif command -v pacman &>/dev/null; then
        install_arch_deps
    else
        echo "Warning: Unsupported package manager. Please ensure development tools and libraries (x264, x265, openssl, libva, libdrm, avahi, intel-gpu-tools) are installed manually."
    fi

    # Configurar y persistir el módulo ALSA Loopback (snd-aloop) para audio de escritorios virtuales
    configure_alsa_loopback

    # Configurar y persistir módulos de sensores Super I/O para ventiladores/disipadores
    configure_hardware_sensors

    # Verificar herramientas indispensables después de la instalación
    verify_installer_tools
else
    # Modo de espacio de usuario: verificar si snd-aloop está activo
    if ! lsmod 2>/dev/null | grep -q "snd_aloop"; then
        echo "--> Notice: ALSA Loopback kernel module (snd-aloop) is not loaded."
        echo "    Virtual Desktop & Kiosk audio capture in FFmpeg requires: sudo modprobe snd-aloop"
    fi

    # Modo de espacio de usuario: verificar primero ya que no podemos autoinstalar
    verify_installer_tools
    # Modo de espacio de usuario: solo alertar dependencias faltantes
    echo "--> Verifying compilation dependencies for user-space..."
    MISSING_LIBS=()
    for lib in x264 x265 openssl libva libdrm avahi-client avahi-common freetype2; do
        if ! pkg-config --exists "$lib" 2>/dev/null; then
            MISSING_LIBS+=("$lib")
        fi
    done
    
    MISSING_TOOLS=()
    for tool in gcc make cmake git yasm nasm; do
        if ! command -v "$tool" &>/dev/null; then
            if [ "$tool" = "yasm" ] || [ "$tool" = "nasm" ]; then
                if ! command -v yasm &>/dev/null && ! command -v nasm &>/dev/null; then
                    MISSING_TOOLS+=("yasm/nasm")
                fi
            else
                MISSING_TOOLS+=("$tool")
            fi
        fi
    done

    if [ ${#MISSING_LIBS[@]} -ne 0 ] || [ ${#MISSING_TOOLS[@]} -ne 0 ]; then
        echo "================================================================="
        echo "WARNING: Missing dependencies detected for compiling FFmpeg profiles."
        echo "To build custom FFmpeg profiles from the UI, you should install:"
        [ ${#MISSING_TOOLS[@]} -ne 0 ] && echo "  - Tools: ${MISSING_TOOLS[*]}"
        [ ${#MISSING_LIBS[@]} -ne 0 ] && echo "  - Libraries (pkg-config): ${MISSING_LIBS[*]}"
        echo "Please request your system administrator to install these packages."
        echo "================================================================="
        sleep 2
    fi
fi

# Salir inmediatamente si solo se solicitó instalar dependencias
if [ "$DEPENDENCIES_ONLY" = true ]; then
    echo ""
    echo "================================================================="
    echo "       SYSTEM DEPENDENCIES RECONCILIATION COMPLETE               "
    echo "================================================================="
    exit 0
fi

# ---------------------------------------------------------
# [PHASE 2/5] Setting up Python Virtual Environment (venv)
# ---------------------------------------------------------
echo ""
echo "[PHASE 2/5] Setting up Python Virtual Environment..."
if [ ! -d "$PROJ_DIR/venv" ]; then
    python3 -m venv "$PROJ_DIR/venv"
fi
"$PROJ_DIR/venv/bin/pip" install --upgrade pip
"$PROJ_DIR/venv/bin/pip" install -r "$PROJ_DIR/backend/requirements.txt"

# ---------------------------------------------------------
# [PHASE 3/5] Building Frontend Assets
# ---------------------------------------------------------
echo ""
echo "[PHASE 3/5] Building Frontend Assets..."
ensure_compatible_node "$PROJ_DIR"
cd "$PROJ_DIR/frontend"
if [ -f "$PROJ_DIR/frontend/package-lock.json" ]; then
    npm ci --no-audit --fund=false
    LOCK_HASH=$(sha256sum "$PROJ_DIR/frontend/package-lock.json" 2>/dev/null | cut -d' ' -f1 || sha1sum "$PROJ_DIR/frontend/package-lock.json" | cut -d' ' -f1)
    echo "${LOCK_HASH}:$(node -v)" > "$PROJ_DIR/frontend/.package_lock_hash"
else
    npm install
fi
case " ${NODE_OPTIONS:-} " in
    *"--max-old-space-size="*) ;;
    *) export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--max-old-space-size=1536" ;;
esac
if grep -q '"build:prod"' "$PROJ_DIR/frontend/package.json" 2>/dev/null; then
    npm run build:prod
else
    npm run build
fi
cd "$PROJ_DIR"

# ---------------------------------------------------------
# [PHASE 4/5] Configuring Directories and Permissions
# ---------------------------------------------------------
echo ""
echo "[PHASE 4/5] Configuring Directories and Permissions..."

if [ "$MODE" = "system" ]; then
    # Crear usuario ffmpeg-gui
    if ! id "ffmpeg-gui" &>/dev/null; then
        echo "Creating dedicated system user: ffmpeg-gui"
        useradd -r -s /usr/sbin/nologin ffmpeg-gui
    fi

    # Asignar grupos de hardware
    for group in video audio render dialout; do
        if getent group "$group" >/dev/null; then
            echo "Adding ffmpeg-gui to group $group"
            usermod -aG "$group" ffmpeg-gui
        fi
    done

    # Crear directorios
    mkdir -p /etc/ffmpeg-gui
    mkdir -p /var/lib/ffmpeg-gui
    mkdir -p /var/log/ffmpeg-gui
    mkdir -p "$PROJ_DIR/backend/data/logs"
    mkdir -p "$PROJ_DIR/backend/data/sdks"
    mkdir -p "$PROJ_DIR/backend/data/cache"
    mkdir -p "$PROJ_DIR/backend/data/uploads"
    mkdir -p "$PROJ_DIR/backend/ffmpeg_builds"

    # Configuración INI por defecto
    CONF_FILE="/etc/ffmpeg-gui/ffmpeg-gui.conf"
    if [ ! -f "$CONF_FILE" ]; then
        cat <<EOF > "$CONF_FILE"
[server]
host = 0.0.0.0
port = 8000
log_file = /var/log/ffmpeg-gui/access.log
database = /var/lib/ffmpeg-gui/ffmpeg_gui.db

[watchdog]
startup_grace_delay = 10
network_wait_timeout = 60
watchdog_max_backoff = 30
EOF
    fi

    chown -R ffmpeg-gui:ffmpeg-gui /var/lib/ffmpeg-gui /var/log/ffmpeg-gui /etc/ffmpeg-gui "$PROJ_DIR"
else
    # Crear directorios de usuario
    mkdir -p "$HOME/.config/ffmpeg-gui"
    mkdir -p "$HOME/.local/share/ffmpeg-gui"
    mkdir -p "$PROJ_DIR/backend/data/logs"
    mkdir -p "$PROJ_DIR/backend/data/sdks"
    mkdir -p "$PROJ_DIR/backend/data/cache"
    mkdir -p "$PROJ_DIR/backend/data/uploads"
    mkdir -p "$PROJ_DIR/backend/ffmpeg_builds"

    # Configuración INI por defecto
    CONF_FILE="$HOME/.config/ffmpeg-gui/ffmpeg-gui.conf"
    if [ ! -f "$CONF_FILE" ]; then
        cat <<EOF > "$CONF_FILE"
[server]
host = 0.0.0.0
port = 8000
database = $HOME/.local/share/ffmpeg-gui/ffmpeg_gui.db

[watchdog]
startup_grace_delay = 10
network_wait_timeout = 60
watchdog_max_backoff = 30
EOF
    fi
fi

# ---------------------------------------------------------
# [PHASE 5/5] Installing and Configuring Systemd Service
# ---------------------------------------------------------
echo ""
echo "[PHASE 5/5] Installing and Configuring Systemd Service..."

if [ "$MODE" = "system" ]; then
    if [ -d "/proc/driver/nvidia" ] || command -v nvidia-modprobe >/dev/null 2>&1; then
        echo "NVIDIA GPU driver detected. Installing /etc/systemd/system/nvidia-uvm-init.service..."
        cat <<EOF > /etc/systemd/system/nvidia-uvm-init.service
[Unit]
Description=Initialize NVIDIA UVM Device Nodes at Boot
Before=ffmpeg-gui.service
ConditionPathExists=/proc/driver/nvidia

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'modprobe nvidia_uvm 2>/dev/null || true; if command -v nvidia-modprobe >/dev/null 2>&1; then nvidia-modprobe -u -c 0; fi'

[Install]
WantedBy=multi-user.target
EOF
        systemctl daemon-reload
        systemctl enable --now nvidia-uvm-init.service || true
    fi

    SERVICE_FILE="/etc/systemd/system/ffmpeg-gui.service"
    cat <<EOF > "$SERVICE_FILE"
[Unit]
Description=FFMPEG-GUI Orchestrator Service
After=network.target network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ffmpeg-gui
Group=ffmpeg-gui
WorkingDirectory=$PROJ_DIR/backend
ExecStart=$PROJ_DIR/venv/bin/python $PROJ_DIR/backend/run_server.py --config $CONF_FILE
ExecReload=/bin/kill -HUP \$MAINPID
Restart=always
RestartSec=2
KillMode=process
CapabilityBoundingSet=CAP_NET_BIND_SERVICE CAP_NET_ADMIN CAP_NET_RAW CAP_SYS_TIME CAP_SYS_NICE CAP_IPC_LOCK CAP_PERFMON CAP_SYS_ADMIN
AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_ADMIN CAP_NET_RAW CAP_SYS_TIME CAP_SYS_NICE CAP_IPC_LOCK
LimitRTPRIO=95
LimitNICE=-19
LimitMEMLOCK=infinity

[Install]
WantedBy=multi-user.target
EOF

    systemctl daemon-reload
    if [ -f "$PROJ_DIR/scripts/setup-system-capabilities.sh" ]; then
        bash "$PROJ_DIR/scripts/setup-system-capabilities.sh" || true
    fi
else
    mkdir -p "$HOME/.config/systemd/user"
    SERVICE_FILE="$HOME/.config/systemd/user/ffmpeg-gui.service"
    cat <<EOF > "$SERVICE_FILE"
[Unit]
Description=FFMPEG-GUI Orchestrator Service (User Space)
After=network.target network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$PROJ_DIR/backend
ExecStart=$PROJ_DIR/venv/bin/python $PROJ_DIR/backend/run_server.py --config $CONF_FILE
ExecReload=/bin/kill -HUP \$MAINPID
Restart=always
RestartSec=2
KillMode=process

[Install]
WantedBy=default.target
EOF

    systemctl --user daemon-reload
fi

echo "================================================================="
echo "                  INSTALLATION SUCCESSFUL                        "
echo "================================================================="
echo "Service unit written: $SERVICE_FILE"
echo "Configuration file: $CONF_FILE"
echo "================================================================="
echo ""

# Preguntar si se quiere arrancar el servicio de forma automática
START_SERVICE=false
if [ "$ASSUME_YES" = true ]; then
    START_SERVICE=true
else
    read -p "Do you want to enable and start the ffmpeg-gui service now? [y/N]: " start_now || start_now="n"
    if [[ "$start_now" =~ ^[yY]([eE][sS])?$ ]]; then
        START_SERVICE=true
    fi
fi

if [ "$START_SERVICE" = true ]; then
    echo "--> Enabling and starting systemd service..."
    if [ "$MODE" = "system" ]; then
        systemctl enable --now ffmpeg-gui.service
    else
        systemctl --user enable --now ffmpeg-gui.service
    fi
    echo "Service enabled and started successfully!"
else
    echo "Service is installed but not started."
    echo "To start it manually, run:"
    if [ "$MODE" = "system" ]; then
        echo "  sudo systemctl enable --now ffmpeg-gui.service"
    else
        echo "  systemctl --user enable --now ffmpeg-gui.service"
    fi
fi

if [ "$MODE" = "user" ]; then
    echo ""
    echo "IMPORTANT: To keep the user service running when you log out, run:"
    echo "  loginctl enable-linger \$USER"
fi
echo ""
