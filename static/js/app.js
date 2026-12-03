// Shared helpers: CSRF-protected fetch, toasts, persisted reminder banner, mobile menu.
const CSRF = document.querySelector('meta[name="csrf-token"]')?.content || '';

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF },
    body: JSON.stringify(body || {}),
  });
  let data = {};
  try { data = await res.json(); } catch (e) { /* non-JSON error */ }
  if (res.status === 401) { window.location = '/login'; throw new Error('Session expired'); }
  if (!res.ok) throw new Error(data.error || 'Request failed (' + res.status + ')');
  return data;
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function toast(message, type) {
  const box = document.getElementById('toasts');
  if (!box) return;
  const t = document.createElement('div');
  t.className = 'toast' + (type === 'error' ? ' error' : '');
  t.textContent = message;
  box.appendChild(t);
  setTimeout(() => t.remove(), type === 'error' ? 7000 : 9000);
}

// A reminder created by an action survives the reload so it stays visible.
function rememberReminder(msg) { sessionStorage.setItem('cs_reminder', msg); }

document.addEventListener('DOMContentLoaded', () => {
  const msg = sessionStorage.getItem('cs_reminder');
  if (msg) {
    sessionStorage.removeItem('cs_reminder');
    toast(msg);
    const holder = document.getElementById('reminder-banner');
    if (holder) {
      holder.innerHTML = '<div class="alert warn"><button class="close" aria-label="Dismiss">×</button>🔔 ' + esc(msg) + '</div>';
      holder.querySelector('.close').onclick = () => holder.innerHTML = '';
    }
  }
  const menu = document.getElementById('menu-btn');
  if (menu) menu.onclick = () => document.getElementById('sidebar').classList.toggle('open');
});

// Renders a priority suggestion (explanation, rule, evidence, missing info). All values escaped.
function renderSuggestion(s) {
  const ev = s.evidence || { guidelines: [], similar_count: 0 };
  const guides = ev.guidelines.map(g => '<li>' + esc(g.source_type) + ': ' + esc(g.title) + (g.is_sample ? ' <span class="tag-sample">SAMPLE</span>' : '') + '</li>').join('');
  const missing = s.missing_info.length
    ? '<div><strong>More information needed:</strong><ul>' + s.missing_info.map(m => '<li>' + esc(m) + '</li>').join('') + '</ul></div>' : '';
  return '<div class="sugg">'
    + '<div><span class="badge ' + esc(s.priority) + '">' + esc(s.priority) + ' · ' + esc(s.label) + '</span> <strong>' + esc(s.attention) + '</strong></div>'
    + '<div style="margin-top:.4rem"><strong>Category:</strong> ' + esc(s.category) + '</div>'
    + '<div><strong>Why:</strong> ' + esc(s.explanation) + '</div>'
    + '<div><strong>Rule applied:</strong> ' + esc(s.rule) + '</div>'
    + '<div><strong>Next action:</strong> ' + esc(s.next_action) + '</div>'
    + missing
    + '<div class="small muted" style="margin-top:.4rem"><strong>Supporting information:</strong> '
    + (ev.similar_count ? ev.similar_count + ' record(s) in the database share this category and priority' + (ev.similar_sample ? ' (includes SAMPLE data)' : '') + '. ' : 'No similar records in the database yet. ')
    + (guides ? '<ul>' + guides + '</ul>' : 'No matching guideline stored.') + '</div>'
    + '<div class="small muted">Suggestion only. You can override it with a recorded reason.</div>'
    + '</div>';
}
