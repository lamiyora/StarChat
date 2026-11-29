const $ = id => document.getElementById(id);
const token = sessionStorage.getItem('ezchat_token');
if (!token) location.replace('/login');
const socket = io({ auth: { token } });

// view: {type:'text'|'forum'|'social', id, name, post?}
const state = { me: null, serverId: 1, info: null, social: [], view: null, unread: new Map() };
let viewSeq = 0;

// 一律用 textContent 建立元素，避免 XSS
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
}
const btn = (label, onclick, className = '') => el('button', { type: 'button', textContent: label, className, onclick: () => Promise.resolve(onclick()).catch(report) });
function report(error) {
  $('toast').textContent = error.message || String(error);
  $('toast').hidden = false;
  clearTimeout(report.timer);
  report.timer = setTimeout(() => ($('toast').hidden = true), 3500);
}
function call(event, data = {}) {
  return new Promise((resolve, reject) => socket.timeout(6000).emit(event, data,
    (err, r) => err || !r?.ok ? reject(Error(r?.error || '連線逾時')) : resolve(r)));
}
async function api(path, body) {
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || '操作失敗');
  return data;
}
const time = iso => new Date(iso).toLocaleString('zh-TW', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });

// ---------- 對話框 ----------
let submit = null;
function openDialog(title, fields, onSubmit) {
  $('dialogTitle').textContent = title;
  $('dialogBody').replaceChildren(...fields);
  $('dialogError').textContent = '';
  $('dialogOk').hidden = !onSubmit;
  submit = onSubmit;
  if (!$('dialog').open) $('dialog').showModal();
}
$('dialogCancel').onclick = () => $('dialog').close();
$('dialogForm').onsubmit = async event => {
  event.preventDefault();
  $('dialogOk').disabled = true;
  try { await submit(); $('dialog').close(); }
  catch (e) { $('dialogError').textContent = e.message; }
  finally { $('dialogOk').disabled = false; }
};
const field = (label, props = {}, tag = 'input') => {
  const input = el(tag, props);
  return [el('label', {}, label, input), input];
};
const select = (label, options) => {
  const [wrap, input] = field(label, {}, 'select');
  input.append(...options.map(([value, text]) => new Option(text, value)));
  return [wrap, input];
};

// ---------- 伺服器 ----------
async function loadServers() {
  const { servers, public: open } = await call('server_list');
  if (!servers.some(s => s.id === state.serverId)) state.serverId = servers[0]?.id;
  $('serverTabs').replaceChildren(...servers.map(s => btn(s.name, () => openServer(s.id), s.id === state.serverId ? 'active' : '')));
  state.publicServers = open;
}
async function loadInfo() {
  const id = state.serverId;
  const info = await call('server_info', { id });
  if (id !== state.serverId) return;
  state.info = info;
  renderSidebar();
  renderMembers();
}
async function openServer(id) {
  state.serverId = id;
  await loadServers();
  await loadInfo();
  const first = state.info.rooms.find(r => r.kind === 'text') || state.info.rooms.find(r => r.kind === 'forum');
  if (first) await openView(first.kind, first.id, first.name);
}

function renderSidebar() {
  const { server, rooms } = state.info;
  $('serverName').textContent = server.name;
  const nodes = [];
  for (const [kind, heading, icon] of [['text', '文字頻道', '#'], ['forum', '論壇', '📋'], ['voice', '語音室', '🔊']]) {
    const list = rooms.filter(r => r.kind === kind);
    if (!list.length) continue;
    nodes.push(el('h4', { textContent: heading }));
    for (const room of list) {
      const active = kind === 'voice' ? window.voice?.roomId === room.id : state.view?.type === kind && state.view.id === room.id;
      nodes.push(btn(`${icon} ${room.name}`, () => kind === 'voice' ? window.voice.join(room) : openView(kind, room.id, room.name), 'item' + (active ? ' active' : '')));
      if (room.people?.length) nodes.push(el('div', { className: 'people', textContent: room.people.join('、') }));
    }
  }
  $('channels').replaceChildren(...nodes);
  $('socialList').replaceChildren(...state.social.map(c => {
    const count = state.unread.get(c.id);
    const active = state.view?.type === 'social' && state.view.id === c.id;
    return btn(`${c.kind === 'private' ? '👤' : '👥'} ${c.name}${count ? ` (${count})` : ''}`, () => openView('social', c.id, c.name), 'item' + (active ? ' active' : ''));
  }));
}

function renderMembers() {
  const { members, server } = state.info;
  const online = members.filter(m => m.online).length;
  $('memberCount').textContent = `線上 ${online} / ${members.length}`;
  $('members').replaceChildren(...members.sort((a, b) => b.online - a.online).map(m => {
    const tag = m.role === 'admin' ? ' [管理員]' : m.owner ? ' [擁有者]' : '';
    const node = btn('', () => memberDialog(m, server), 'item member' + (m.online ? ' on' : ''));
    node.append(el('span', { className: 'dot' }), el('span', { textContent: m.nickname + tag + (m.muted ? ' 🔇' : '') }));
    node.title = m.status;
    return node;
  }));
}

function memberDialog(m, server) {
  const nodes = [el('p', { textContent: m.status || '沒有狀態訊息' })];
  const actions = el('div', { className: 'row' });
  if (m.id !== state.me.user_id) {
    actions.append(btn('私訊', async () => { await startSocial('private', [m.id]); $('dialog').close(); }));
    if (server.admin && m.role !== 'admin') actions.append(btn(m.muted ? '解除禁言' : '全站禁言', async () => {
      await call('member_mute', { user_id: m.id, muted: !m.muted }); $('dialog').close();
    }));
    if (server.manage && !m.owner && m.role !== 'admin') actions.append(btn('移出並封鎖', async () => {
      if (!confirm(`確定將 ${m.nickname} 移出並封鎖？`)) return;
      await call('member_remove', { server_id: server.id, user_id: m.id }); $('dialog').close();
    }, 'danger'));
  }
  openDialog(m.nickname, [...nodes, actions], null);
}

$('addServer').onclick = () => {
  const [modeWrap, mode] = select('方式', [['create', '建立伺服器'], ['join', '用邀請碼加入']]);
  const [nameWrap, name] = field('伺服器名稱', { maxLength: 30 });
  const [layoutWrap, layout] = select('頻道範本', [['general', '一般社群'], ['dev', '開發交流'], ['game', '遊戲開黑']]);
  const [codeWrap, code] = field('邀請碼');
  const sync = () => { const create = mode.value === 'create'; nameWrap.hidden = layoutWrap.hidden = !create; codeWrap.hidden = create; };
  mode.onchange = sync; sync();
  const publics = el('div', { className: 'row' }, ...(state.publicServers || []).map(s => btn('加入 ' + s.name, async () => {
    const r = await call('server_join', { id: s.id }); $('dialog').close(); await openServer(r.id);
  })));
  openDialog('新增伺服器', [publics, modeWrap, nameWrap, layoutWrap, codeWrap], async () => {
    const r = mode.value === 'create'
      ? await call('server_create', { name: name.value, layout: layout.value })
      : await call('server_join', { code: code.value });
    await openServer(r.id);
  });
};

$('serverMenu').onclick = () => {
  const { server, rooms } = state.info;
  const nodes = [];
  if (server.manage) {
    if (server.invite) nodes.push(field('邀請碼（分享給朋友）', { value: server.invite, readOnly: true })[0]);
    const [nameWrap, name] = field('新頻道名稱', { maxLength: 30 });
    const [kindWrap, kind] = select('類型', [['text', '文字頻道'], ['forum', '論壇'], ['voice', '語音室']]);
    nodes.push(nameWrap, kindWrap, btn('新增頻道', async () => {
      await call('room_create', { server_id: server.id, name: name.value, kind: kind.value }); $('dialog').close();
    }));
    const [delWrap, target] = select('刪除頻道', rooms.map(r => [r.id, r.name]));
    nodes.push(delWrap, btn('刪除', async () => {
      if (!confirm('確定刪除頻道及其中全部內容？')) return;
      await call('room_delete', { id: Number(target.value) }); $('dialog').close();
    }, 'danger'));
  }
  if (!server.owner && server.id !== 1) nodes.push(btn('退出伺服器', async () => {
    await call('server_leave', { id: server.id }); $('dialog').close(); await openServer(1);
  }, 'danger'));
  if (!nodes.length) nodes.push(el('p', { textContent: '沒有可用的操作' }));
  openDialog(server.name, nodes, null);
};

// ---------- 主畫面 ----------
async function openView(type, id, name) {
  const seq = ++viewSeq;
  state.view = { type, id, name };
  if (type === 'social') state.unread.delete(id);
  $('title').textContent = (type === 'text' ? '# ' : type === 'forum' ? '📋 ' : '💬 ') + name;
  $('composer').hidden = type === 'forum';
  $('content').replaceChildren();
  renderSidebar();
  if (type === 'forum') return showPosts(seq);
  const r = await call(type === 'text' ? 'room_join' : 'social_history', { id });
  if (seq === viewSeq) r.history.forEach(addMessage);
}

function addMessage(m) {
  if ($('content').querySelector(`[data-id="${m.id}"]`)) return;
  const row = el('div', { className: 'msg' }, el('small', { textContent: time(m.created_at) }),
    el('b', { textContent: m.username }), el('span', { textContent: m.message }));
  row.dataset.id = m.id;
  if (state.view.type === 'text' && (m.user_id === state.me.user_id || state.info?.server.manage)) {
    row.append(btn('✕', () => confirm('刪除這則訊息？') && call('message_delete', { id: m.id })));
  }
  $('content').append(row);
  $('content').scrollTop = $('content').scrollHeight;
}

$('composer').onsubmit = async event => {
  event.preventDefault();
  const message = $('input').value.trim(), view = state.view;
  if (!message || !view || $('composer').dataset.busy) return;
  $('composer').dataset.busy = '1';
  try {
    if (view.type === 'text') await call('chat_message', { room_id: view.id, message });
    else await call('social_send', { id: view.id, message });
    if ($('input').value.trim() === message) $('input').value = '';
  } catch (e) { report(e); }
  finally { delete $('composer').dataset.busy; }
};
$('input').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('composer').requestSubmit(); }
};

// ---------- 論壇 ----------
async function showPosts(seq = ++viewSeq) {
  const view = state.view;
  view.post = null;
  const { posts } = await call('post_list', { room_id: view.id });
  if (seq !== viewSeq) return;
  const create = btn('＋ 發表文章', () => {
    const [a, title] = field('標題', { maxLength: 80, required: true });
    const [b, body] = field('內容', { maxLength: 5000, rows: 6, required: true }, 'textarea');
    openDialog('發表文章', [a, b], async () => {
      const r = await call('post_create', { room_id: view.id, title: title.value, body: body.value });
      await showPost(r.id);
    });
  }, 'primary');
  $('content').replaceChildren(el('div', { className: 'row' }, create), ...posts.map(p => {
    const card = btn(p.title, () => showPost(p.id), 'card');
    card.append(el('small', { textContent: `${p.username} · ${time(p.created_at)} · ${p.reply_count} 則回覆` }));
    return card;
  }));
  if (!posts.length) $('content').append(el('small', { textContent: '還沒有文章' }));
}

async function showPost(id) {
  const seq = ++viewSeq, view = state.view;
  const { post, replies, can_delete } = await call('post_open', { id });
  if (seq !== viewSeq) return;
  const draft = view.post === id ? $('reply')?.value || '' : '';  // 即時更新時保留草稿
  view.post = id;
  const card = (title, body, item) => el('div', { className: 'card' }, title && el('h3', { textContent: title }),
    el('div', { textContent: body }), el('small', { textContent: `${item.username} · ${time(item.created_at)}` }));
  const reply = el('textarea', { id: 'reply', rows: 3, maxLength: 2000, placeholder: '寫下回覆…', className: 'card', value: draft });
  $('content').replaceChildren(
    el('div', { className: 'row' }, btn('← 返回列表', () => showPosts()), can_delete && btn('刪除文章', async () => {
      if (confirm('刪除文章與全部回覆？')) { await call('post_delete', { id }); await showPosts(); }
    }, 'danger')),
    card(post.title, post.body, post), ...replies.map(r => card(null, r.body, r)), reply,
    btn('送出回覆', async () => {
      await call('reply_create', { post_id: id, body: reply.value }); reply.value = ''; await showPost(id);
    }, 'primary'));
}

// ---------- 私訊與群組 ----------
async function loadSocial() { state.social = (await call('social_list')).items; if (state.info) renderSidebar(); }
async function startSocial(kind, members, name = '') {
  const r = await call('social_create', { kind, members, name });
  await loadSocial();
  const item = state.social.find(c => c.id === r.id);
  await openView('social', item.id, item.name);
}
$('newSocial').onclick = () => {
  const [a, name] = field('群組名稱（只選一人且留空則為私訊）', { maxLength: 30 });
  const boxes = state.info.members.filter(m => m.id !== state.me.user_id).map(m => field(m.nickname, { type: 'checkbox', value: m.id }));
  openDialog('新增私訊或群組（目前伺服器成員）', [a, ...boxes.map(b => b[0])], async () => {
    const ids = boxes.filter(b => b[1].checked).map(b => Number(b[1].value));
    await startSocial(ids.length === 1 && !name.value.trim() ? 'private' : 'group', ids, name.value);
  });
};

// ---------- 個人資料與登出 ----------
async function loadProfile() {
  const p = await api('/api/profile');
  $('myName').textContent = p.nickname;
  $('myStatus').textContent = p.status || '點擊編輯個人資料';
  return p;
}
$('profileBtn').onclick = async () => {
  try {
    const p = await loadProfile();
    const [a, nickname] = field('暱稱', { value: p.nickname, maxLength: 20 });
    const [b, status] = field('狀態訊息', { value: p.status, maxLength: 80 });
    const [c, old] = field('目前密碼（改密碼才需要）', { type: 'password' });
    const [d, next] = field('新密碼（至少 8 字）', { type: 'password', maxLength: 128 });
    openDialog('個人資料', [a, b, c, d], async () => {
      await api('/api/profile', { nickname: nickname.value, status: status.value, current_password: old.value, password: next.value });
      state.me.nickname = nickname.value.trim();
      await loadProfile();
    });
  } catch (e) { report(e); }
};
function toLogin() { sessionStorage.removeItem('ezchat_token'); location.replace('/login'); }
$('logout').onclick = async () => {
  await fetch('/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + token } }).catch(() => {});
  toLogin();
};

// ---------- 即時事件 ----------
async function checkSession() {
  const r = await fetch('/api/session', { headers: { Authorization: 'Bearer ' + token } });
  if (r.status === 401) toLogin();
  return r.json();
}
socket.on('connect', async () => {
  try {
    $('connection').textContent = '已連線';
    state.me = await checkSession();
    await Promise.all([loadProfile(), loadSocial()]);
    const view = state.view;
    if (!view) return await openServer(state.serverId);
    await loadServers(); await loadInfo(); await openView(view.type, view.id, view.name);
  } catch (e) { report(e); }
});
socket.on('disconnect', () => { $('connection').textContent = '連線中斷'; checkSession().catch(() => {}); });
socket.on('connect_error', () => { $('connection').textContent = '連線失敗'; checkSession().catch(() => {}); });

let refreshTimer;
socket.on('refresh', () => {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(async () => {
    if (!state.me || !state.info) return;
    try {
      const before = state.serverId;
      await loadServers();
      if (state.serverId !== before) return await openServer(state.serverId);
      await loadInfo();
      const view = state.view;
      if (view && view.type !== 'social' && !state.info.rooms.some(r => r.id === view.id) ) await openServer(state.serverId);
    } catch (e) { report(e); }
  }, 150);
});
socket.on('chat_message', m => { if (state.view?.type === 'text' && state.view.id === m.room_id) addMessage(m); });
socket.on('message_deleted', m => { if (state.view?.type === 'text') $('content').querySelector(`[data-id="${m.id}"]`)?.remove(); });
socket.on('forum_changed', d => {
  const view = state.view;
  if (view?.type === 'forum' && view.id === d.room_id) (view.post ? showPost(view.post) : showPosts()).catch(() => showPosts().catch(report));
});
socket.on('social_changed', () => loadSocial().catch(report));
socket.on('social_message', m => {
  if (state.view?.type === 'social' && state.view.id === m.conversation_id) return addMessage(m);
  state.unread.set(m.conversation_id, (state.unread.get(m.conversation_id) || 0) + 1);
  renderSidebar();
});
