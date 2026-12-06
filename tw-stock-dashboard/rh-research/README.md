# Reversal Hunter 台股當沖研究中心（GitHub Pages + Actions）

此目錄為獨立研究系統，與原本 G 選股網站、正式選股規則、券商委託隔離。

## 已實作交易規則
- Pine: Extreme Reversal Hunter v3.3.7 TVI Formal Priority，**B 原版連續**。必須從 TradingView 匯出 CSV，含 RH_LONG、RH_SHORT、RH_ATR14 和「計算模式 A=1 B=2」欄位且全部為 2。
- **1 分 K**。只接受正式確認 TOP／BOTTOM；訊號 K 收盤後由下一根現存 K 開盤模擬進場。實際成交時間 **09:00～10:30（含 10:30）**，其他時間禁止新倉。
- BOTTOM 多、TOP 空；1 張 1000 股，不加碼、不當根反手；ATR×1.5 停損、停損風險距離×2 停利、13:20 首根可用 K 開盤強平。
- 同棒 SL 和 TP 都觸及時採 SL；跳空穿越停損以開盤價成交。
- 參考手續費單邊 0.1425%、台股當沖賣出交易稅 0.15%；未模擬借券資格、借券費、滑價與最低費。
- 排除早盤開頭或 13:20 尾盤資料不全的日期；不重建 Pine 的 TOP／BOTTOM 運算；使用跨日暖機的 TradingView 原版 B 模式正式訊號。
- 20 組 ATR／R 網格搜尋，只用前 70% 日期選參數、後 30% 做樣本外檢查。樣本不足 30 日、訓練少於 30 交易或樣本外少於 15 交易時只標示探索研究，**不會自動改變正式策略**。

## GitHub Pages
靜態頁面：tw-stock-dashboard/docs/reversal-hunter/index.html。支援直接上傳原始 TradingView CSV，本機瀏覽器回測，原始行情不會發送到 GitHub；頁面只展示公開發布的研究報告，不是動態後端。

## GitHub Actions 設定
Workflow：.github/workflows/rh-daytrade-research.yml。合併後工作日 18:47 Asia/Taipei 排程（best effort），未配置資料源時只執行測試，顯示 NO DATA，不生成虛構研究成果。

請另在 Repository Variables 設定 RH_SYMBOL（例：6488），供報表正確顯示股票代碼。未設定時報表顯示 UNKNOWN，不能當成已識別股票。

需由使用者在 Actions Secrets 設定：
- RH_DATA_URL：有權使用的 HTTPS 供應商歷史 CSV 端點，非未授權 TradingView 抓取連結。
- RH_DATA_TOKEN：如有需要，該供應商授權的 Bearer Token。

可選的 Repository Variable：
- RH_PUBLISH_RESULTS=true：允許把研究結果及模擬交易明細寫進公開 Pages，預設沒有啟用。若你不希望研究細節公開，請保持關閉。**原始 CSV 永遠不提交公開 repo**。

## 測試
執行：
python -m unittest discover -s tw-stock-dashboard/rh-research -p test_*.py -v

若電腦已有 TradingView B 模式完整匯出 CSV：
python tw-stock-dashboard/rh-research/engine.py --csv "TPEX_6488, 1 (1).csv" --output private-report.json --symbol 6488

輸出的 private-report.json 不要直接提交到公有庫。

## 重要限制
此系統尚未自動串接全台股分鐘 K 資料供應商，且不能透過 GitHub Pages 接收 TradingView 即時 Webhook 或委託券商。即時訊號須另外設合法 HTTPS 服務。並非模型自行修改 Pine 程式碼的「自我學習」系統，而是固定訊號規則下、可審核的樣本外參數研究。
