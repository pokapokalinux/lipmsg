#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
VENV_DIR="$PREFIX/share/lipmsg/venv"
BIN_DIR="$PREFIX/bin"
APP_DIR="$PREFIX/share/applications"
ICON_DIR="$PREFIX/share/icons/hicolor/scalable/apps"

AUTO_DEPS=1
ASSUME_YES=0
for arg in "$@"; do
    case "$arg" in
        --no-deps)
            AUTO_DEPS=0
            ;;
        --install-deps)
            AUTO_DEPS=1
            ;;
        -y|--yes)
            ASSUME_YES=1
            ;;
        -h|--help)
            echo "使い方: $0 [--no-deps] [-y|--yes]"
            echo "  (オプションなし)  ディストリビューションを判別し、不足している依存パッケージがあれば自動で導入してインストールします"
            echo "  --no-deps         システムパッケージの自動導入を行いません"
            echo "  -y, --yes         パッケージ導入時の確認プロンプトを省略します"
            exit 0
            ;;
        *)
            echo "不明なオプション: $arg" >&2
            exit 1
            ;;
    esac
done

detect_distro() {
    if [ -r /etc/os-release ]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        DISTRO_ID="${ID:-unknown}"
        DISTRO_LIKE="${ID_LIKE:-}"
        DISTRO_NAME="${PRETTY_NAME:-$DISTRO_ID}"
    else
        DISTRO_ID="unknown"
        DISTRO_LIKE=""
        DISTRO_NAME="Unknown Linux"
    fi
}

print_distro_guide() {
    case "$DISTRO_ID" in
        ubuntu|debian|linuxmint|pop)
            echo "  sudo apt update && sudo apt install -y python3-gi python3-gi-cairo gir1.2-gtk-4.0 python3-venv python3-setuptools python3-wheel"
            ;;
        fedora)
            echo "  sudo dnf install -y python3-gobject gtk4"
            ;;
        rhel|centos|rocky|almalinux)
            echo "  sudo dnf install -y python3-gobject gtk4"
            ;;
        arch|manjaro|endeavouros)
            echo "  sudo pacman -S --needed python-gobject gtk4"
            ;;
        opensuse*|sles)
            echo "  sudo zypper install -y python3-gobject typelib-1_0-Gtk-4_0 python3-pip"
            ;;
        alpine)
            echo "  sudo apk add py3-gobject3 gtk4.0 py3-pip"
            ;;
        *)
            if [[ "$DISTRO_LIKE" == *ubuntu* || "$DISTRO_LIKE" == *debian* ]]; then
                echo "  sudo apt update && sudo apt install -y python3-gi python3-gi-cairo gir1.2-gtk-4.0 python3-venv python3-setuptools python3-wheel"
            elif [[ "$DISTRO_LIKE" == *fedora* || "$DISTRO_LIKE" == *rhel* ]]; then
                echo "  sudo dnf install -y python3-gobject gtk4"
            elif [[ "$DISTRO_LIKE" == *arch* ]]; then
                echo "  sudo pacman -S --needed python-gobject gtk4"
            elif [[ "$DISTRO_LIKE" == *suse* ]]; then
                echo "  sudo zypper install -y python3-gobject typelib-1_0-Gtk-4_0 python3-pip"
            else
                echo "  お使いのディストリビューションのパッケージマネージャで Python 3, PyGObject (gi), GTK 4 (typelib) を導入してください。"
            fi
            ;;
    esac
}

run_with_privilege() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    elif command -v doas >/dev/null 2>&1; then
        doas "$@"
    else
        echo "エラー: 管理者権限実行コマンド (sudo / doas) が見つかりません。" >&2
        return 1
    fi
}

install_system_deps() {
    echo "不足している依存パッケージを検出しました ($DISTRO_NAME)。自動導入を実行します..."
    local pm_family=""
    case "$DISTRO_ID" in
        ubuntu|debian|linuxmint|pop) pm_family="apt" ;;
        fedora|rhel|centos|rocky|almalinux) pm_family="dnf" ;;
        arch|manjaro|endeavouros) pm_family="pacman" ;;
        opensuse*|sles) pm_family="zypper" ;;
        alpine) pm_family="apk" ;;
        *)
            if [[ "$DISTRO_LIKE" == *ubuntu* || "$DISTRO_LIKE" == *debian* ]]; then
                pm_family="apt"
            elif [[ "$DISTRO_LIKE" == *fedora* || "$DISTRO_LIKE" == *rhel* ]]; then
                pm_family="dnf"
            elif [[ "$DISTRO_LIKE" == *arch* ]]; then
                pm_family="pacman"
            elif [[ "$DISTRO_LIKE" == *suse* ]]; then
                pm_family="zypper"
            fi
            ;;
    esac

    case "$pm_family" in
        apt)
            run_with_privilege apt-get update
            if [ "$ASSUME_YES" -eq 1 ]; then
                run_with_privilege env DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 python3-venv python3-setuptools python3-wheel
            else
                run_with_privilege apt-get install -y python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 python3-venv python3-setuptools python3-wheel
            fi
            ;;
        dnf)
            if [ "$ASSUME_YES" -eq 1 ]; then
                run_with_privilege dnf install -y python3 python3-gobject gtk4
            else
                run_with_privilege dnf install -y python3 python3-gobject gtk4
            fi
            ;;
        pacman)
            if [ "$ASSUME_YES" -eq 1 ]; then
                run_with_privilege pacman -S --noconfirm --needed python python-gobject gtk4
            else
                run_with_privilege pacman -S --needed python python-gobject gtk4
            fi
            ;;
        zypper)
            if [ "$ASSUME_YES" -eq 1 ]; then
                run_with_privilege zypper --non-interactive install python3 python3-gobject typelib-1_0-Gtk-4_0 python3-pip
            else
                run_with_privilege zypper install python3 python3-gobject typelib-1_0-Gtk-4_0 python3-pip
            fi
            ;;
        apk)
            run_with_privilege apk add --no-cache python3 py3-gobject3 gtk4.0 py3-pip
            ;;
        *)
            echo "自動インストールに未対応のディストリビューションです ($DISTRO_NAME)。" >&2
            print_distro_guide
            return 1
            ;;
    esac
}

check_runtime_ready() {
    command -v python3 >/dev/null 2>&1 \
        && python3 -c "import gi, ensurepip; gi.require_version('Gtk', '4.0'); from gi.repository import Gtk" >/dev/null 2>&1
}

detect_distro

echo "=== Linux IP Messenger (GTK4) インストーラー ==="
echo "検出された環境: $DISTRO_NAME (ID=$DISTRO_ID)"
echo "インストール先: $PREFIX"

if ! check_runtime_ready; then
    if [ "$AUTO_DEPS" -eq 1 ]; then
        install_system_deps
    else
        echo "エラー: Python 3 / PyGObject (GTK4) / venv 環境が不足しています。" >&2
        print_distro_guide
        exit 1
    fi
fi

if ! check_runtime_ready; then
    echo "エラー: 依存パッケージ導入後も PyGObject (GTK4) または venv を読み込めません。" >&2
    exit 1
fi

mkdir -p "$(dirname "$VENV_DIR")" "$BIN_DIR" "$APP_DIR" "$ICON_DIR"

echo "1. 仮想環境を作成しています (--system-site-packages)..."
python3 -m venv --system-site-packages "$VENV_DIR"

echo "2. パッケージをインストールしています..."
"$VENV_DIR/bin/pip" install --upgrade pip setuptools wheel >/dev/null 2>&1 || true
if ! "$VENV_DIR/bin/python" -c "import setuptools" >/dev/null 2>&1; then
    "$VENV_DIR/bin/pip" install setuptools wheel
fi
"$VENV_DIR/bin/pip" install --no-build-isolation --no-deps "$SCRIPT_DIR"

echo "3. 実行ラッパーコマンドを作成しています..."
cat > "$BIN_DIR/lipmsg" <<EOF
#!/usr/bin/env bash
exec "$VENV_DIR/bin/lipmsg" "\$@"
EOF
chmod +x "$BIN_DIR/lipmsg"

echo "4. アイコンとデスクトップエントリを配置しています..."
ICON_SRC="$SCRIPT_DIR/packaging/io.github.lipmsg.gtk4.svg"
ICON_DST="$ICON_DIR/io.github.lipmsg.gtk4.svg"
if [ -f "$ICON_SRC" ]; then
    cp -f "$ICON_SRC" "$ICON_DST"
fi

DESKTOP_SRC="$SCRIPT_DIR/packaging/io.github.lipmsg.gtk4.desktop"
DESKTOP_DST="$APP_DIR/io.github.lipmsg.gtk4.desktop"
if [ -f "$DESKTOP_SRC" ]; then
    sed "s|^Exec=.*|Exec=$BIN_DIR/lipmsg|" "$DESKTOP_SRC" > "$DESKTOP_DST"
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$PREFIX/share/icons/hicolor" >/dev/null 2>&1 || true
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

echo ""
echo "インストールが完了しました！"
echo "起動コマンド: $BIN_DIR/lipmsg"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo "※ $BIN_DIR に PATH が通っていない場合は ~/.bashrc 等に追加してください:"
    echo "   export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
