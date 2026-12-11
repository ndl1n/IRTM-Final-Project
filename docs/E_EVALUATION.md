# E 評估與研究

負責：E（道路交通管理處罰條例）。改動：`src/evaluation/metrics.py`、`data/annotations/E.csv`、新增 `tests/test_evaluation.py` 與本文件。

找不好的題目與原因分類見 [錯誤分析](E_ERROR_ANALYSIS.md)。

## 研究頁的五法比較

RRF 取 BM25＋口語擴充與 E5 各自的前十名，按文件 ID 合併，加總每次入榜的 1 / (60 + 名次)。名次從 1 起算，同分優先依擴充 BM25 排序。候選全在既有判分聯集內，沿用同一份標註。 [RRF 原始論文](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf)

新版在 1,650 筆語料上重跑五種方法，共有 110 題與 11 個題目領域。原有 70 道開發與展示題、16 道保留題沿用既有判分。新增民法題共 24 題，每類各 4 題。題目、判分依據與初始目標條文收錄在 [民法情境題](../data/research/civil-questions.json)，包含自擬題和先前展示情境的改寫。五法前十名逐題合併去重，原五類開發題 1,562 組、保留題 347 組、民法題 577 組均已判分。

原補標批次包含四法的 1,068 組及僅在 BM25 參數實驗中出現的 320 組。第一輪曾將未入選者預設為零。第二輪按題逐組指定分數，以題意、條文主題與適用對象比對，另用法律用詞掃描全文並回查易混淆段落。明顯離題者採共用排除理由，摘錄由程式擷取。共改判 6 組，目前直接相關 3 組、背景 87 組、無關 1,298 組。重算時會比對問題、條文校驗碼、原文摘錄、判分及理由。詳見 [逐組複核紀錄](../data/research/demo-review.csv)。此批判分未經獨立人工複核。保留題 H16 的勞基法第 23 條改列背景，因其未指明加班費發放批次。此題保留計分，直接命中記 0。

依題目領域篩選時仍使用全語料排名。DirectHit@5 為各方法前五名含至少一筆直接相關條文的題目比例。所有方法共用包含參數實驗候選及初始目標的判分，Recall@5 分母為全部已知相關條文。比較歷史成績時須用相同的題目與判分。

研究頁採用 `data/research/retrieval-report.json`。固定語料、原句、全領域與前十名深度，並記錄方法版本及題目文字的指紋。E5 使用 [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) 的 [ONNX 量化版本](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78)。查詢用 `query:`，條文片段用 `passage:`，每段最多 360 字元、步幅 288，模型上限 512 token。依注意力遮罩平均後做 L2 正規化，每份文件取最高的片段相似度。

| 467 筆語料時的題集 | 題數 | 前十名聯集 | 補標 |
|---|---:|---:|---:|
| 開發與展示題 | 70 | 1,463 組 | 在原有人工與三法聯集標註上補 366 組 |
| 保留題 | 16 | 331 組 | 在先寫下的相關條文上補 308 組 |

`data/research/holdout.json` 先固定題目與初始相關條文，再跑方法排名，包含 15 題專案自擬題及 1 題改寫自 [LawFactsQA-TW 人工標註第 35 題](https://github.com/NCHU-NLP-Lab/LawFactsQA-TW/blob/main/data/LawFact_QA_HumanLabeled.json)。外部來源快照的 Git blob 為 `45b537020558f901c30a035e3fcf544cbc3d0962`，第 35 題依本地條文重新標註。補標存放在 `data/research/semantic_pool.csv`，屬 初審。

在已啟用 E5 的虛擬環境重跑：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.evaluation.research rank
.\.venv\Scripts\python.exe -X utf8 -m src.phrase_mining.benchmark --repeats 10 --build-repeats 3 --per-group 10 --out results/research/phrase-benchmark
.\.venv\Scripts\python.exe -X utf8 -m src.evaluation.research report
```

`rank` 將五法排名寫入 `results/research/rankings.json`。`report` 會驗證語料、方法、題目及候選覆蓋，再寫出研究頁使用的快照。若缺判分，改用 `report --allow-unjudged` 匯出 `data/research/v6-review.csv`。此時程式會以非零狀態結束，保留既有快照。補標時優先看 `best_rank` 較小的候選，將確認後的 corpus_id、query_id、doc_id、label 和 evidence 加入 `data/research/semantic_pool.csv`，再重跑 `report`。若換模型或改方法導致候選變動，先判分新增候選，再產生快照。保留題用於觀察本次方法在未參與調整的題目上的表現。樣本小且判分仍需複核，正式報告應交代涵蓋範圍與來源。

## BM25 公式實驗

研究頁內的「BM25 公式實驗」一次只改一項。第一項固定 `b=0.75`，讓原句 BM25 分數加上 `λ × 新增詞元貢獻`。新增詞元來自口語擴充且原句中沒有出現。第二項只用原句，將 BM25 的長度因子改成所選 b 對應的 `1 − b + b × 文件詞元數 / 平均文件詞元數`。兩項皆固定 `k₁=1.5`、同一份語料及原本的單字元和雙字元切分。

以原五類 70 題開發與展示題評估，另列出實際啟用擴充詞的題目分數。前十名評分沿用五法研究頁的判分，各設定均驗證完整覆蓋。這輪探索未使用保留題。實驗設定與本輪分數可在研究頁的 BM25 公式實驗查看。

```powershell
python -X utf8 -m src.evaluation.bm25_experiments --export-unjudged
```

指令重寫 `data/research/bm25-experiments.json`，並可匯出其前十名聯集中的未判分候選至 `results/research/bm25-unjudged.csv`。匯出的內容供下輪人工補標。

## 怎麼重跑

在專案根目錄執行。結果寫到 `results/eval/<name>/`（`results/` 不進 Git，要保留的結果請另存）。

```bash
# 1. 用目前網站的搜尋系統，即時跑全部有標註的題目
python -X utf8 -m src.evaluation.metrics run --name baseline

# 只看某些角色或某種題目
python -X utf8 -m src.evaluation.metrics run --roles E --name baseline_E
python -X utf8 -m src.evaluation.metrics run --splits development,demo --name dev

# 2. 評估已存好的排名（manage.py export 的輸出、C 交來的檔案都可以）
python -X utf8 -m src.evaluation.metrics run --run results/local/baseline_run.json --roles A --name saved

# 3. 比較兩個版本（同一批題目、同一份標註）
python -X utf8 -m src.evaluation.metrics compare results/eval/before/run.json results/eval/after/run.json --name c_before_vs_after
```

每次 `run` 產生：`run.json`（排名，即時跑才有）、`summary.json`、`per_query.csv`、`report.md`。`compare` 產生 `compare.json`、`per_query_delta.csv`、`report.md`。

## 重跑三種檢索基準

以下使用同一批 A～E 題目與標註，均取前 10 名、全領域。每份即時排名包含方法版本及各題實際加入的法律詞。

```powershell
python -X utf8 -m src.evaluation.metrics run --method character_bigram_bm25_baseline --name bm25
python -X utf8 -m src.evaluation.metrics run --method mapping_expansion_bm25 --name bm25-expanded
python -X utf8 -m src.evaluation.metrics run --method character_bigram_tfidf_cosine --name tfidf
python -X utf8 -m src.evaluation.metrics compare results/eval/bm25/run.json results/eval/bm25-expanded/run.json
python -X utf8 -m src.evaluation.metrics compare results/eval/bm25/run.json results/eval/tfidf/run.json
```

變更前後的排名與案例保存在工作區的 `results/retrieval-baseline/before/` 和 `results/retrieval-baseline/after/`。要分享歷史排名，需另外交付 `run.json`，因為 `results/` 不進 Git。

## 三法基準的前十名聯集補標

以三種基準在全領域的前十名建立聯集，每題按文件 ID 去重。現有 70 道開發與展示題共有 1,092 組候選，其中 138 組已有判分。剩餘 954 組放在 `data/annotations/retrieval_pool.csv`。A～E 工作表中共 159 筆原標註全數保留，包含未進入這次聯集的 21 筆。

補標為 初審，含直接相關 11 筆、背景相關 81 筆、不相關 862 筆。判斷依據是問題要求、收錄條文的適用對象及全文內容。文件 ID 可連回語料原文。正式評估前宜請組員複核初審，優先檢查跨領域、標為背景和前十名邊界的候選，再加入未參與調整的新題。

在 `run` 或 `compare` 加 `--pooled` 即可納入補標，也可使用既有排名重算：

```powershell
python -X utf8 -m src.evaluation.metrics run --pooled --run results/eval/bm25/run.json --name bm25-pooled
python -X utf8 -m src.evaluation.metrics compare --pooled results/eval/bm25/run.json results/eval/bm25-expanded/run.json --name pooled-bm25-vs-expanded
```

三種已納入聯集的方法，其前十名標註覆蓋率皆為 100%。這個覆蓋率以本次聯集為範圍。Recall 的分母仍是已知相關條文，聯集外可能另有未發現的相關條文。比較新方法時應將其候選加入同一個評估池後，再以相同標註計分。

| 方法 | MRR@10 | Recall@5 | nDCG@10 |
|---|---:|---:|---:|
| 原始 BM25 | 0.7937 | 0.5782 | 0.7024 |
| BM25＋口語擴充 | 0.8850 | 0.7261 | 0.8050 |
| TF-IDF＋餘弦相似度 | 0.7391 | 0.5581 | 0.6521 |

以 nDCG@10 比較口語擴充與原始 BM25，70 題有 31 題進步、6 題退步、33 題持平。完整輸出在工作區的 `results/retrieval-baseline/pooled/`。

## 給 C 的交件格式

可直接用 C 的指令產生兩份排名，再用同一批消費題比較：

```powershell
python -X utf8 -m src.retrieval.compare_c
python -X utf8 -m src.evaluation.metrics compare results/local/C_baseline_run.json results/local/C_expanded_run.json --roles C --name c-mapping
```

這批題目與口語對照出自同一輪開發，結果用於檢查流程和分析案例。

下面三種任選一種，同一份語料（`corpus_id` 要一致），每題至少前 10 名：

1. `manage.py export` 的格式：`{"corpus_id", "index_id", "runs": [{"query_id", "results": [{"doc_id", "rank", "score"}]}]}`
2. `{"題號": ["doc_id", ...]}`，依名次排列
3. CSV，欄位 `query_id,doc_id,rank,score`

最方便的做法：改程式前跑一次 `run --name c_before`，改完重啟後再跑 `run --name c_after`，再用 `compare` 比較兩份 `run.json`。

## 判分規則

| 分數 | 意思 | E.csv 的判斷方式 |
|---|---|---|
| 2 直接相關 | 條文本身回答了問題（罰則、程序或要件） | 能指出哪一項、哪一款回答問題 |
| 1 背景 | 理解答案需要，但單靠它答不了 | 定義、適用範圍、相近情境 |
| 0 不相關 | 標了也不算分 | 只在需要特別排除時才標 |

- 每題至少一筆分數大於 0，否則程式直接報錯，不會靜默略過。
- **沒標註的文件計為 0。** 報告附上「前 10 名有標註的比例」（judged@10）。前十名聯集的補標以 `--pooled` 啟用。
- 判分只看條文文字是否回答問題，不判斷個案在法律上會不會成立。理由寫在 `evidence`。
- MRR@10 和 Recall@5 把 1、2 分都當成相關；nDCG@10 用增益 2^分數−1，所以 2 分的權重是 1 分的 3 倍。
- 比較兩版用配對 sign-flip 檢定（16 題以內精確列舉）和 bootstrap 95% 信賴區間，固定亂數種子 13，重跑得到一樣的數字。

## 歷史結果（E 交付時的開發題）

語料 `official_rental_20261114_v3`，方法 `character_bigram_bm25_baseline`（k1=1.5、b=0.75），不限領域，取前 10 名。

| 題目來源 | 題數 | MRR@10 | Recall@5 | nDCG@10 |
|---|---|---|---|---|
| A 租賃 | 25 | 0.774 | 0.727 | 0.770 |
| E 交通 | 9 | 0.694 | 0.759 | 0.675 |
| 合計 | 34 | 0.753 | 0.735 | 0.745 |

比較示範：E 的 9 題限定「交通」領域後，nDCG@10 從 0.675 升到 0.835（3 題進步、0 題退步，p = 0.25）。題數太少，還不能說顯著。這組比較只用來示範 `compare`，不是改良成果。

## 報告可用的案例

**E_Q_05「收到罰單覺得不公平，可以去哪裡申訴或提告？」：nDCG@10 = 0。** 前 10 名沒有任何交通法條，第 1 名是勞基法第 74 條，第 2 名是消保法第 43 條，因為兩條都逐字出現「申訴」。交通條例的對應用語是第 9 條的「陳述意見」和第 87 條的「提起訴訟」，「罰單」在法條裡則寫成「違反道路交通管理事件通知單」。這就是專案動機說的生活用語和法律用語的落差，C 的口語對照可以拿這題當改良目標（E.csv 已有 `罰單 → 違反道路交通管理事件通知單`）。

**E_Q_01「騎機車闖紅燈被照相，會罰多少錢？」：第 1 名正確（第 53 條），但 Recall@5 只有 0.33。** 第 53 條寫的是「汽車駕駛人」，要靠第 3 條的「汽車（包括機車）」才知道機車也適用。這說明除了排名，系統還需要把定義條文推薦給使用者，正好是詞組探索可以補的地方。

## 使用者研究提案（待確認後串接）

下列兩種介面、任務與事件欄位是研究提案。現有網站可以手動切換和比較搜尋方法。現有 `POST /events` 是簡版記錄介面，預設關閉，接正式預試前需對齊下列欄位。

設計：受試者內 A/B，每人兩種介面都用。`variant=bm25` 只有搜尋框和結果；`variant=full` 加上詞組推薦和詞組探索。任務順序與介面順序用拉丁方格平衡，避免學習效應。每人 4 題，每題限時 5 分鐘。

| task_id | 任務（給受試者看的情境） | 正解 doc_id |
|---|---|---|
| T1 | 朋友收到罰單，但那天車是借給同事開的，他該怎麼辦？ | moj_K0040012_85 |
| T2 | 你對一張罰單不服，想知道有什麼程序可以表達意見 | moj_K0040012_9（或 87） |
| T3 | 開車經過斑馬線沒停讓行人，可能被罰多少 | moj_K0040012_44 |
| T4 | 國中生弟弟騎電動滑板車被攔下，誰會被處罰 | moj_K0040012_72-2、85-4 |

量測：任務完成率（交出的條文是否在正解內）、完成時間、查詢次數、是否用到推薦詞，以及每題後 1～5 分的信心和滿意度。

事件欄位：每筆都要有 `event`、`session_id`、`task_id`、`variant`、`corpus_id`、`index_id`、`ts`（ISO 時間）。不記姓名，也不記查詢全文。

| event | 額外欄位 |
|---|---|
| `task_start` | — |
| `search_submit` | `query_length`、`query_index`（這題的第幾次查詢）、`via`（`typed` 或 `suggestion`） |
| `results_shown` | `doc_ids`（前 5 名） |
| `doc_open` | `doc_id`、`rank` |
| `suggestion_click` | `phrase` |
| `phrase_explore` | `phrase`、`from_phrase` |
| `answer_submit` | `doc_id` |
| `task_end` | `completed`（true/false）、`confidence`、`satisfaction` |

## 限制與待辦

- E 交付時的 34 題、三法聯集及目前五法研究快照使用不同判分範圍，引用時請註明題集與範圍。
- 若排名更新出現新候選，report --allow-unjudged 可匯出缺漏並停止發布，直到補標完成。
- E.csv 的原文核對是 `snapshot_only`，尚未逐條比對官方網頁。
