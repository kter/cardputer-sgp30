# SGP30 Viewer for Cardputer Zero

SGP30 の TVOC と eCO2 を記録し、Cardputer Zero の画面に表示するアプリ。

- `sgp30-logger`（systemd のユーザーサービス）: 1秒ごとに計測し、10秒平均を `~/.local/share/sgp30/history.db` に31日分保存する。Grove 端子の給電と I2C への切り替えも行う。
- `sgp30-viewer`（APPLaunch のアプリ）: 現在値、履歴グラフ、ヒーターの状態を表示する。

## 操作

| キー | 動作 |
|---|---|
| ← / →（`,` `/`、`Z` `C`、Tab でも可） | グラフの期間を切り替える |
| I / Enter | 詳細画面 |
| H | 計測とヒーターの停止・開始（再起動後も維持） |
| ESC | 終了（記録は続く） |

## 開発

    python3 -m unittest discover -s tests   # テスト
    ./deploy.sh pi@<IP>                     # ビルドしてインストール

削除するときは、実機で次を実行する。履歴は `~/.local/share/sgp30` に残る。

    systemctl --user disable --now sgp30-logger
    sudo apt remove sgp30-viewer

## 注意

- eCO2 は水素などのガスから計算した推定値で、CO2 の実測値ではない。湿度補正もしていない。
- SGP30 はヒーターの状態を返さない。画面の表示は、初期化後の経過時間と通信の成否、給電の状態から判断している。
- 基準値は、初回は12時間の連続計測後に保存する。以後は1時間ごとに保存し、7日以内なら起動時に復元する。
