import {createPhraseExplorer} from './phrase-explorer.js';
import {createResearchPage} from './research-page.js';

const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);

let meta;
let searchSeq = 0;
let documentSeq = 0;
let searchComparison;
let searchState;
let suggestionTerms = [];
const maxRefinements = 8;

const methodLabels = {
  character_bigram_bm25_baseline: '原始 BM25',
  mapping_expansion_bm25: 'BM25＋口語擴充',
  character_bigram_tfidf_cosine: 'TF-IDF',
  multilingual_e5_small: '語意檢索（E5）',
  rrf_bm25_e5: '排名融合（RRF）',
};

async function api(path, params = {}) {
  const query = new URLSearchParams(params).toString();
  const response = await fetch(query ? path + '?' + query : path);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || '連線失敗');
  return data;
}

function showError(container, message) {
  container.innerHTML = '<div class="error" role="alert">' + esc(message) + '</div>';
}

function showPage(page) {
  document.querySelectorAll('.page').forEach(panel => {
    panel.hidden = panel.id !== 'page-' + page;
  });
  document.querySelectorAll('.nav').forEach(button => {
    const active = button.dataset.page === page;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
}

const phraseExplorer = createPhraseExplorer({
  api, esc, documentTitle, documentActions, highlightRanges, showError, showPage,
});
const research = createResearchPage({api, esc, documentTitle, showError, replay});

function replay(query, base, against, depth) {
  $('#domain').value = '';
  $('#top-k').value = String(depth);
  $('#search-method').value = base;
  $('#comparison-method').value = against;
  syncComparisonMethod();
  search(query);
}

function navigate(page) {
  if (page === 'explore') {
    phraseExplorer.open(phraseExplorer.currentTerm());
    return;
  }
  if (location.hash !== '#' + page) history.pushState(null, '', '#' + page);
  showPage(page);
  if (page === 'research' && meta) research.open(meta);
}

function routePage() {
  const [page, query] = location.hash.slice(1).split('?', 2);
  if (page === 'explore') {
    phraseExplorer.openRoute(query);
    return;
  }
  if (page === 'research') {
    showPage('research');
    if (meta) research.open(meta);
    return;
  }
  if (location.hash !== '#search') history.replaceState(null, '', '#search');
  showPage('search');
}
function sourceLink(url, styled = false) {
  return '<a' + (styled ? ' class="official-button"' : '') + ' href="' + esc(url)
    + '" target="_blank" rel="noopener noreferrer">官方來源 ↗</a>';
}

function documentActions(doc, extra = '') {
  return '<div class="card-actions">' + extra + '<button class="original-button" data-doc="'
    + esc(doc.doc_id) + '">查看全文</button>' + sourceLink(doc.source_url, true) + '</div>';
}

function documentTitle(doc) {
  return esc(doc.law_name) + ' · ' + esc(doc.article_no);
}

function searchCard(doc) {
  const snippet = (doc.snippet_truncated_start ? '…' : '')
    + highlightRanges(doc.snippet, doc.snippet_matches) + (doc.snippet_truncated_end ? '…' : '');
  const phrases = doc.matched_phrases.map(esc).join(' · ');
  return '<article class="result-card search-result">'
    + '<div class="result-card-top"><span class="result-rank" aria-label="第 ' + doc.rank + ' 名">' + doc.rank
    + '</span><h3>' + documentTitle(doc) + '</h3><span class="domain-tag">' + esc(doc.domain + civilTopic(doc))
    + '</span></div>' + pendingEffectivity(doc)
    + (doc.source_ranks ? '<p class="subtle">融合前名次 · BM25＋口語擴充 '
      + (doc.source_ranks.mapping_expansion_bm25 ?? '未進前十') + ' · E5 '
      + (doc.source_ranks.multilingual_e5_small ?? '未進前十')
      + ' · RRF 分數 ' + doc.score.toFixed(6) + '</p>' : '')
    + '<p class="search-excerpt">' + snippet + '</p>'
    + documentActions(doc, phrases ? '<span class="subtle matched-terms">命中詞組 ' + phrases + '</span>' : '')
    + '</article>';
}

function pendingEffectivity(doc) {
  const status = {pending: '尚未施行', partially_pending: '部分條文尚未施行'}[doc.effective_status];
  return status ? '<p class="subtle">' + status + '，請查閱施行資訊。</p>' : '';
}

function renderRefinements() {
  const container = $('#suggestions');
  const focusedTerm = container.contains(document.activeElement) ? document.activeElement.dataset.refinement : null;
  const activeTerms = searchState?.terms ?? [];
  const options = [...new Set([...activeTerms, ...suggestionTerms])].slice(0, 10);
  $('#refinement-area').hidden = !options.length;
  $('#search-examples').hidden = !!options.length;
  container.innerHTML = options.map(term => {
    const active = activeTerms.includes(term);
    return '<button class="suggestion-chip" type="button" data-refinement="' + esc(term)
      + '" aria-pressed="' + active + '">' + esc(term) + (active ? ' <span aria-hidden="true">×</span>' : '')
      + '</button>';
  }).join('');
  updateRefinementControls();
  const restore = [...container.children].find(button => button.dataset.refinement === focusedTerm);
  if (restore && !restore.disabled) restore.focus({preventScroll: true});
}

function updateRefinementControls() {
  const currentQuery = $('#query').value.trim();
  const editing = searchState && currentQuery !== searchState.query;
  const limit = searchState?.terms.length === maxRefinements;
  $('#clear-query').hidden = !$('#query').value && !searchState;
  $('#refinement-help').textContent = editing ? '先搜尋新問題，再使用推薦詞組'
    : limit ? '已加入 8 個詞組，可點選已選詞組移除'
    : '點選詞組加入原問題並重新搜尋';
  for (const button of $('#suggestions').children) {
    button.disabled = !!editing || (limit && button.getAttribute('aria-pressed') === 'false');
  }
}

function renderQueryAnalysis(primary, data) {
  const text = terms => terms.length ? terms.map(esc).join('、') : '無';
  const counts = new Map();
  for (const document of primary.results) {
    counts.set(document.domain, (counts.get(document.domain) ?? 0) + 1);
  }
  const total = primary.results.length;
  const domainRows = [...counts].sort((a, b) => b[1] - a[1]).map(([domain, count]) =>
    '<div class="domain-meter"><span>' + esc(domain) + '</span><meter min="0" max="' + total + '" value="'
    + count + '" aria-label="' + esc(domain) + '的結果筆數"></meter><span>' + count + ' / ' + total + '</span></div>').join('');
  const exploreTerms = primary.suggestions.slice(0, 3).map(({phrase}) =>
    '<button class="text-button" type="button" data-phrase="' + esc(phrase) + '">探索「' + esc(phrase) + '」 ↗</button>').join('');
  return '<section class="analysis-card"><h3>查詢解析</h3><dl class="query-details"><dt>原問題</dt><dd>' + esc(data.query)
    + '</dd><dt>已加詞組</dt><dd>' + text(data.refinement_terms)
    + '</dd><dt>口語擴充</dt><dd>' + text(primary.expanded_terms) + '</dd></dl></section>'
    + (exploreTerms ? '<section class="analysis-card"><h3>建議下一步</h3><div class="explore-suggestions">' + exploreTerms + '</div></section>' : '')
    + '<div class="analysis-card domain-breakdown"><h3>主要結果領域</h3>'
    + (domainRows || '<p>沒有命中文本。</p>') + '</div>';
}

function renderRankComparison(primary, secondary, topK) {
  if (!primary.results.length && !secondary.results.length) {
    return '<p>兩種方法都沒有找到符合的文本。</p>';
  }

  const primaryRanks = new Map(primary.results.map(doc => [doc.doc_id, doc.rank]));
  const secondaryRanks = new Map(secondary.results.map(doc => [doc.doc_id, doc.rank]));
  const documents = primary.results.concat(secondary.results.filter(doc => !primaryRanks.has(doc.doc_id)));
  const rows = documents.map(doc => {
    const from = primaryRanks.get(doc.doc_id);
    const to = secondaryRanks.get(doc.doc_id);
    let change = '只在主要方法';
    let direction = '';
    if (from === undefined) change = '只在比較方法';
    else if (to !== undefined) {
      const delta = from - to;
      change = delta === 0 ? '持平' : (delta > 0 ? '升 ' : '降 ') + Math.abs(delta);
      direction = delta > 0 ? 'rank-up' : delta < 0 ? 'rank-down' : '';
    }
    return '<tr><th scope="row"><button class="text-button" data-doc="' + esc(doc.doc_id)
      + '">' + documentTitle(doc) + '</button></th><td>' + (from ?? '—')
      + '</td><td>' + (to ?? '—') + '</td><td class="' + direction + '">' + change + '</td></tr>';
  }).join('');
  const additions = [primary, secondary].filter(method => method.expanded_terms.length).map(method =>
    '<p class="rank-addition">' + esc(methodLabels[method.method] ?? method.method) + '加入：'
    + method.expanded_terms.map(esc).join('、') + '</p>').join('');
  return additions + '<div class="rank-scroll" tabindex="0" role="region" aria-label="條文名次表">'
    + '<table class="rank-table"><caption>前 ' + topK
    + ' 名（— 表示未列入），升降以主要方法為起點</caption>'
    + '<thead><tr><th scope="col">條文</th><th scope="col">' + esc(methodLabels[primary.method] ?? primary.method)
    + '</th><th scope="col">' + esc(methodLabels[secondary.method] ?? secondary.method)
    + '</th><th scope="col">變化</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
}

function renderSearch() {
  if (!searchComparison) return;
  const {methods, top_k: topK} = searchComparison;
  const primary = methods.find(item => item.method === $('#search-method').value);
  const secondary = methods.find(item => item.method === $('#comparison-method').value);
  $('#search-status').textContent = primary.expanded_terms.length
    ? '加入的法律詞組：' + primary.expanded_terms.join('、') : '';
  $('#result-count').textContent = primary.results.length + (primary.exact_reference ? ' 筆結果（依條號直查）' : ' 筆結果');
  $('#results').innerHTML = primary.results.length ? primary.results.map(searchCard).join('')
    : '<div class="empty"><h3>找不到符合的文本</h3><p>請試試其他關鍵字，或選擇全部領域。</p></div>';
  const expansions = methods.flatMap(method => method.expanded_terms);
  const related = [primary, ...methods.filter(item => item !== primary)]
    .flatMap(method => method.suggestions.map(suggestion => suggestion.phrase));
  suggestionTerms = [...new Set([...expansions, ...related])]
    .filter(term => !searchComparison.query.includes(term)).slice(0, 7);
  renderRefinements();
  $('#query-analysis').innerHTML = renderQueryAnalysis(primary, searchComparison);
  $('#rank-comparison').innerHTML = renderRankComparison(primary, secondary, topK);
}

function syncComparisonMethod() {
  const primary = $('#search-method').value;
  const comparison = $('#comparison-method');
  for (const option of comparison.options) option.disabled = option.value === primary;
  if (comparison.value === primary) {
    comparison.value = [...comparison.options].find(option => !option.disabled).value;
  }
}

function updateSearchMethods(methods, semanticStatus) {
  for (const selector of ['#search-method', '#comparison-method']) {
    const select = $(selector);
    const previous = select.value;
    if ([...select.options].map(option => option.value).join() !== methods.join()) {
      select.replaceChildren(...methods.map(method => new Option(methodLabels[method] ?? method, method)));
      if (methods.includes(previous)) select.value = previous;
    }
    select.disabled = false;
  }
  syncComparisonMethod();
  const status = $('#semantic-status');
  status.hidden = !semanticStatus;
  status.textContent = semanticStatus ? semanticStatus + ' E5 與 RRF 即時搜尋需啟用本機模型。研究頁可查看已存排名。' : '';
}

async function search(query, terms = []) {
  if (!meta) return;
  query = query.trim();
  if (!query) {
    $('#query').focus();
    return;
  }
  const seq = ++searchSeq;
  if (searchState?.query !== query) suggestionTerms = [];
  searchState = {query, terms};
  $('#query').value = query;
  navigate('search');
  searchComparison = null;
  $('#search-status').textContent = '搜尋中…';
  $('#result-count').textContent = '';
  $('#results').replaceChildren();
  renderRefinements();
  $('#rank-comparison').textContent = '正在整理名次…';
  $('#query-analysis').textContent = '等待搜尋結果…';

  try {
    const params = new URLSearchParams({
      query, corpus_id: meta.corpus_id, top_k: $('#top-k').value,
      domain: $('#domain').value,
    });
    terms.forEach(term => params.append('term', term));
    const data = await api('/search/compare', params);
    if (seq !== searchSeq) return;
    updateSearchMethods(data.methods.map(row => row.method), data.semantic_status);
    searchComparison = data;
    searchState.terms = data.refinement_terms;
    renderSearch();
  } catch (error) {
    if (seq !== searchSeq) return;
    showError($('#search-status'), error.message);
    $('#result-count').textContent = '查詢未完成';
    $('#rank-comparison').textContent = '請重新搜尋以比較名次。';
    $('#query-analysis').textContent = '搜尋完成後顯示。';
  }
}

function highlightRanges(text, ranges) {
  // API offsets count Unicode code points. JS strings use UTF-16 code units.
  const chars = Array.from(text);
  let cursor = 0;
  const pieces = [];
  for (const {start, end} of ranges) {
    pieces.push(esc(chars.slice(cursor, start).join('')));
    pieces.push('<mark>' + esc(chars.slice(start, end).join('')) + '</mark>');
    cursor = end;
  }
  pieces.push(esc(chars.slice(cursor).join('')));
  return pieces.join('');
}

async function openDocument(id) {
  const seq = ++documentSeq;
  const dialog = $('#document-dialog');
  const content = $('#document-content');
  content.textContent = '載入原文中…';
  if (!dialog.open) dialog.showModal();
  try {
    const doc = await api('/documents/' + encodeURIComponent(id), {corpus_id: meta.corpus_id});
    if (seq !== documentSeq || !dialog.open) return;
    const date = doc.retrieved_at && new Date(doc.retrieved_at);
    const retrieved = date && Number.isFinite(date.getTime())
      ? new Intl.DateTimeFormat('sv-SE', {timeZone: 'Asia/Taipei', dateStyle: 'short'}).format(date) : '未提供';
    const version = doc.law_version_date?.replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
    content.innerHTML = '<h2>' + documentTitle(doc) + '</h2>' + pendingEffectivity(doc)
      + '<div class="full-text">' + esc(doc.text) + '</div><p>' + sourceLink(doc.source_url) + '</p>'
      + '<details class="source-note"' + (doc.effective_note ? ' open' : '')
      + '><summary>法規版本與施行資訊</summary><p>法規異動日期：'
      + esc(version || '未提供') + '<br>資料擷取日期：' + esc(retrieved)
      + '<br>適用版本請依官方來源核對。</p><p>'
      + esc(doc.effective_note || '來源未另提供施行註記。') + '</p></details>';
  } catch (error) {
    if (seq === documentSeq && dialog.open) showError(content, error.message);
  }
}

document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.page) navigate(button.dataset.page);
  if (button.dataset.query !== undefined) search(button.dataset.query);
  if (button.dataset.refinement !== undefined && searchState && !button.disabled) {
    const term = button.dataset.refinement;
    const terms = searchState.terms.includes(term) ? searchState.terms.filter(item => item !== term)
      : [...searchState.terms, term];
    search(searchState.query, terms);
  }
  if (button.dataset.phrase !== undefined) {
    const focus = button.hasAttribute('data-graph-node') ? '#phrase-graph-title' : '#phrase-summary-title';
    phraseExplorer.open(button.dataset.phrase, {focus, newRoot: !button.closest('#phrase-result')});
  }
  if (button.dataset.doc) openDocument(button.dataset.doc);
});

function submitSearch() {
  const query = $('#query').value.trim();
  search(query, query === searchState?.query ? searchState.terms : []);
}

$('#search-form').addEventListener('submit', event => {
  event.preventDefault();
  submitSearch();
});
$('#query').addEventListener('input', updateRefinementControls);
$('#clear-query').addEventListener('click', () => {
  searchSeq++;
  searchComparison = null;
  searchState = null;
  suggestionTerms = [];
  $('#query').value = '';
  $('#search-status').textContent = '';
  $('#result-count').textContent = '等待查詢';
  $('#results').innerHTML = '<div class="empty"><h3>先提出一個問題</h3><p>輸入生活情境，或點選上方範例開始。</p></div>';
  $('#rank-comparison').innerHTML = '<p class="subtle">搜尋後可比較兩種方法的結果。</p>';
  $('#query-analysis').innerHTML = '<p class="subtle">搜尋後顯示查詢詞組與結果領域。</p>';
  renderRefinements();
  $('#query').focus();
});
$('#jump-to-comparison').addEventListener('click', () => {
  const heading = $('#comparison-title');
  heading.scrollIntoView({block: 'start'});
  heading.focus({preventScroll: true});
});
$('#close-dialog').addEventListener('click', () => $('#document-dialog').close());
window.addEventListener('hashchange', routePage);
$('#search-method').addEventListener('change', () => {
  syncComparisonMethod();
  renderSearch();
});
$('#comparison-method').addEventListener('change', renderSearch);
for (const selector of ['#domain', '#top-k']) {
  $(selector).addEventListener('change', () => {
    if ($('#query').value.trim()) submitSearch();
  });
}

async function init() {
  try {
    meta = await api('/meta');
    updateSearchMethods(meta.search_methods, meta.semantic_status);
    $('#domain-counts').innerHTML = meta.domains.map(domain =>
      '<div class="domain-meter"><span>' + esc(domain) + '</span><i></i><span>'
      + meta.domain_counts[domain] + ' 筆</span></div>').join('');
    $('#corpus-summary').hidden = false;
    $('#domain').insertAdjacentHTML('beforeend', meta.domains.map(domain =>
      '<option>' + esc(domain) + '</option>').join(''));
    phraseExplorer.initialize(meta);
    routePage();
  } catch (error) {
    $('#global-error').hidden = false;
    $('#global-error').textContent = '啟動失敗：' + error.message + '。請重新整理後再試。';
  }
}

init();

function civilTopic(doc) {
  if (doc.law_name !== '民法') return '';
  const n = parseInt(doc.doc_id.split('_').pop(), 10);
  if (n >= 464 && n <= 473) return ' · 使用借貸';
  if (n >= 474 && n <= 481) return ' · 消費借貸（借錢等）';
  if (n >= 490 && n <= 514 && !(n === 514 && doc.doc_id.includes('-'))) return ' · 承攬（裝修等）';
  if (n >= 528 && n <= 552) return ' · 委任';
  return '';
}
