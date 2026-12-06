const $ = selector => document.querySelector(selector);
const number = new Intl.NumberFormat('zh-TW');
const defaultTerm = '租賃契約';
const trailLimit = 12;
const documentBatch = 3;

export function createPhraseExplorer({api, esc, documentTitle, documentActions, highlightRanges, showError, showPage}) {
  let meta;
  let trail = [];
  let profile;
  let phraseRequest = 0;
  let evidenceRequest = 0;
  let evidenceCandidate;
  let evidenceRows = [];

  function termButton(term, label = term, className = 'text-button') {
    return '<button type="button" class="' + className + '" data-phrase="' + esc(term) + '">'
      + esc(label) + '</button>';
  }

  function renderTrail() {
    const container = $('#phrase-history');
    container.hidden = trail.length < 2;
    const crumbs = trail.map((term, index) =>
      index === trail.length - 1 ? '<strong aria-current="location">' + esc(term) + '</strong>'
        : '<button type="button" class="text-button" data-trail-index="' + index + '">'
          + esc(term) + '</button>');
    container.innerHTML = trail.length < 2 ? '' :
      '<button type="button" class="outline-button" data-trail-index="' + (trail.length - 2)
      + '">← 上一個詞</button><span class="subtle">探索路徑</span>'
      + crumbs.join('<span aria-hidden="true">›</span>');
  }

  function renderSummary(data) {
    const cards = [
      ['總出現次數 f(p)', data.frequency], ['命中文本 df(p)', data.df],
      ['詞組長度', data.length], ['相關法條數', data.article_count],
    ];
    const statistics = cards.map(([label, value]) => '<div><dt>' + label
      + '</dt><dd>' + number.format(value) + '</dd></div>').join('');
    const domains = Object.entries(data.domain_counts).sort((a, b) => b[1] - a[1])
      .map(([domain, count]) => esc(domain) + ' ' + number.format(count));
    $('#phrase-summary-content').innerHTML = '<p class="phrase-name">' + esc(data.phrase)
      + '</p><dl class="summary-grid">' + statistics + '</dl>'
      + '<p class="subtle">涵蓋 ' + (100 * data.df / meta.document_count).toFixed(1)
      + '% 的語料' + (data.contract_rule_count ? ' · 含 ' + data.contract_rule_count + ' 份契約規範' : '')
      + (data.administrative_rule_count ? ' · 含 ' + data.administrative_rule_count + ' 份行政規則' : '')
      + '</p>' + (domains.length ? '<p class="subtle">領域分布 ' + domains.join(' · ') + '</p>' : '');
  }

  function quote(context) {
    return '<div class="quote">' + highlightRanges(context.text, [
      {start: context.match_start, end: context.match_end},
    ]) + '</div>';
  }

  function quoteGroup(contexts, count) {
    const [first, ...others] = contexts;
    const more = others.length ? '<details class="more-quotations"><summary>展開其他 '
      + others.length + ' 個片段</summary>' + others.map(quote).join('') + '</details>' : '';
    return quote(first) + more + (count > contexts.length
      ? '<p class="subtle">其餘命中可在全文查看。</p>' : '');
  }

  function documentCard(doc) {
    const type = doc.document_type === 'contract_rule' ? '契約規範' : doc.domain;
    return '<article class="result-card phrase-document-card" tabindex="-1"><div class="result-card-top"><span class="domain-tag">'
      + esc(type) + '</span><span>出現 ' + doc.tf + ' 次</span></div><h3>' + documentTitle(doc) + '</h3>'
      + quoteGroup(doc.contexts, doc.tf) + documentActions(doc) + '</article>';
  }

  function evidenceCard(doc) {
    const matches = doc.matches.map(match => '<p class="evidence-label">「' + esc(match.phrase)
      + '」<span class="subtle"> · ' + match.positions.length + ' 次</span></p>'
      + quoteGroup(match.contexts.slice(0, 3), match.positions.length));
    return '<article class="evidence-card" tabindex="-1"><h4>' + documentTitle(doc) + '</h4>'
      + matches.join('') + documentActions(doc) + '</article>';
  }

  function appendCards(selector, moreSelector, rows, renderCard, focus = false) {
    const container = $(selector);
    const offset = container.children.length;
    container.insertAdjacentHTML('beforeend', rows.slice(offset, offset + documentBatch).map(renderCard).join(''));
    const count = container.children.length;
    $(moreSelector).hidden = count >= rows.length;
    if (focus) container.children[offset]?.focus();
    return count;
  }

  function showDocuments(focus = false) {
    const count = appendCards('#phrase-documents', '#more-phrase-documents', profile.documents, documentCard, focus);
    $('#phrase-document-count').textContent = '顯示 ' + count + '／' + profile.df + ' · 依出現次數排序';
  }

  function renderGraph(data) {
    const relations = data.related_terms;
    $('#graph-instructions').hidden = !relations.length;
    if (!relations.length) {
      $('#phrase-graph').innerHTML = '<div class="empty"><p>本次命中的文本沒有包含其他種子詞。</p></div>';
      return;
    }
    // The CSS graph uses a fixed 6:5 aspect ratio, so edge angles use physical coordinates.
    const edges = [];
    const nodes = [];
    const linkButtons = [];
    const position = (x, y) => 'left:' + (50 + x).toFixed(3) + '%;top:' + (50 + y).toFixed(3) + '%';
    for (const [index, relation] of relations.entries()) {
      const angle = -Math.PI / 2 + index * 2 * Math.PI / relations.length;
      const x = Math.cos(angle) * 37;
      const y = Math.sin(angle) * 37;
      const width = Math.hypot(x, y / 1.2);
      const rotation = Math.atan2(y / 1.2, x) * 180 / Math.PI;
      const term = esc(relation.phrase);
      edges.push('<span aria-hidden="true" class="graph-line" data-relation-line="' + term
        + '" style="width:' + width.toFixed(3)
        + '%;transform:rotate(' + rotation.toFixed(3) + 'deg)"></span>');
      nodes.push('<button type="button" class="graph-node" style="' + position(x, y)
        + '" data-phrase="' + term + '" data-graph-node aria-label="探索' + term + '">' + term + '</button>');
      linkButtons.push('<button type="button" class="graph-link" style="' + position(x * .61, y * .61)
        + '" data-relation="' + term + '" aria-pressed="false" aria-label="查看' + esc(data.phrase) + '與'
        + term + '共同出現的' + relation.cooccurrence_df + '份文本">' + relation.cooccurrence_df + '</button>');
    }
    $('#phrase-graph').innerHTML = '<div class="phrase-graph" role="group" aria-label="以'
      + esc(data.phrase) + '為中心的共現圖">' + edges.join('')
      + '<span class="graph-center"><span>' + esc(data.phrase) + '</span></span>'
      + nodes.join('') + linkButtons.join('') + '</div>'
      + '<p class="graph-note subtle">線上的數字是兩詞同時出現的文本數，包含字串重疊的情況。</p>';
  }

  function renderStatistics(data) {
    const values = [
      ['PMI', data.statistics.pmi],
      ['左邊界熵', data.statistics.left_entropy],
      ['右邊界熵', data.statistics.right_entropy],
      ['領域 IDF', data.statistics.domain_idf],
      ['候選品質分數', data.statistics.quality_score],
    ];
    const rows = values.map(([label, value]) => '<div><dt>' + label + '</dt><dd>'
      + (value === null ? '—' : value.toFixed(2)) + '</dd></div>');
    $('#phrase-statistics').innerHTML = '<dl class="feature-list">' + rows.join('') + '</dl>'
      + (data.statistics.quality_score === null ? '<p class="subtle">此詞未出現在 B 組候選清單。</p>' : '');
  }

  function renderContexts(data) {
    $('#phrase-contexts').innerHTML = data.common_contexts.length
      ? '<p class="subtle">依次數排列的原文相鄰片段。</p><div class="suggestion-chips">'
        + data.common_contexts.map(item =>
          termButton(item.phrase, item.phrase + ' · ' + item.frequency + ' 次', 'suggestion-chip')).join('') + '</div>'
      : '<p class="subtle">沒有至少出現兩次的相鄰搭配。</p>';
  }

  function renderDirections(data) {
    const directions = data.related_terms.slice(0, 3).map(relation =>
      '<li>' + termButton(relation.phrase, relation.phrase)
      + '<button type="button" class="text-button evidence-trigger" data-relation="' + esc(relation.phrase)
      + '" aria-pressed="false">看 ' + relation.cooccurrence_df + ' 份共現文本</button></li>');
    $('#phrase-directions').innerHTML = (directions.length ? '<ul class="direction-list">' + directions.join('') + '</ul>' : '')
      + '<button type="button" class="text-button" data-query="' + esc(data.phrase)
      + '">用「' + esc(data.phrase) + '」搜尋法條 ↗</button>';
  }

  function renderEmpty(data) {
    const reasons = {colloquial_mapping: '口語對照', substring: '包含相同字串', similar_text: '文字相近'};
    const near = data.nearby_phrases.map(item => termButton(item.phrase,
      item.phrase + ' · ' + item.df + ' 份文本（' + reasons[item.reason] + '）', 'suggestion-chip'));
    $('#phrase-empty').innerHTML = '<h2>收錄文本中未出現「' + esc(data.phrase)
      + '」</h2><p class="subtle">請試較短的詞組或較常見的法律用語。</p>'
      + (near.length ? '<h3>可以試試</h3><div class="suggestion-chips">' + near.join('') + '</div>' : '');
  }

  function updateEvidenceControls() {
    for (const button of $('#phrase-result').querySelectorAll('[data-relation]')) {
      button.setAttribute('aria-pressed', button.dataset.relation === evidenceCandidate);
    }
    for (const line of $('#phrase-graph').querySelectorAll('[data-relation-line]')) {
      line.classList.toggle('selected', line.dataset.relationLine === evidenceCandidate);
    }
  }

  function closeEvidence(restoreFocus = false) {
    const candidate = evidenceCandidate;
    evidenceRequest++;
    evidenceCandidate = undefined;
    evidenceRows = [];
    $('#phrase-evidence').hidden = true;
    $('#phrase-evidence-documents').replaceChildren();
    $('#more-phrase-evidence').hidden = true;
    updateEvidenceControls();
    if (restoreFocus) {
      const origin = [...$('#phrase-graph').querySelectorAll('[data-relation]')]
        .find(button => button.dataset.relation === candidate);
      origin?.focus();
    }
  }

  async function openEvidence(candidate) {
    if (!profile || !profile.related_terms.some(row => row.phrase === candidate)) return;
    const term = profile.phrase;
    closeEvidence();
    const request = evidenceRequest;
    evidenceCandidate = candidate;
    updateEvidenceControls();
    $('#phrase-evidence').hidden = false;
    $('#phrase-evidence-title').textContent = '「' + term + '」與「' + candidate + '」';
    $('#phrase-evidence-title').focus();
    const status = $('#phrase-evidence-status');
    status.textContent = '讀取兩詞的共現證據…';
    try {
      const data = await api('/phrases/' + encodeURIComponent(term), {
        corpus_id: meta.corpus_id, candidate,
      });
      if (request !== evidenceRequest) return;
      const relation = data.related_terms[0];
      if (!relation) {
        status.textContent = '目前找不到兩詞共同出現的文本。';
        return;
      }
      evidenceRows = relation.evidence;
      status.textContent = '共 ' + relation.cooccurrence_df + ' 份文本。'
        + '「' + term + '」命中 ' + relation.term_df + ' 份，「' + candidate + '」命中 '
        + relation.phrase_df + ' 份。Jaccard（共現／聯集）' + relation.cooccurrence_df + ' / ' + relation.union_df
        + '（' + (relation.score * 100).toFixed(1) + '%）';
      appendCards('#phrase-evidence-documents', '#more-phrase-evidence', evidenceRows, evidenceCard);
    } catch (error) {
      if (request !== evidenceRequest) return;
      status.textContent = error.message + '。可再次點選連線重試。';
    }
  }

  function renderProfile(data) {
    renderSummary(data);
    $('#phrase-result').hidden = false;
    $('#phrase-empty').hidden = data.df > 0;
    $('#phrase-workspace').hidden = data.df === 0;
    if (!data.df) return renderEmpty(data);
    $('#phrase-documents').replaceChildren();
    showDocuments();
    renderGraph(data);
    renderStatistics(data);
    renderContexts(data);
    renderDirections(data);
  }

  async function open(term, {nextTrail, fromLocation = false, focus} = {}) {
    if (!meta) return;
    term = term.trim();
    if (!term || Array.from(term).length > 200) {
      $('#phrase-status').textContent = '請輸入 1～200 字的詞組。';
      return;
    }
    if (nextTrail) trail = nextTrail;
    else if (trail.at(-1) !== term) trail = [...trail, term].slice(-trailLimit);
    const hash = '#explore?' + new URLSearchParams({term});
    if (fromLocation || location.hash === hash) history.replaceState({phraseTrail: trail}, '', hash);
    else history.pushState({phraseTrail: trail}, '', hash);
    showPage('explore');
    $('#phrase-input').value = term;
    $('#clear-phrase').hidden = false;
    renderTrail();
    if (profile?.phrase === term) {
      $('#phrase-status').textContent = '';
      if (focus) $(focus).focus();
      return;
    }
    const request = ++phraseRequest;
    profile = undefined;
    closeEvidence();
    $('#phrase-result').hidden = true;
    $('#phrase-summary-content').innerHTML = '<p class="subtle">正在讀取詞組摘要…</p>';
    $('#phrase-status').textContent = '正在查詢「' + term + '」…';
    try {
      const data = await api('/phrases/' + encodeURIComponent(term), {
        corpus_id: meta.corpus_id, profile: '1',
      });
      if (request !== phraseRequest) return;
      profile = data;
      renderProfile(data);
      $('#phrase-status').innerHTML = '<span class="sr-only">已查詢「' + esc(data.phrase) + '」，命中 '
        + data.df + ' 份文本。</span>';
      if (focus) {
        const target = data.df ? $(focus) : $('#phrase-summary-title');
        target.focus();
      }
    } catch (error) {
      if (request !== phraseRequest) return;
      profile = undefined;
      $('#phrase-result').hidden = true;
      $('#phrase-summary-content').innerHTML = '<p class="subtle">尚未取得詞組資料。</p>';
      showError($('#phrase-status'), error.message);
    }
  }

  function openRoute(hashQuery) {
    const term = new URLSearchParams(hashQuery).get('term')?.trim() || trail.at(-1) || defaultTerm;
    const safeTerm = Array.from(term).length > 200 ? defaultTerm : term;
    const saved = history.state?.phraseTrail;
    const nextTrail = Array.isArray(saved) && saved.at(-1) === safeTerm ? saved : [safeTerm];
    open(safeTerm, {nextTrail, fromLocation: true});
  }

  function initialize(metadata) {
    meta = metadata;
    $('#phrase-seeds').innerHTML = '<span>試試看</span>'
      + [defaultTerm, '修繕', '押金', '工作時間', '個人資料', '定型化契約', '駕駛人',
        '侵權行為', '出賣人', '承攬人', '共有物', '扶養義務', '遺囑'].map(term =>
        termButton(term, term, 'suggestion-chip')).join('');
    $('#phrase-form').addEventListener('submit', event => {
      event.preventDefault();
      open($('#phrase-input').value, {focus: '#phrase-summary-title'});
    });
    $('#phrase-input').addEventListener('input', event => {
      $('#clear-phrase').hidden = !event.target.value;
    });
    $('#clear-phrase').addEventListener('click', () => {
      $('#phrase-input').value = '';
      $('#clear-phrase').hidden = true;
      $('#phrase-input').focus();
    });
    $('#phrase-history').addEventListener('click', event => {
      const button = event.target.closest('[data-trail-index]');
      if (!button) return;
      const index = Number(button.dataset.trailIndex);
      open(trail[index], {nextTrail: trail.slice(0, index + 1), focus: '#phrase-summary-title'});
    });
    $('#phrase-result').addEventListener('click', event => {
      const edge = event.target.closest('[data-relation], [data-relation-line]');
      if (edge) openEvidence(edge.dataset.relation ?? edge.dataset.relationLine);
    });
    $('#jump-to-graph').addEventListener('click', () => {
      const heading = $('#phrase-graph-title');
      heading.scrollIntoView({block: 'start'});
      heading.focus({preventScroll: true});
    });
    $('#close-phrase-evidence').addEventListener('click', () => closeEvidence(true));
    $('#more-phrase-documents').addEventListener('click', () => showDocuments(true));
    $('#more-phrase-evidence').addEventListener('click', () => appendCards(
      '#phrase-evidence-documents', '#more-phrase-evidence', evidenceRows, evidenceCard, true));
  }

  return {initialize, open, openRoute, currentTerm: () => trail.at(-1) || defaultTerm};
}
