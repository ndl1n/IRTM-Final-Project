const $ = selector => document.querySelector(selector);
const labSettings = {
  expansion: {
    symbol: 'λ',
    label: '擴充權重 λ',
    initial: .5,
    formula: '文件分數 = 原句 BM25 貢獻 + λ × 新增詞元貢獻。原句已含的詞元只計一次，b 固定。',
    examples: [
      ['特休折薪', '特休沒休完，離職時可以換成錢嗎？', 'moj_N0030001_38'],
      ['租約審閱', '房東可以叫我當場簽約，放棄帶走審閱嗎？', 'moj_J0170001_11-1'],
    ],
  },
  length: {
    symbol: 'b',
    label: '長度正規化 b',
    initial: .5,
    formula: '長度因子 = 1 − b + b ×（文件詞元數 ÷ 語料平均詞元數），再乘 k₁ 進入 BM25 分母。此實驗使用原句。',
    examples: [
      ['長篇酒測條文', '喝酒後開車被警察攔下來，拒絕酒測會怎樣？', 'moj_K0040012_35'],
      ['短篇扣薪條文', '公司可以直接扣我的薪水當作賠償嗎？', 'moj_N0030001_26'],
    ],
  },
};
const score = value => value.toFixed(4);
const percent = value => (value * 100).toFixed(1) + '%';

export function createBM25Lab({api, esc, documentTitle, showError}) {
  let snapshot;
  let corpusId;
  let indexId;
  let loading;
  let request = 0;
  let axis = 'expansion';
  let comparison;
  let focusedDocument;

  function currentValue() {
    const index = Number($('#bm25-parameter').value);
    return snapshot.experiments[axis].settings[index].value;
  }

  function updateValue() {
    const label = labSettings[axis];
    const value = currentValue();
    $('#bm25-value').textContent = label.symbol + ' = ' + value;
    $('#bm25-parameter').setAttribute('aria-valuetext', label.label + ' ' + value);
    for (const button of $('#bm25-metrics').querySelectorAll('[data-lab-setting]')) {
      const active = Number(button.dataset.labSetting) === value;
      button.setAttribute('aria-pressed', active);
      button.closest('tr').classList.toggle('lab-selected', active);
    }
  }

  function renderSettings() {
    const experiment = snapshot.experiments[axis];
    const label = labSettings[axis];
    const slider = $('#bm25-parameter');
    slider.max = experiment.settings.length - 1;
    slider.value = experiment.settings.findIndex(row => row.value === label.initial);
    $('#bm25-parameter-label').textContent = label.label;
    $('#bm25-formula').textContent = label.formula;
    $('#bm25-examples').innerHTML = label.examples.map(([name], i) =>
      '<button type="button" data-lab-example="' + i + '">' + esc(name) + '</button>').join('');
    const expanded = axis === 'expansion';
    const rows = experiment.settings.map(row => '<tr><th scope="row"><button type="button" class="text-button" data-lab-setting="'
      + row.value + '">' + label.symbol + ' = ' + row.value + '</button>'
      + (row.value === experiment.reference_value ? ' <span class="subtle">現行</span>' : '') + '</th>'
      + '<td>' + score(row.metrics['nDCG@10']) + '</td>'
      + '<td>' + score(row.metrics['MRR@10']) + '</td>'
      + '<td>' + score(row.metrics['Recall@5']) + '</td>'
      + (expanded ? '<td>' + score(row.expanded_query_ndcg) + '</td>' : '')
      + '<td>' + percent(row.judged_at_10) + '</td></tr>').join('');
    $('#bm25-eval-scope').textContent = '開發與展示題 · ' + snapshot.query_count + ' 題 · 前 ' + snapshot.top_k + ' 名';
    $('#bm25-metrics').innerHTML = '<table class="research-table lab-table"><thead><tr><th scope="col">參數</th>'
      + '<th scope="col">nDCG@10</th><th scope="col">MRR@10</th><th scope="col">Recall@5</th>'
      + (expanded ? '<th scope="col">有擴充的 ' + snapshot.expanded_query_count + ' 題 nDCG@10</th>' : '')
      + '<th scope="col">前十名標註覆蓋</th></tr></thead><tbody>' + rows + '</tbody></table>';
    $('#bm25-coverage-note').textContent = '探索性評估：沿用既有標註，未判分的文件以 0 計。兩個實驗合計還有 '
      + snapshot.unjudged_union_count + ' 組候選待複核。';
    updateValue();
  }

  function rankLabel(rank) {
    return rank ? String(rank.rank) : '—';
  }

  function renderBreakdown() {
    const selection = $('#bm25-document-choice');
    if (!selection) return;
    focusedDocument = selection.value;
    const doc = comparison.documents.find(row => row.doc_id === focusedDocument);
    const symbol = labSettings[axis].symbol;
    const pairs = [
      [comparison.reference_value, doc.reference],
      [comparison.value, doc.variant],
    ];
    const max = Math.max(...pairs.map(([, row]) => row?.score ?? 0), 1e-6);
    const sample = doc.reference || doc.variant;
    const details = pairs.map(([value, row], i) => {
      const heading = (i === 0 ? '現行' : '實驗') + ' ' + symbol + ' = ' + value;
      if (!row) return '<div><strong>' + heading + '</strong><p class="subtle">此設定下沒有正分。</p></div>';
      const original = Math.min(100, 100 * row.original_score / max);
      const extension = Math.min(100 - original, 100 * row.weighted_expansion_score / max);
      const parts = axis === 'expansion'
        ? '原句 ' + score(row.original_score) + ' ＋ 新增 ' + score(row.expansion_score)
          + ' × ' + value + ' ＝ ' + score(row.score)
        : '長度因子 ' + score(row.length_factor) + ' · BM25 ' + score(row.score);
      return '<div><strong>' + heading + '</strong><span class="subtle">第 ' + row.rank + ' 名</span>'
        + '<div class="lab-score-bar" aria-hidden="true"><span style="width:' + original
        + '%"></span><span style="width:' + extension + '%"></span></div>'
        + '<p class="subtle">' + parts + '</p></div>';
    }).join('');
    $('#bm25-breakdown').innerHTML = (axis === 'length'
      ? '<p class="subtle">此文件 ' + sample.document_tokens + ' 個詞元，語料平均 '
        + comparison.average_document_tokens.toFixed(1) + ' 個。</p>' : '')
      + '<div class="lab-score-pair">' + details + '</div>';
  }

  function renderComparison() {
    const target = $('#bm25-live-results');
    const data = comparison;
    if (!data.documents.length) {
      target.innerHTML = '<p class="empty">兩個設定都沒有找到結果。</p>';
      return;
    }
    const symbol = labSettings[axis].symbol;
    if (!data.documents.some(row => row.doc_id === focusedDocument)) {
      focusedDocument = data.documents[0].doc_id;
    }
    const options = data.documents.map(doc => '<option value="' + esc(doc.doc_id) + '">'
      + documentTitle(doc) + '</option>').join('');
    const rows = data.documents.map(doc => '<tr><th scope="row"><button type="button" class="text-button" data-doc="'
      + esc(doc.doc_id) + '">' + documentTitle(doc) + '</button></th><td>' + rankLabel(doc.reference)
      + '</td><td>' + rankLabel(doc.variant) + '</td></tr>').join('');
    const context = axis === 'expansion'
      ? '固定 b = ' + data.b + ' · 補入詞組 ' + (data.added_terms.length ? data.added_terms.map(esc).join('、') : '無')
      : '使用原句 · 文本長度以 BM25 詞元計';
    target.innerHTML = '<p class="subtle lab-context">' + context + ' · k₁ = ' + data.k1 + ' · 全領域</p>'
      + '<label class="lab-document-picker">拆解一筆條文的分數 <select id="bm25-document-choice">'
      + options + '</select></label><div id="bm25-breakdown"></div>'
      + '<div class="research-table-scroll lab-ranks" tabindex="0" role="region" aria-label="單題名次對照">'
      + '<table class="research-table"><caption>前十名聯集，列出完整名次。「—」表示沒有正分。</caption>'
      + '<thead><tr><th scope="col">條文</th><th scope="col">現行 ' + symbol + ' = ' + data.reference_value
      + '</th><th scope="col">實驗 ' + symbol + ' = ' + data.value + '</th></tr></thead><tbody>'
      + rows + '</tbody></table></div>';
    const selection = $('#bm25-document-choice');
    selection.value = focusedDocument;
    selection.addEventListener('change', renderBreakdown);
    renderBreakdown();
  }

  async function run() {
    const query = $('#bm25-query').value.trim();
    const status = $('#bm25-live-status');
    const sequence = ++request;
    $('#bm25-live-results').replaceChildren();
    if (!query) {
      status.textContent = '請輸入要比較的問題。';
      return;
    }
    status.textContent = '正在計算排名…';
    try {
      const result = await api('/research/bm25', {query, corpus_id: corpusId, experiment: axis, value: currentValue()});
      if (sequence !== request) return;
      comparison = result;
      renderComparison();
      status.textContent = '已完成「' + result.query + '」的比較。';
    } catch (error) {
      if (sequence === request) showError(status, error.message);
    }
  }

  function selectExample(index) {
    const [, query, docId] = labSettings[axis].examples[index];
    $('#bm25-query').value = query;
    focusedDocument = docId;
  }

  $('#bm25-experiment').addEventListener('change', event => {
    const usedExample = labSettings[axis].examples.some(([, query]) => query === $('#bm25-query').value.trim());
    axis = event.target.value;
    if (usedExample) selectExample(0);
    renderSettings();
    run();
  });
  $('#bm25-parameter').addEventListener('input', updateValue);
  $('#bm25-parameter').addEventListener('change', run);
  $('#bm25-metrics').addEventListener('click', event => {
    const button = event.target.closest('[data-lab-setting]');
    if (!button) return;
    $('#bm25-parameter').value = snapshot.experiments[axis].settings.findIndex(row =>
      row.value === Number(button.dataset.labSetting));
    updateValue();
    run();
  });
  $('#bm25-examples').addEventListener('click', event => {
    const button = event.target.closest('[data-lab-example]');
    if (!button) return;
    selectExample(Number(button.dataset.labExample));
    run();
  });
  $('#bm25-form').addEventListener('submit', event => {
    event.preventDefault();
    run();
  });

  async function open(corpus, index) {
    if (snapshot || loading) return;
    corpusId = corpus;
    indexId = index;
    loading = true;
    const status = $('#bm25-lab-status');
    try {
      const data = await api('/research/bm25-results');
      if (data.corpus_id !== corpusId || data.index_id !== indexId) {
        throw new Error('語料已更新，請重新產生 BM25 實驗結果。');
      }
      snapshot = data;
      selectExample(0);
      renderSettings();
      status.textContent = '';
      $('#bm25-lab-content').hidden = false;
      $('#bm25-lab-download').hidden = false;
      run();
    } catch (error) {
      showError(status, error.message);
    } finally {
      loading = false;
    }
  }

  return {open};
}
