# LawExplore 技術參考

想從畫面操作了解檢索、詞組關聯圖和研究指標，先看[三頁功能與實作導覽](FEATURES.md)。

分工和交付先看[團隊手冊](TEAM.md)。這一頁用來查 CSV 怎麼填、程式怎麼接，以及有哪些指令可用。

## 網站讀取哪些資料

`data/processed/official/corpus.jsonl` 是網站搜尋的資料。一行是一筆法條、契約規範或行政規定，包含全文、官方來源和文件 ID。網站直接讀這份檔案，由 `python manage.py build` 重建。

`data/annotations/A.csv` 到 `E.csv` 是工作表，放原文核對、詞組、口語對照、搜尋題和相關性標註。用 `doc_id` 找回引用的原文，用 `corpus_id` 確認一起使用的是同一版資料。網站啟動時會讀取同版本的口語對照，搭配 `config/retrieval.json` 的情境規則擴充查詢。詞組探索的種子詞來自 `data/seed/phrases.json`。

研究頁讀取 `data/research/retrieval-report.json` 和 `data/research/bm25-experiments.json`。切換題集、領域或指標只會整理已儲存的結果。「用相同條件搜尋」和 BM25 參數試算才會即時檢索。

## CSV 怎麼填

以下格式適用於 A～E 工作表。民法原文 CSV 和研究補標表各有自己的欄位。用 CSV UTF-8 存檔。保留下面 11 欄與原順序，ID 欄在 Excel 設為文字。每筆 `id` 加上自己的角色前綴，例如 `B_P_01`。`author` 填角色代號，例如 `A`。可以直接複製 A.csv 的格式。

```csv
kind,id,corpus_id,doc_id,query_id,text,target,label,evidence,source_url,author
```

| kind | 要填的內容 | label 怎麼選 |
|---|---|---|
| `audit` | `doc_id`、完整原文放 `text`、來源放 `source_url`，查核日期和方法放 `evidence` | `snapshot_only` 是快照資料，`text_matches_web` 是已核對網頁文字 |
| `phrase` | `doc_id`、原文可逐字找到的詞組放 `text`，判斷理由放 `evidence` | `valid` 可用、`incomplete` 不完整、`generic` 太通用、`uncertain` 不確定 |
| `mapping` | `doc_id`、口語放 `text`、原文法律詞放 `target`，適用情境放 `evidence` | `synonym` 同義、`near_synonym` 近義、`contextual` 情境相關 |
| `query` | 問題放 `text`，本列 `id` 就是問題 ID，`doc_id` 可留空 | `development` 開發、`demo` 展示 |
| `qrel` | `query_id` 填問題 ID，`doc_id` 填對應文件，`evidence` 寫判分理由 | `2` 直接相關、`1` 背景、`0` 不相關 |

交檔前先確認題目和相關性列能對上，再把判分理由或查核紀錄寫在 `evidence`。`python manage.py check` 會核對格式、引用與原文，相關性和適用情境由負責人判斷。

## 後端怎麼接

搜尋頁呼叫 `/search/compare`，從回應中選兩種方法對照，並顯示推薦詞。`/search`、`/suggest`、`/health` 和 `/team` 也可單獨呼叫，現行網頁沒有直接使用這四個端點。

| 路徑 | 要傳什麼 | 會拿到什麼 |
|---|---|---|
| GET `/health`、`/meta`、`/team` | 無 | 狀態、版本或角色資料 |
| GET `/research/results` | 無 | 固定評估快照，含五種方法、題集、逐題排名與語料版號 |
| GET `/research/bm25-results` | 無 | λ 與 b 實驗的分數、題數與前十名標註覆蓋 |
| GET `/research/bm25` | `corpus_id`、`query`、`experiment`（`expansion` 或 `length`）及該實驗的 `value` | 在全領域算兩個設定的前十名聯集及每筆文件的排名與分數拆解 |
| GET `/search` | `query`、`corpus_id`，可選 `top_k`、`domain`、可重複傳入的 `term`，可用 `method` 或既有的 `expand=1` 擇一選方法 | 搜尋結果、推薦詞、實際加入的詞與方法版本 |
| GET `/search/compare` | `query`、`corpus_id`，可選 `top_k`、`domain`、可重複傳入的 `term` | `methods` 陣列，每項與對該方法單獨呼叫 `/search` 的回應相同 |
| GET `/suggest` | `query`、`corpus_id`，可用 `method` 或 `expand=1` 擇一選方法 | 推薦詞、理由和來源文件 ID |
| GET `/phrases/{term}` | 詞組放在路徑，另傳 `corpus_id`，可選 `evidence=1` 或 `profile=1` | 總次數、命中文本數、位置、上下文和共現詞組。選用剖面時另提供摘要與統計 |
| GET `/documents/{id}` | 文件 ID 放在路徑，另傳 `corpus_id` | 原文和官方來源 |
| GET `/phrases/{term}?candidate=…` | 詞組、候選詞 `candidate` 和 `corpus_id` | 指定詞對的 `related_terms` 和證據，無共現時為空陣列 |

`query` 和詞組路徑長度是 1～200 字。搜尋的 `term` 參數最多 8 個，每個 1～40 字。`top_k` 預設 5，範圍是 1～20。輸入不合法回 400，找不到指定語料或文件回 404，搜尋無命中回 200 和空結果。錯誤訊息在 `error.message`。

搜尋回應保留原句 `query`。使用者加入的詞組在 `refinement_terms`，方法額外加入的詞在 `expanded_terms`。比較時每種方法都使用相同的原句與使用者詞組。每筆結果的 `snippet` 是原文摘錄，`snippet_matches` 以 Unicode code point 記錄摘錄內的起訖位置，`end` 指最後一個字元之後的位置。兩端的截斷旗標提供給介面顯示省略號。

`GET /meta` 的 `search_methods` 列出可用的 ID。五種方法共用語料和領域篩選，前三種共用字元切分。缺少模型或有效索引時，`semantic_status` 提供原因，明確指定 E5 或 RRF 會回 503。

| 方法 ID | 排序方式 |
|---|---|
| `character_bigram_bm25_baseline` | 原始 BM25，`/search` 預設 |
| `mapping_expansion_bm25` | 對照詞加入原查詢後交給同一個 BM25，對應舊有的 `expand=1` |
| `character_bigram_tfidf_cosine` | 原始詞頻乘上平滑 IDF `1 + ln((N + 1) / (df + 1))`，查詢與文件向量做 L2 正規化後比較餘弦相似度 |
| `rrf_bm25_e5` | RRF 取 BM25＋口語擴充與 E5 各自的前十名，按文件 ID 合併，加總每次入榜的 1 / (60 + 名次)。名次從 1 起算，同分優先依擴充 BM25 排序。領域篩選先套用，顯示筆數最後截取，最多回傳聯集大小。結果附 `source_ranks`。 |
| `multilingual_e5_small` | 以本機 E5 建立查詢和條文片段的向量，取各文件片段中最高的餘弦相似度 |

比較時用文件 ID 對照名次。BM25 與 TF-IDF 的分數尺度各有所指，畫面可各自顯示分數並用資料集的排名指標比較整體表現。`method_version` 隨排名一起輸出，口語擴充的版本另包含對照表及情境規則的指紋。

所有已啟用的方法都支援民法條號直查。合併使用者詞組後，整句仍符合「民法第184條」等條號格式時，直接依文件 ID 查找，跳過一般排序。條文未收錄或不在所選領域內時，回傳空結果。

`config/retrieval.json` 包含租賃修繕與六類民法情境規則。以租賃修繕為例，查詢同時包含租賃情境詞及修繕情境詞，且領域為租賃或未指定時，加入原句尚未包含的「修繕」「出租人」「租賃物」。這些詞可在民法第 429、430 條找到，仍由 BM25 一起評分所有候選文本。

### 詞組索引、搜尋與共現

`src/services.py` 整合以下模組。

- 網站使用 `PATTreeIndex.lookup(phrase)`。離線效能測試以 `ReferencePhraseIndex` 比對結果。輸出 `frequency` 總次數、`df` 命中文本數，以及 `documents` 內每份文件的 `doc_id`、`tf` 和 `positions`。位置從 0 開始，用 Unicode code point 計算，`end` 指命中後的第一個位置。可重疊，單次命中不能跨文件。前端用 `Array.from` 轉換字元位置。
- 檢索器提供 `search(query, top_k, domain)`，交回按排名排好的 `doc_id` 與 `score`。現有 BM25 用單字元和雙字元組合，`k1=1.5`、`b=0.75`，同分以文件 ID 排序。推薦包含 `phrase`、`reason` 和 `source_doc_ids`。
- 詞組的共現分數是「兩詞都出現的文件數 ÷ 至少出現其中一詞的文件數」。傳 `evidence=1` 時，`related_terms` 每項會加上 `cooccurrence_doc_ids` 和 `evidence`。每份證據有文件資訊和兩個詞各自的 `positions`、`contexts`。這些片段以原文為準，前端可用 `doc_id` 開啟全文。

詞組探索頁使用 `profile=1`，從種子詞用文件 Jaccard 排出最多 7 組共現詞，開啟連線時用 `candidate` 載入兩詞的原文片段。未選用剖面時仍回傳最多 5 組共現。可向 `/phrases/押金` 傳入 `candidate=點交` 和目前的 `corpus_id`，核對共現證據。Python 模組的 `related_terms()` 也可用 `domain="個資"` 將共現文件與分數都限定在個資領域。

詞組剖面的 `article_count`、`contract_rule_count` 和 `administrative_rule_count` 分別計數命中的法條、契約規範與行政規定，三者加總等於 `df`。`common_contexts` 使用緊接詞組前方或後方的兩個中文字，按重複出現次數排序。零命中時，`nearby_phrases` 提供有逐字命中的口語對照或相近字串。

`statistics` 提供詞組統計。PMI 取所有切法的最小互資訊，邊界熵分別計算前後字元，領域 IDF 用詞組出現的領域數。品質分數取自全語料候選擷取結果，未進入候選表時為 `null`。自動候選詞可用 `python -X utf8 -m src.phrase_mining.candidates --top 50` 離線匯出。

## 怎麼做評估

`src/evaluation/metrics.py` 的 `evaluate(runs, qrels)` 需要兩份資料。`runs` 是「問題 ID → 依名次排列的文件 ID」，`qrels` 是「問題 ID → 文件 ID 與相關性分數」。排名裡的文件 ID 不能重複，每題至少有一筆相關性大於 0。用同一批問題、語料和標註比較版本。

- `MRR@10` 看前 10 名的第一筆相關文本排多前面。
- `Recall@5` 看前 5 名找回多少已標相關的文本。
- `nDCG@10` 同時考慮前 10 名的順序和 0～2 的相關程度。

MRR 和 Recall 將 1、2 分都算作相關。研究頁另計 `DirectHit@5`，即前五名至少有一筆 2 分條文的題目比例。

一般評估函式將未判分的文件視為 0 分，缺少排名的題目得 0 分。研究報表發布前會另行檢查五法前十名聯集，缺少判分就停止更新快照。研究頁使用 A～E 的 70 題開發與展示題、先固定的 16 題保留題，以及新增民法六類的 24 題情境題。五種方法都在新版語料重跑，並按題集、題目領域及方法顯示標註覆蓋率。其中一題改寫自 [LawFactsQA-TW](https://github.com/NCHU-NLP-Lab/LawFactsQA-TW) 的人工標註問答，依本地語料重新對齊。重跑流程和限制見[評估說明](E_EVALUATION.md)。

本次評估只使用固定題集。網站未啟用事件紀錄，也沒有以使用者行為計算成效。

## 常用指令

| 指令 | 用途 |
|---|---|
| `python -X utf8 manage.py example B` | 看角色的輸出範例，替換最後的代號 |
| `python manage.py check` | 檢查語料和 CSV |
| `python manage.py build` | 用附帶的來源離線重建語料 |
| `python manage.py export` | 將詞頻、詞組位置和 A 的範例排名輸出到 `results/local/`。每次執行前先另存要保留的輸出 |
| `python -m unittest discover -s tests -v` | 跑程式與本機 API 測試 |
| `python manage.py package` | 更新分享用 ZIP |

找不到 Python 可試 `py -3 run.py --open`，埠號被占用可跑 `python run.py --port 8766 --open`。改 Python 後重啟服務，改前端後重新整理瀏覽器。

## 語料來源和更新

目前 v6 有 1,650 筆。新增民法 1,167 條，按條號分成 F～K 六份原文 CSV，放在 `data/civil/`，由 `python manage.py build` 同步重建。分類依 `config/scope.json`，排除已刪除條文及施行版本待核的第 166-1 與 1223 條。官方 XML 的下載日期為 2026 年 11 月 28 日。核對快照原文無法確認條文目前的施行狀態。

其餘五個領域合計 483 筆官方文本，包括 449 條法律與法規命令、33 點住宅租賃契約規範及 1 筆內政部仲介報酬規定。按領域計算為租賃 108、勞動 105、消費 79、個資 59、交通 132。2026 年 11 月 28 日下載法律與命令快照，個資法另按官方施行註記對照歷史版本。各來源的網址、擷取時間與雜湊收錄於 `data/seed/source_manifest.json`。 [法律資料檔](https://data.gov.tw/dataset/18289) · [命令資料檔](https://data.gov.tw/dataset/18290)

契約規範使用內政部 114 年 4 月 18 日公告版，擷取 PDF 第 1～7 頁正文並整理排版空白。來源、版本及檔案雜湊記在 `data/seed/source_manifest.json`。 [開放資料集](https://data.gov.tw/dataset/178758) · [公告全文](https://www.ey.gov.tw/File/43BC094940995CFC?A=C)

新增文本前，用法規名稱和條號確認收錄範圍及施行版本。將所選條文從對應的官方來源寫入子集，再更新 `config/scope.json` 和來源雜湊。發布版的子集同時使用法律、命令與歷史版本，使用 `python manage.py build` 從已附帶的資料重建。官方 PDF 各有獨立的原檔與文字 SHA-256。

語料內容有變動時，先在 `config/project.json` 設定新的 `corpus_id`。重建後核對原本引用的條文有沒有改版或移除，確認後同步更新各 CSV 的 `corpus_id` 和受影響的標註。跑 `python manage.py check`，若使用 E5 或 RRF，請在已安裝語意檢索套件的環境執行 `python manage.py semantic` 重建索引。重啟網站後確認搜尋結果，並依[評估說明](E_EVALUATION.md)重跑排名與研究報表，避免沿用舊版快照。兩個版本的資料可透過 Git 保留。
