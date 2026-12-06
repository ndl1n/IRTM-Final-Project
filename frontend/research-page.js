import {createBM25Lab} from './bm25-lab.js';

const $ = selector => document.querySelector(selector);
const metrics = {
  'nDCG@10': '衡量相關性排序，直接相關的條文排得越前分數越高。',
  'MRR@10': '取前十名第一筆相關條文的名次倒數後平均。',
  'Recall@5': '衡量前五名找回多少已標註為相關的條文。',
  'DirectHit@5': '前五名至少找回一條已標為直接相關的條文的題目比例。',
};
const digits = value => value.toFixed(3);
const percent = value => (100 * value).toFixed(1) + '%';
const formatMetric = (metric, value) => metric === 'DirectHit@5' ? percent(value) : digits(value);

function groupByDomain(cases) {
  const groups = new Map();
  for (const row of cases) {
    if (!groups.has(row.domain)) groups.set(row.domain, []);
    groups.get(row.domain).push(row);
  }
  return groups;
}

export function createResearchPage({api, esc, documentTitle, showError, replay}) {
  let report;
  let pending;
  let activeCorpus;
  let live;
  const bm25Lab = createBM25Lab({api, esc, documentTitle, showError});

  function options(selector, items, preferred) {
    const select = $(selector);
    const selected = preferred ?? select.value;
    select.replaceChildren(...items.map(([value, label]) => new Option(label, value)));
    if (items.some(([value]) => value === selected)) select.value = selected;
  }

  function currentDataset() {
    return report.datasets.find(dataset => dataset.id === $('#research-dataset').value);
  }

  function visibleCases() {
    const domain = $('#research-domain').value;
    return currentDataset().cases.filter(row => !domain || row.domain === domain);
  }

  function selectedMethods() {
    return [$('#research-base').value, $('#research-against').value];
  }

  function syncMethods() {
    const base = $('#research-base').value;
    const against = $('#research-against');
    for (const option of against.options) option.disabled = option.value === base;
    if (against.value === base) against.value = [...against.options].find(option => !option.disabled).value;
  }

  function signed(delta) {
    if (Math.abs(delta) < 1e-12) return '0.000';
    return (delta > 0 ? '+' : '−') + digits(Math.abs(delta));
  }

  function renderOverview() {
    const dataset = currentDataset();
    const cases = visibleCases();
    const goal = $('#research-metric').value;
    const counts = cases.length;
    const measures = Object.entries(report.methods).map(([method, label]) => {
      const results = cases.map(query => query.methods[method]);
      const ranked = results.reduce((sum, row) => sum + row.document_ids.length, 0);
      return {label, coverage: ranked ? results.reduce((sum, row) => sum + row.judged_count, 0) / ranked : 0,
        average: Object.fromEntries(Object.keys(metrics).map(metric => [
          metric, results.reduce((sum, row) => sum + row.metrics[metric], 0) / counts,
        ]))};
    });
    const best = Math.max(...measures.map(row => row.average[goal]));
    const leaders = measures.filter(row => Math.abs(row.average[goal] - best) < 1e-12);
    const pool = cases.reduce((totals, row) => {
      totals.size += new Set(Object.values(row.methods).flatMap(method => method.document_ids)).size;
      totals.missing += row.unjudged_document_ids?.length ?? 0;
      return totals;
    }, {size: 0, missing: 0});
    const domain = $('#research-domain').value;
    const scope = [dataset.label, domain, counts + ' 題', '搜尋全部 ' + report.document_count.toLocaleString('zh-TW') + ' 筆語料']
      .filter(Boolean).join(' · ');
    $('#research-scope').textContent = scope + ' · 聯集已標註 ' + (pool.size - pool.missing) + ' / ' + pool.size + ' 組'
      + (pool.missing ? ' · 覆蓋不全' : ' · 判分覆蓋 100%');
    $('#research-bars').innerHTML = '<p class="subtle">' + esc(goal) + ' · ' + metrics[goal] + '</p>'
      + [...measures].sort((a, b) => b.average[goal] - a.average[goal]).map(row =>
        '<div class="research-bar-row"><span>' + esc(row.label) + '</span><meter min="0" max="1" value="'
        + row.average[goal] + '" aria-label="' + esc(row.label + ' ' + goal) + '"></meter><strong>'
        + formatMetric(goal, row.average[goal]) + '</strong></div>').join('');
    $('#research-metrics').innerHTML = '<table class="research-table"><caption class="sr-only">各方法平均分數</caption>'
      + '<thead><tr><th scope="col">方法</th>' + Object.keys(metrics).map(metric =>
        '<th scope="col" title="' + esc(metrics[metric]) + '">' + metric + '</th>').join('')
      + '<th scope="col">前十名已標註</th></tr></thead><tbody>'
      + measures.map(row => '<tr><th scope="row">' + esc(row.label) + '</th>'
        + Object.keys(metrics).map(metric => {
          const emphasize = metric === goal && leaders.includes(row);
          return '<td' + (emphasize ? ' class="research-best"' : '') + '>'
            + formatMetric(metric, row.average[metric]) + '</td>';
        }).join('') + '<td>' + percent(row.coverage) + '</td></tr>').join('') + '</tbody></table>';
    renderDomainOverview(dataset, goal);
  }

  function renderDomainOverview(dataset, goal) {
    const groups = groupByDomain(dataset.cases);
    const methods = Object.entries(report.methods);
    $('#research-domains').innerHTML = '<table class="research-table"><caption>' + esc(dataset.label)
      + ' · ' + esc(goal) + ' · 點領域查看個別題目</caption><thead><tr><th scope="col">領域</th>'
      + '<th scope="col">題數</th><th scope="col">語料筆數</th><th scope="col">已判定組數</th>'
      + methods.map(([, label]) => '<th scope="col">' + esc(label) + '</th>').join('')
      + '</tr></thead><tbody>' + [...groups].map(([domain, rows]) => {
        const judged = rows.reduce((sum, row) => sum
          + new Set(Object.values(row.methods).flatMap(m => m.document_ids)).size
          - row.unjudged_document_ids.length, 0);
        return '<tr><th scope="row"><button type="button" class="text-button" data-research-domain="'
          + esc(domain) + '" aria-pressed="' + (domain === $('#research-domain').value) + '">'
          + esc(domain) + '</button></th><td>' + rows.length + '</td><td>' + report.domain_counts[domain]
          + '</td><td>' + judged + '</td>' + methods.map(([method]) => '<td>'
            + formatMetric(goal, rows.reduce((sum, row) => sum + row.methods[method].metrics[goal], 0) / rows.length)
            + '</td>').join('') + '</tr>';
      }).join('') + '</tbody></table>';
  }

  function updateCaseChoices(reset = false) {
    const [base, against] = selectedMethods();
    const order = $('#research-order').value;
    const goal = $('#research-metric').value;
    const cases = visibleCases();
    const delta = row => row.methods[against].metrics[goal] - row.methods[base].metrics[goal];
    if (order === 'id') cases.sort((a, b) => a.id.localeCompare(b.id));
    else cases.sort((a, b) => (order === 'loss' ? 1 : -1) * (delta(a) - delta(b)));
    const preferred = reset ? cases[0].id : $('#research-case').value;
    options('#research-case', cases.map(row => [row.id, row.id + ' · ' + row.domain + ' · ' + row.query]), preferred);
    renderCase();
  }

  function renderCase() {
    const cases = visibleCases();
    const sample = cases.find(row => row.id === $('#research-case').value);
    const [base, against] = selectedMethods();
    const goal = $('#research-metric').value;
    const baseline = sample.methods[base];
    const compared = sample.methods[against];
    const left = new Map(baseline.document_ids.map((id, i) => [id, i + 1]));
    const right = new Map(compared.document_ids.map((id, i) => [id, i + 1]));
    const sharedCorpus = activeCorpus === report.corpus_id;
    const canReplay = sharedCorpus && live.index_id === report.index_id
      && [base, against].every(method => live.method_versions[method] === report.versions[method]);
    $('#research-run-case').disabled = !canReplay;
    $('#research-replay-note').textContent = canReplay ? '重跑會套用原題、全部領域、前十名與上方所選的兩種方法。'
      : '重跑需要相同索引與兩種方法版本。可選用本機已啟用的方法，或查看下方保存的排名。';
    const rows = [...new Set([...left.keys(), ...right.keys()])].map(id => {
      const doc = report.documents[id];
      const from = left.get(id);
      const to = right.get(id);
      const label = sample.relevance[id] === 2 ? '直接' : sample.relevance[id] === 1 ? '背景'
        : sample.unjudged_document_ids?.includes(id) ? '待標註' : '不相關';
      const difference = from === undefined ? '只在比較' : to === undefined ? '只在基準'
        : from === to ? '持平' : (from > to ? '升 ' : '降 ') + Math.abs(from - to);
      const title = sharedCorpus
        ? '<button type="button" class="text-button" data-doc="' + esc(id) + '">' + documentTitle(doc) + '</button>'
        : '<a href="' + esc(doc.source_url) + '" target="_blank" rel="noopener noreferrer">' + documentTitle(doc) + '</a>';
      const sourceRank = method => sample.methods[method].document_ids.indexOf(id) + 1 || '未進前十';
      const sources = [base, against].includes('rrf_bm25_e5')
        ? '<br>融合前 · 擴充 BM25 ' + sourceRank('mapping_expansion_bm25') + ' · E5 ' + sourceRank('multilingual_e5_small') : '';
      return '<tr><th scope="row">' + title + '<br><span class="subtle">' + esc(doc.domain) + sources
        + '</span></th><td>' + label + '</td><td>' + (from ?? '—')
        + '</td><td>' + (to ?? '—') + '</td><td>' + difference + '</td></tr>';
    }).join('');
    const differences = cases.map(row => row.methods[against].metrics[goal] - row.methods[base].metrics[goal]);
    const gains = differences.filter(value => value > 1e-12).length;
    const losses = differences.filter(value => value < -1e-12).length;
    const change = compared.metrics[goal] - baseline.metrics[goal];
    const missing = Object.entries(sample.relevance).filter(([id]) => !left.has(id) && !right.has(id));
    $('#research-case-results').innerHTML = '<h3>' + esc(sample.query) + '</h3>'
      + '<p class="subtle">' + esc(sample.id + ' · ' + sample.domain) + '</p>'
      + (sample.source ? '<p class="subtle">' + esc(sample.source) + '</p>' : '')
      + (sample.evidence ? '<p>判分重點 · ' + esc(sample.evidence) + '</p>' : '')
      + '<p class="research-case-score"><strong>' + goal + ' ' + formatMetric(goal, baseline.metrics[goal]) + ' → '
      + formatMetric(goal, compared.metrics[goal]) + (goal === 'DirectHit@5' ? '' : '（' + signed(change) + '）') + '</strong>'
      + '<span>這組題目 ' + gains + ' 題進步 · ' + losses + ' 題退步 · ' + (cases.length - gains - losses) + ' 題持平</span></p>'
      + '<div class="research-table-scroll" tabindex="0" role="region" aria-label="逐題條文名次表">'
      + '<table class="research-table research-case-table"><caption>兩法前十名。名次欄的「—」表示未列入，升降以基準方法為起點。</caption>'
      + '<thead><tr><th scope="col">條文</th><th scope="col">相關性</th><th scope="col">' + esc(report.methods[base])
      + '</th><th scope="col">' + esc(report.methods[against]) + '</th><th scope="col">名次變化</th></tr></thead>'
      + '<tbody>' + rows + '</tbody></table></div>'
      + (missing.length ? '<p class="subtle">兩法前十名都漏掉的已標相關條文 · '
        + missing.map(([id]) => documentTitle(report.documents[id])).join('、') + '</p>' : '');
  }

  function updateDataset() {
    const groups = groupByDomain(currentDataset().cases);
    options('#research-domain', [['', '全部領域'], ...[...groups].map(([domain, rows]) => [domain, domain + '（' + rows.length + ' 題）'])]);
    renderOverview();
    updateCaseChoices(true);
  }

  function initialize() {
    const cases = report.datasets.flatMap(group => group.cases);
    report.datasets.unshift({id: 'all', label: '全部評估題', query_count: cases.length, cases});
    options('#research-dataset', report.datasets.map(group => [group.id, group.label + ' · ' + group.query_count + ' 題']));
    options('#research-base', Object.entries(report.methods));
    options('#research-against', Object.entries(report.methods), 'multilingual_e5_small');
    syncMethods();
    updateDataset();
    $('#research-content').hidden = false;
  }

  $('#research-dataset').addEventListener('change', updateDataset);
  $('#research-domain').addEventListener('change', () => {
    renderOverview();
    updateCaseChoices(true);
  });
  $('#research-domains').addEventListener('click', event => {
    const button = event.target.closest('[data-research-domain]');
    if (!button) return;
    const select = $('#research-domain');
    select.value = select.value === button.dataset.researchDomain ? '' : button.dataset.researchDomain;
    select.dispatchEvent(new Event('change'));
    select.focus();
  });
  $('#research-metric').addEventListener('change', () => {
    renderOverview();
    updateCaseChoices();
  });
  $('#research-base').addEventListener('change', () => {
    syncMethods();
    updateCaseChoices();
  });
  $('#research-against').addEventListener('change', () => updateCaseChoices());
  $('#research-order').addEventListener('change', () => updateCaseChoices(true));
  $('#research-case').addEventListener('change', renderCase);

  $('#research-run-case').addEventListener('click', () => {
    const sample = visibleCases().find(row => row.id === $('#research-case').value);
    replay(sample.query, ...selectedMethods(), report.top_k);
  });

  $('#bm25-lab').addEventListener('toggle', event => {
    if (event.target.open && live) bm25Lab.open(live.corpus_id, live.index_id);
  });

  async function open(meta) {
    live = meta;
    activeCorpus = meta.corpus_id;
    if (report || pending) return;
    const status = $('#research-status');
    status.textContent = '正在讀取評估結果…';
    pending = true;
    try {
      report = await api('/research/results');
      if (report.datasets.some(group => group.judged_candidates !== group.total_candidates)) {
        throw new Error('此快照有缺漏判分，請補齊後重新產生研究結果。');
      }
      initialize();
      status.textContent = report.corpus_id === activeCorpus && report.index_id === live.index_id ? ''
        : '以下為先前索引保存的評估，使用語料版本 ' + report.corpus_id + '。';
    } catch (error) {
      report = undefined;
      showError(status, error.message);
    } finally {
      pending = false;
    }
  }

  return {open};
}
