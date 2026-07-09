"use strict";

// Point this at wherever your Flask backend is running.
const API_BASE = "http://localhost:5000/api";

let books = [];
let members = [];
let loans = [];

function fmtDate(iso){
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString(undefined, { month:'short', day:'numeric', year:'numeric' });
}
function todayISO(){ return new Date().toISOString().slice(0,10); }
function escapeHTML(str){
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

// ---------------- Toast ----------------
let toastTimer;
function showToast(msg){
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(()=> el.classList.remove('show'), 2800);
}

// ---------------- API helper ----------------
async function api(path, options = {}){
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let body = null;
  try { body = await res.json(); } catch(e) { /* no body */ }
  if(!res.ok){
    throw new Error((body && body.error) || `Request failed (${res.status})`);
  }
  return body;
}

// ---------------- Tabs ----------------
const tabs = ['catalog','members','desk'];
tabs.forEach(name=>{
  document.getElementById('tab-'+name).addEventListener('click', ()=>{
    tabs.forEach(n=>{
      document.getElementById('tab-'+n).setAttribute('aria-selected', n===name ? 'true':'false');
      document.getElementById('panel-'+n).classList.toggle('active', n===name);
    });
  });
});

// ---------------- Add-book form ----------------
const bookForm = document.getElementById('form-add-book');
document.getElementById('toggle-add-book').addEventListener('click', ()=>{
  bookForm.classList.toggle('open');
});
document.getElementById('cancel-add-book').addEventListener('click', ()=>{
  bookForm.classList.remove('open'); bookForm.reset();
});
bookForm.addEventListener('submit', async (e)=>{
  e.preventDefault();
  const title = document.getElementById('new-book-title').value.trim();
  const author = document.getElementById('new-book-author').value.trim();
  const copies = parseInt(document.getElementById('new-book-copies').value,10) || 1;
  if(!title || !author) return;
  try{
    const book = await api('/books', { method:'POST', body: JSON.stringify({ title, author, copies }) });
    bookForm.reset(); bookForm.classList.remove('open');
    showToast(`Added "${book.title}" to the catalog.`);
    await refreshAll();
  }catch(err){ showToast(err.message); }
});

// ---------------- Add-member form ----------------
const memberForm = document.getElementById('form-add-member');
document.getElementById('toggle-add-member').addEventListener('click', ()=>{
  memberForm.classList.toggle('open');
});
document.getElementById('cancel-add-member').addEventListener('click', ()=>{
  memberForm.classList.remove('open'); memberForm.reset();
});
memberForm.addEventListener('submit', async (e)=>{
  e.preventDefault();
  const name = document.getElementById('new-member-name').value.trim();
  const email = document.getElementById('new-member-email').value.trim();
  if(!name || !email) return;
  try{
    const member = await api('/members', { method:'POST', body: JSON.stringify({ name, email }) });
    memberForm.reset(); memberForm.classList.remove('open');
    showToast(`Registered ${member.name}.`);
    await refreshAll();
  }catch(err){ showToast(err.message); }
});

// ---------------- Search ----------------
let searchDebounce;
document.getElementById('book-search').addEventListener('input', ()=>{
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(async ()=>{
    const q = document.getElementById('book-search').value.trim();
    try{
      books = await api(`/books${q ? '?q='+encodeURIComponent(q) : ''}`);
      renderBooks();
    }catch(err){ showToast(err.message); }
  }, 200);
});

// ---------------- Delete handlers (event delegation) ----------------
document.getElementById('book-grid').addEventListener('click', async (e)=>{
  const btn = e.target.closest('button[data-remove-book]');
  if(!btn) return;
  const id = parseInt(btn.getAttribute('data-remove-book'),10);
  try{
    await api(`/books/${id}`, { method:'DELETE' });
    showToast('Book removed.');
    await refreshAll();
  }catch(err){ showToast(err.message); }
});

document.getElementById('member-grid').addEventListener('click', async (e)=>{
  const btn = e.target.closest('button[data-remove-member]');
  if(!btn) return;
  const id = parseInt(btn.getAttribute('data-remove-member'),10);
  try{
    await api(`/members/${id}`, { method:'DELETE' });
    showToast('Member removed.');
    await refreshAll();
  }catch(err){ showToast(err.message); }
});

// ---------------- Issue / Return ----------------
document.getElementById('form-issue').addEventListener('submit', async (e)=>{
  e.preventDefault();
  const bookId = parseInt(document.getElementById('issue-book').value,10);
  const memberId = parseInt(document.getElementById('issue-member').value,10);
  const resultEl = document.getElementById('issue-result');
  if(!bookId || !memberId){ showToast('Pick a book and a member.'); return; }

  try{
    const loan = await api('/loans', { method:'POST', body: JSON.stringify({ book_id: bookId, member_id: memberId }) });
    resultEl.innerHTML = `
      <div class="stamp-card">
        <span class="stamp ok">ISSUED</span>
        <p class="title">${escapeHTML(loan.book_title)}</p>
        <p class="who">to ${escapeHTML(loan.member_name)}</p>
        <div class="due-row"><span>Due back</span><span class="due-date">${fmtDate(loan.due_date)}</span></div>
      </div>`;
    showToast(`Issued "${loan.book_title}" to ${loan.member_name}.`);
    await refreshAll();
  }catch(err){ showToast(err.message); }
});

document.getElementById('form-return').addEventListener('submit', async (e)=>{
  e.preventDefault();
  const loanId = parseInt(document.getElementById('return-loan').value,10);
  const resultEl = document.getElementById('return-result');
  if(!loanId){ showToast('Select a loan to return.'); return; }

  try{
    const result = await api(`/loans/${loanId}/return`, { method:'POST' });
    resultEl.innerHTML = `
      <div class="stamp-card">
        <span class="stamp ok">RETURNED</span>
        <p class="title">${escapeHTML(result.book_title || 'Unknown title')}</p>
        <p class="who">from ${escapeHTML(result.member_name || 'Unknown member')}</p>
        <div class="due-row"><span>Returned</span><span class="due-date">${fmtDate(result.return_date)}</span></div>
      </div>`;
    showToast('Thanks — book marked as returned.');
    await refreshAll();
  }catch(err){ showToast(err.message); }
});

// ---------------- Render ----------------
function renderBooks(){
  const grid = document.getElementById('book-grid');
  const sorted = [...books].sort((a,b)=>a.title.localeCompare(b.title));
  document.getElementById('catalog-count').textContent = `${books.length} title${books.length===1?'':'s'}`;

  if(sorted.length===0){
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">The shelves are empty — add the first book.</div>`;
    return;
  }
  grid.innerHTML = sorted.map(b=>`
    <article class="index-card ${b.copies_available<=0 ? 'out-of-stock':''}">
      <h3>${escapeHTML(b.title)}</h3>
      <p class="by">${escapeHTML(b.author)}</p>
      <div class="meta">
        <span class="id-tag">#${String(b.id).padStart(3,'0')}</span>
        <span class="status-pill ${b.copies_available<=0?'empty':''}">${b.copies_available}/${b.copies_total} on shelf</span>
      </div>
      <div class="row-actions">
        <button class="btn danger small" data-remove-book="${b.id}">Remove</button>
      </div>
    </article>
  `).join('');
}

function renderMembers(){
  const grid = document.getElementById('member-grid');
  document.getElementById('member-count').textContent = `${members.length} member${members.length===1?'':'s'}`;
  if(members.length===0){
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No members yet. Register the first one.</div>`;
    return;
  }
  grid.innerHTML = members.map(m=>`
    <article class="index-card">
      <h3>${escapeHTML(m.name)}</h3>
      <p class="by">${escapeHTML(m.email)}</p>
      <div class="meta"><span class="id-tag">#${String(m.id).padStart(3,'0')}</span></div>
      <div class="row-actions">
        <button class="btn danger small" data-remove-member="${m.id}">Remove</button>
      </div>
    </article>
  `).join('');
}

function renderDeskSelects(){
  const bookSel = document.getElementById('issue-book');
  const memberSel = document.getElementById('issue-member');
  const returnSel = document.getElementById('return-loan');

  const availableBooks = books.filter(b=>b.copies_available>0);
  bookSel.innerHTML = availableBooks.length
    ? availableBooks.map(b=>`<option value="${b.id}">${escapeHTML(b.title)} (${b.copies_available} left)</option>`).join('')
    : `<option value="">No books available</option>`;

  memberSel.innerHTML = members.length
    ? members.map(m=>`<option value="${m.id}">${escapeHTML(m.name)}</option>`).join('')
    : `<option value="">No members registered</option>`;

  returnSel.innerHTML = loans.length
    ? loans.map(l=>`<option value="${l.id}">${escapeHTML(l.book_title)} — ${escapeHTML(l.member_name)}</option>`).join('')
    : `<option value="">No active loans</option>`;
}

function renderLoanList(){
  const listEl = document.getElementById('loan-list');
  document.getElementById('loan-count').textContent = `${loans.length} active loan${loans.length===1?'':'s'}`;
  if(loans.length===0){
    listEl.innerHTML = `<div class="empty-state">Nothing checked out right now.</div>`;
    return;
  }
  const today = todayISO();
  listEl.innerHTML = loans.map(l=>{
    const overdue = l.due_date < today;
    return `
      <div class="stamp-card">
        <span class="stamp ${overdue?'':'ok'}">${overdue ? 'OVERDUE' : 'OUT'}</span>
        <p class="title">${escapeHTML(l.book_title)}</p>
        <p class="who">${escapeHTML(l.member_name)} · issued ${fmtDate(l.issue_date)}</p>
        <div class="due-row"><span>Due back</span><span class="due-date">${fmtDate(l.due_date)}</span></div>
      </div>`;
  }).join('');
}

async function refreshAll(){
  try{
    [books, members, loans] = await Promise.all([
      api('/books'),
      api('/members'),
      api('/loans'),
    ]);
    renderBooks();
    renderMembers();
    renderDeskSelects();
    renderLoanList();
  }catch(err){
    showToast("Can't reach the backend — is it running on port 5000?");
  }
}

refreshAll();
