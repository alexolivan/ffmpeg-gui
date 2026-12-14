#!/bin/bash
# Shared isolated Node.js version guard and LTS bootstrapper for install.sh and update.sh.
# Keeps host apt/dnf repositories clean by installing Node.js into $PROJ_DIR/.node only when
# the host Node.js binary is missing or older than Vite/Tailwind v4 minimum (>= 20.19 or >= 22.13).

FFMPEG_GUI_NODE_VERSION="${FFMPEG_GUI_NODE_VERSION:-22.14.0}"

ffmpeg_gui_node_version_ok() {
    local raw_ver="${1#v}"
    local major minor patch
    IFS='.' read -r major minor patch <<< "$raw_ver"
    major="${major//[^0-9]/}"
    minor="${minor//[^0-9]/}"
    if [ -z "$major" ] || [ -z "$minor" ]; then
        return 1
    fi
    if [ "$major" -eq 20 ] && [ "$minor" -ge 19 ]; then
        return 0
    fi
    if [ "$major" -eq 22 ] && [ "$minor" -ge 13 ]; then
        return 0
    fi
    if [ "$major" -ge 23 ]; then
        return 0
    fi
    return 1
}

ensure_compatible_node() {
    local proj_dir="${1:?Project directory required}"
    local local_node_dir="$proj_dir/.node"

    # 1. Reuse already-provisioned isolated Node runtime if compatible
    if [ -x "$local_node_dir/bin/node" ] && [ -x "$local_node_dir/bin/npm" ]; then
        local local_ver
        local_ver=$("$local_node_dir/bin/node" -v 2>/dev/null || true)
        if ffmpeg_gui_node_version_ok "$local_ver"; then
            case ":$PATH:" in
                *":$local_node_dir/bin:"*) ;;
                *) export PATH="$local_node_dir/bin:$PATH" ;;
            esac
            echo "--> Using isolated Node.js $local_ver ($local_node_dir)."
            return 0
        fi
    fi

    # 2. Reuse system Node if it satisfies >= 20.19 / >= 22.13
    if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
        local sys_ver
        sys_ver=$(node -v 2>/dev/null || true)
        if ffmpeg_gui_node_version_ok "$sys_ver"; then
            echo "--> Using system Node.js $sys_ver."
            return 0
        fi
        echo "--> System Node.js ($sys_ver) is below Vite requirement (>= 20.19 or >= 22.13)."
    else
        echo "--> Node.js / npm not found in PATH."
    fi

    # 3. Bootstrap official Node.js LTS tarball cleanly into $proj_dir/.node
    local raw_arch node_arch
    raw_arch=$(uname -m)
    case "$raw_arch" in
        x86_64|amd64) node_arch="x64" ;;
        aarch64|arm64) node_arch="arm64" ;;
        armv7l) node_arch="armv7l" ;;
        *)
            echo "Error: Unsupported CPU architecture '$raw_arch' for automatic Node.js bootstrap." >&2
            return 1
            ;;
    esac

    local tar_name="node-v${FFMPEG_GUI_NODE_VERSION}-linux-${node_arch}.tar.gz"
    local url="https://nodejs.org/dist/v${FFMPEG_GUI_NODE_VERSION}/${tar_name}"
    local tmp_dir
    tmp_dir=$(mktemp -d)

    echo "--> Installing isolated Node.js v${FFMPEG_GUI_NODE_VERSION} (${node_arch}) into ${local_node_dir}..."
    if command -v curl >/dev/null 2>&1; then
        if ! curl -fsSL "$url" -o "$tmp_dir/$tar_name"; then
            rm -rf "$tmp_dir"
            echo "Error: Failed downloading $url" >&2
            return 1
        fi
    elif command -v wget >/dev/null 2>&1; then
        if ! wget -qO "$tmp_dir/$tar_name" "$url"; then
            rm -rf "$tmp_dir"
            echo "Error: Failed downloading $url" >&2
            return 1
        fi
    else
        rm -rf "$tmp_dir"
        echo "Error: Neither curl nor wget is available to download Node.js." >&2
        return 1
    fi

    if ! tar -xzf "$tmp_dir/$tar_name" -C "$tmp_dir"; then
        rm -rf "$tmp_dir"
        echo "Error: Failed extracting $tar_name" >&2
        return 1
    fi

    local extracted="$tmp_dir/node-v${FFMPEG_GUI_NODE_VERSION}-linux-${node_arch}"
    if [ ! -x "$extracted/bin/node" ]; then
        rm -rf "$tmp_dir"
        echo "Error: Extracted archive missing bin/node." >&2
        return 1
    fi

    rm -rf "$local_node_dir"
    mv "$extracted" "$local_node_dir"
    rm -rf "$tmp_dir"

    export PATH="$local_node_dir/bin:$PATH"
    echo "--> Isolated Node.js ready: $(node -v) (npm $(npm -v))"
    return 0
}
