#!/usr/bin/env bash
set -euo pipefail

PREFIX="${PREFIX:-$HOME/.local}"
APP_SHARE_DIR="$PREFIX/share/lipmsg"
BIN_FILE="$PREFIX/bin/lipmsg"
DESKTOP_FILE="$PREFIX/share/applications/io.github.lipmsg.gtk4.desktop"
ICON_FILE="$PREFIX/share/icons/hicolor/scalable/apps/io.github.lipmsg.gtk4.svg"

CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/lipmsg"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/lipmsg"

PURGE=0
for arg in "$@"; do
    case "$arg" in
        --purge)
            PURGE=1
            ;;
        -h|--help)
            echo "使い方: $0 [--purge]"
            echo "  --purge  設定ファイル・送受信履歴・チェックボックス状態もすべて削除します"
            exit 0
            ;;
        *)
            echo "不明なオプション: $arg" >&2
            exit 1
            ;;
    esac
done

echo "=== Linux IP Messenger (GTK4) アンインストーラー ==="

if [ -f "$BIN_FILE" ]; then
    rm -f "$BIN_FILE"
    echo "削除しました: $BIN_FILE"
fi

if [ -d "$APP_SHARE_DIR" ]; then
    rm -rf "$APP_SHARE_DIR"
    echo "削除しました: $APP_SHARE_DIR"
fi

if [ -f "$DESKTOP_FILE" ]; then
    rm -f "$DESKTOP_FILE"
    echo "削除しました: $DESKTOP_FILE"
fi

if [ -f "$ICON_FILE" ]; then
    rm -f "$ICON_FILE"
    echo "削除しました: $ICON_FILE"
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$PREFIX/share/icons/hicolor" >/dev/null 2>&1 || true
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$PREFIX/share/applications" >/dev/null 2>&1 || true
fi

if [ "$PURGE" -eq 1 ]; then
    if [ -d "$CONFIG_DIR" ]; then
        rm -rf "$CONFIG_DIR"
        echo "設定を削除しました: $CONFIG_DIR"
    fi
    if [ -d "$DATA_DIR" ]; then
        rm -rf "$DATA_DIR"
        echo "履歴データを削除しました: $DATA_DIR"
    fi
else
    echo ""
    echo "※ 設定と履歴は保持されています（完全削除する場合は --purge を付けて実行してください）:"
    echo "   設定: $CONFIG_DIR"
    echo "   履歴: $DATA_DIR"
fi

echo ""
echo "アンインストールが完了しました。"
