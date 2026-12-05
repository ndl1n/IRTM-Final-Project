# LawExplore 法律資訊探索

這是 IRTM 的期末專案。網站可搜尋法條、住宅租賃契約規範及行政規則，也能查詞組出現的文本和原文。目前有 483 筆官方文本，涵蓋租賃、勞動、消費、個資和交通。

## 先把網站跑起來

需要 Python 3.9 以上。Windows 可以點 `Start-LawExplore.cmd`，也可以在專案資料夾執行：

```powershell
python -X utf8 run.py --open
```

開啟 <http://127.0.0.1:8765>，試搜「押金」，再點開一筆原文。詞組探索也可以輸入「押金」，看看它和哪些詞出現在同一份文本。按 Ctrl+C 結束服務。

- 試搜「租屋漏水」或「網購退貨」。點推薦詞可保留原句重搜，切換主要方法後可在「名次對照」即時比較。
- 到「研究結果」可切換題集、領域及評估目標，並查看四種方法的逐題排名。
- 在「BM25 公式實驗」調整 λ 或 b，可逐題比較排名，點選一條法條就能看到分數怎麼算。
- 在詞組探索查「押金」，點「點交」連線上的筆數，可查看兩詞在 4 份共同文本中的命中片段。點詞組節點可換中心詞，網址會記住目前的詞。
- 重跑搜尋比較與評估的指令放在 [E 的評估說明](docs/E_EVALUATION.md)。

## 找到自己的任務

到[團隊手冊](docs/TEAM.md)點自己的角色。每個角色都有第一步、要改的檔案、完成時要交的東西，以及一段可以直接貼給 AI 的任務說明。

| 角色 | 負責的程式 | 要整理的文本 |
|---|---|---|
| A | 共用語料與網站前端 | 租賃 |
| B | PAT-tree 與詞組擷取 | 勞動 |
| C | 搜尋排序與詞組推薦 | 消費 |
| D | 詞組共現與原文上下文 | 個資 |
| E | 搜尋評估與使用者研究 | 交通 |

網站讀 `corpus.jsonl`。每個人用自己的 CSV 整理原文、詞組和搜尋題，A.csv 有現成範例。CSV 欄位和程式介面需要時再查[技術參考](docs/TECHNICAL.md)。

## 啟用本機語意檢索

在新工作區執行一次。下載的模型和 tokenizer 約 135 MB，準備好後，查詢由本機執行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-semantic.txt
.\.venv\Scripts\python.exe -X utf8 manage.py semantic
.\.venv\Scripts\python.exe -X utf8 run.py --open
```

`Start-LawExplore.cmd` 會自動使用工作區的 `.venv`。未啟用語意模型時，仍可使用三種文字檢索方法與已儲存的研究結果。換語料後重建語意索引，再依[評估說明](docs/E_EVALUATION.md)更新研究結果。
