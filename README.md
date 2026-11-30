# Linux IP Messenger (GTK4)

Python + PyGObject (GTK4) で実装した LAN メッセンジャーです。

## 構成

* `lipmsg_core/`
  * `__init__.py`: 公開APIの再エクスポート
  * `protocol.py`: コマンド定義・パケット整形/解析・設定/ピアデータ構造
  * `crypto.py`: ペイロード暗号化・復号
  * `transfers.py`: 添付ファイル/フォルダ圧縮・TCP転送・受信イベント構造体
  * `engine.py`: UDP/TCP ソケット送受信・プレゼンス・自動応答・ファイル転送サーバ
* `lipmsg/`: GTK4 UI ウィンドウ群 (`.py` + `.ui`), CSS, 履歴・チェックボックス状態永続化
* `install.sh` / `uninstall.sh`: ディストリビューション自動判別・依存導入対応のインストール・アンインストールスクリプト
* `tests/test_core.py`: ユニットテスト

## インストールと起動

オプションなしで `./install.sh` を実行するだけで、ディストリビューションを判別し不足している依存パッケージ（Python 3 / PyGObject / GTK4 / venv）の自動導入からインストールまで完了します。

```bash
chmod +x install.sh uninstall.sh
./install.sh
lipmsg
```

（※システムパッケージの自動導入を行わない場合は `./install.sh --no-deps` を指定してください）

インストールせずに直接起動する場合:

```bash
python3 main.py
```

## アンインストール

```bash
./uninstall.sh          # アプリ本体のみ削除（設定・履歴は保持）
./uninstall.sh --purge  # 設定・送受信履歴を含めて完全削除
```

## テスト実行

```bash
python3 -m unittest discover -s tests -v
```
