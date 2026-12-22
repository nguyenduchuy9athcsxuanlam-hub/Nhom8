const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
let adminToken = sessionStorage.getItem('adm') || '';

/* ---------- gọi API (tự hỏi mã quản trị nếu server yêu cầu) ---------- */
async function api(path, opts = {}, retried = false) {
  opts.headers = { ...(opts.headers || {}), 'X-Admin-Token': adminToken };
  const r = await fetch(path, opts);
  if (r.status === 401 && !retried) {
    adminToken = '';
    sessionStorage.removeItem('adm');
    const t = prompt('Nhập mã quản trị:');
    if (t) {
      adminToken = t;
      sessionStorage.setItem('adm', t);
      return api(path, opts, true);
    }
  }
  if (r.status === 401) {
    adminToken = '';
    sessionStorage.removeItem('adm');
  }
  if (!r.ok) {
    let m = r.statusText;
    try { m = (await r.json()).detail || m; } catch (e) {}
    throw new Error(m);
  }
  return r.json();
}

/* ---------- chuyển tab ---------- */
$$('[data-tab]').forEach(b => b.onclick = () => {
  const tab = b.dataset.tab;
  $$('.tab').forEach(x => x.classList.toggle('active', x.dataset.tab === tab));
  $$('.panel').forEach(p => p.classList.toggle('active', p.id === tab));
  $('#pageName').textContent = ({
    live: 'ĐIỂM DANH', register: 'ĐĂNG KÝ KHUÔN MẶT',
    people: 'QUẢN LÝ NGƯỜI DÙNG', log: 'LỊCH SỬ TRUY CẬP'
  })[tab] || 'HỆ THỐNG';
  stopLive(); stopRegCam();
  if (tab === 'people') loadPeople();
  if (tab === 'log') loadLog();
});

const clock = $('#clock');
function updateClock() {
  clock.textContent = new Intl.DateTimeFormat('vi-VN', {
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  }).format(new Date());
}
updateClock();
setInterval(updateClock, 1000);

async function refreshHealth() {
  const title = $('#systemTitle'), detail = $('#systemDetail');
  try {
    const response = await fetch('/api/health');
    if (!response.ok) throw new Error(response.statusText);
    const health = await response.json();
    const online = health.ok === true;
    title.textContent = online ? 'Đang hoạt động' : 'Chưa sẵn sàng';
    detail.textContent = health.spoof_check_enabled
      ? 'Phát hiện thiết bị đang bật'
      : 'Kiểm tra thiết bị không khả dụng';
    $('#systemCheck').textContent = online ? '✓' : '!';
    $('#serverStatusText').textContent = online ? 'SYSTEM ONLINE' : 'SYSTEM OFFLINE';
    $('.server-status .system-dot').style.background = online ? '' : 'var(--red)';
  } catch (error) {
    title.textContent = 'Không kết nối được';
    detail.textContent = 'Không kiểm tra được máy chủ';
    $('#systemCheck').textContent = '!';
    $('#serverStatusText').textContent = 'SYSTEM OFFLINE';
    $('.server-status .system-dot').style.background = 'var(--red)';
  }
}
refreshHealth();
setInterval(refreshHealth, 15000);

async function ensureAdminToken() {
  const response = await fetch('/api/health');
  if (!response.ok) throw new Error('Không kiểm tra được trạng thái máy chủ');
  const health = await response.json();
  if (!health.admin_required) return '';
  if (!adminToken) {
    const token = prompt('Nhập mã quản trị (xem tệp data/.admin_token):');
    if (!token) return null;
    adminToken = token;
    sessionStorage.setItem('adm', adminToken);
  }
  return adminToken;
}

function requestCamStream() {
  return navigator.mediaDevices.getUserMedia({
    video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' }, audio: false });
}
async function openCam(video) {
  const s = await requestCamStream();
  try {
    video.srcObject = s;
    await video.play();
    return s;
  } catch (error) {
    stopStream(s);
    if (video.srcObject === s) video.srcObject = null;
    throw error;
  }
}
const stopStream = s => s && s.getTracks().forEach(t => t.stop());

/* ================= NHẬN DIỆN TRỰC TIẾP ================= */
const video = $('#liveVideo'), overlay = $('#overlay'), grab = document.createElement('canvas');
let stream = null, ws = null, running = false, startingLive = false, liveAttempt = 0;
let busy = false, lastSent = 0, lastDone = 0;
const MIN_INTERVAL = 80;   // ms giữa 2 khung hình gửi đi (tối đa ~12 FPS)
const SEND_WIDTH = 640;    // thu nhỏ ảnh trước khi gửi để giảm băng thông

$('#btnLive').onclick = () => running || startingLive ? stopLive() : startLive();
$('#thr').oninput = e => {
  $('#thrVal').textContent = (+e.target.value).toFixed(2);
  if (running && ws && ws.readyState === 1) ws.send(JSON.stringify({ threshold: +e.target.value }));
};

async function startLive() {
  if (running || startingLive) return;
  startingLive = true;
  const attempt = ++liveAttempt;
  $('#cameraStatus').textContent = 'CONNECTING';
  $('#btnLive').textContent = 'Dừng camera';
  lastSent = 0;
  lastDone = 0;
  let token;
  try {
    token = await ensureAdminToken();
    if (attempt !== liveAttempt) return;
    if (token === null) {
      stopLive();
      return;
    }
    const liveStream = await requestCamStream();
    if (attempt !== liveAttempt) {
      stopStream(liveStream);
      return;
    }
    stream = liveStream;
    video.srcObject = liveStream;
    await video.play();
    if (attempt !== liveAttempt) {
      stopStream(liveStream);
      if (stream === liveStream) stream = null;
      if (video.srcObject === liveStream) video.srcObject = null;
      return;
    }
  }
  catch (e) {
    if (attempt !== liveAttempt) return;
    stopLive();
    alert('Không mở được camera: ' + e.message + '\n(Cần HTTPS hoặc localhost)');
    return;
  }
  if (attempt !== liveAttempt) {
    return;
  }
  $('#liveHint').classList.add('hide');
  const socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/recognize`);
  ws = socket;
  socket.binaryType = 'arraybuffer';
  socket.onopen = () => {
    if (attempt !== liveAttempt || ws !== socket) return;
    socket.send(JSON.stringify({ token, threshold: +$('#thr').value }));
  };
  socket.onmessage = e => {
    if (attempt !== liveAttempt || ws !== socket) return;
    let data;
    try { data = JSON.parse(e.data); }
    catch (error) { stopLive(); alert('Phản hồi không hợp lệ từ máy chủ.'); return; }
    if (data.type === 'ready') {
      startingLive = false; running = true; busy = false;
      $('#btnLive').textContent = 'Tắt camera'; loop();
      $('#cameraStatus').textContent = 'LIVE'; $('#cameraTag').classList.add('is-live');
      return;
    }
    busy = false;
    if (data.error) { $('#cameraStatus').textContent = data.error; return; }
    render(data);
  };
  socket.onclose = e => {
    if (ws !== socket) return;
    stopLive();
    if (e.code === 4401) {
      adminToken = '';
      sessionStorage.removeItem('adm');
      alert('Mã quản trị không đúng. Hãy thử lại.');
    }
  };
}

function stopLive() {
  liveAttempt++;
  startingLive = false;
  running = false; busy = false;
  if (ws) { ws.onclose = null; ws.close(); ws = null; }
  stopStream(stream); stream = null; video.srcObject = null;
  overlay.getContext('2d').clearRect(0, 0, overlay.width, overlay.height);
  $('#liveHint').classList.remove('hide');
  $('#btnLive').textContent = 'Bật camera';
  $('#cameraStatus').textContent = 'READY'; $('#cameraTag').classList.remove('is-live');
}

function loop() {
  if (!running) return;
  const now = performance.now();
  if (!busy && ws && ws.readyState === 1 && video.videoWidth && now - lastSent >= MIN_INTERVAL) {
    const k = Math.min(1, SEND_WIDTH / video.videoWidth);
    grab.width = Math.round(video.videoWidth * k);
    grab.height = Math.round(video.videoHeight * k);
    grab.getContext('2d').drawImage(video, 0, 0, grab.width, grab.height);
    busy = true; lastSent = now;
    grab.toBlob(b => {
      if (!b) { busy = false; return; }
      b.arrayBuffer().then(buf => {
        if (ws && ws.readyState === 1) ws.send(buf); else busy = false;
      }).catch(error => {
        busy = false;
        console.error('Không thể đọc khung hình camera:', error);
      });
    }, 'image/jpeg', 0.7);
  }
  requestAnimationFrame(loop);
}

function render(d) {
  const W = video.clientWidth, H = video.clientHeight;
  overlay.width = W; overlay.height = H;
  const ctx = overlay.getContext('2d');
  const sx = d.w ? W / d.w : 1, sy = d.h ? H / d.h : 1;
  ctx.lineWidth = 3; ctx.font = '600 15px system-ui';
  d.faces.forEach(f => {
    const [x1, y1, x2, y2] = f.box, ok = f.person_id !== null;
    const color = f.spoof ? '#f97316' : ok ? '#22c55e' : '#ef4444';
    const label = (f.name || 'Không xác định') + ' ' + f.score.toFixed(2);
    ctx.strokeStyle = color;
    ctx.strokeRect(x1 * sx, y1 * sy, (x2 - x1) * sx, (y2 - y1) * sy);
    const tw = ctx.measureText(label).width + 12, ty = Math.max(y1 * sy - 24, 0);
    ctx.fillStyle = color; ctx.fillRect(x1 * sx, ty, tw, 24);
    ctx.fillStyle = '#fff'; ctx.fillText(label, x1 * sx + 6, ty + 17);
  });
  const now = performance.now();
  if (lastDone) $('#fps').textContent = (1000 / (now - lastDone)).toFixed(1);
  lastDone = now;
  $('#lat').textContent = d.ms; $('#nfaces').textContent = d.faces.length;
  $('#activityCount').textContent = String(d.faces.length).padStart(2, '0');
  const identified = d.faces.filter(f => f.person_id !== null).length;
  const denied = d.faces.length - identified;
  $('#grantedCount').textContent = identified;
  $('#deniedCount').textContent = denied;
  $('#activityTitle').textContent = d.faces.length
    ? `${d.faces.length} khuôn mặt đang theo dõi`
    : 'Đang quét khung hình';
  $('#activitySubtitle').textContent = d.faces.length
    ? `${identified} đã xác thực · ${denied} chưa xác thực`
    : 'Chưa phát hiện khuôn mặt trong khung hình';
  $('#seen').innerHTML = d.faces.length ? d.faces.map(f => f.person_id !== null
    ? `<li><span>${esc(f.name)}</span><span class="badge ok">${f.score.toFixed(2)}</span></li>`
    : `<li><span>${f.spoof ? 'Nghi giả mạo' : 'Không xác định'}</span><span class="badge bad">${f.score.toFixed(2)}</span></li>`).join('')
    : '<li class="muted">Chưa có</li>';
}

/* ================= ĐĂNG KÝ ================= */
const regVideo = $('#regVideo'); let regStream = null; const shots = [];
$('#btnRegCam').onclick = async () => {
  if (regStream) return stopRegCam();
  try { regStream = await openCam(regVideo); } catch (e) { alert('Không mở được camera: ' + e.message); return; }
  $('#regHint').classList.add('hide'); $('#btnShot').disabled = false; $('#btnRegCam').textContent = 'Tắt camera';
};
function stopRegCam() {
  stopStream(regStream); regStream = null; regVideo.srcObject = null;
  $('#regHint').classList.remove('hide'); $('#btnShot').disabled = true; $('#btnRegCam').textContent = 'Bật camera';
}
$('#btnShot').onclick = () => {
  if (shots.length >= 8) return;
  const c = document.createElement('canvas'); c.width = regVideo.videoWidth; c.height = regVideo.videoHeight;
  c.getContext('2d').drawImage(regVideo, 0, 0);
  c.toBlob(b => {
    if (!b) return;
    shots.push(b);
    const img = new Image(); img.src = URL.createObjectURL(b); $('#thumbs').appendChild(img);
    $('#shotCount').textContent = shots.length;
  }, 'image/jpeg', 0.92);
};
$('#btnSave').onclick = async () => {
  const msg = $('#regMsg'); msg.className = 'msg';
  const name = $('#regName').value.trim();
  const uploaded = [...$('#regFiles').files];
  const files = [...shots.map((b, i) => new File([b], `shot${i}.jpg`, { type: 'image/jpeg' })), ...uploaded];
  if (!name) return setMsg('Vui lòng nhập họ tên', 'err');
  if (!files.length) return setMsg('Cần ít nhất 1 ảnh (chụp hoặc tải lên)', 'err');
  if (files.length > 8) return setMsg('Tối đa 8 ảnh mỗi lần đăng ký', 'err');
  if (files.some(file => file.size > 5 * 1024 * 1024)) return setMsg('Mỗi ảnh không được vượt quá 5 MB', 'err');
  if (!$('#consent').checked) return setMsg('Cần xác nhận sự đồng ý của người được đăng ký', 'err');
  const fd = new FormData(); fd.append('name', name); fd.append('code', $('#regCode').value);
  fd.append('consent', 'true');
  files.forEach(f => fd.append('files', f));
  $('#btnSave').disabled = true; setMsg('Đang xử lý…', '');
  try {
    const r = await api('/api/persons', { method: 'POST', body: fd });
    setMsg(`Đã lưu ${name}: ${r.saved} ảnh hợp lệ` + (r.skipped ? `, bỏ ${r.skipped} ảnh không thấy mặt` : ''), 'ok');
    shots.length = 0; $('#thumbs').innerHTML = ''; $('#shotCount').textContent = 0;
    $('#regName').value = ''; $('#regCode').value = ''; $('#regFiles').value = ''; $('#consent').checked = false;
  } catch (e) { setMsg(e.message, 'err'); }
  $('#btnSave').disabled = false;
};
function setMsg(t, cls) { const m = $('#regMsg'); m.textContent = t; m.className = 'msg ' + cls; }

/* ================= DANH SÁCH / ĐIỂM DANH ================= */
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
async function loadPeople() {
  let list;
  try { list = await api('/api/persons'); }
  catch (error) { $('#peopleGrid').textContent = error.message; return; }
  $('#peopleTotal').textContent = String(list.length).padStart(2, '0');
  $('#peopleGrid').innerHTML = list.length ? `
    <div class="person-row person-header"><span class="person-cell-label">NGƯỜI DÙNG</span><span class="person-cell-label">MÃ ĐỊNH DANH</span><span class="person-cell-label">ẢNH</span><span class="person-cell-label">TRẠNG THÁI</span><span></span></div>
    ${list.map(p => `<div class="person-row">
      <span class="person-identity"><span class="person-avatar">${esc(p.name.trim().slice(0, 2).toUpperCase())}</span><span><strong>${esc(p.name)}</strong><small>Hồ sơ #${p.id}</small></span></span>
      <span class="person-cell-label">${esc(p.code) || '—'}</span><span class="person-cell-label">${p.n_images} ảnh</span>
      <span class="person-state"><span class="system-dot"></span> ACTIVE</span>
      <button class="person-delete" data-del="${p.id}">XÓA</button></div>`).join('')}`
    : '<div class="people-empty">Chưa có hồ sơ nào. Đăng ký khuôn mặt để bắt đầu.</div>';
  $$('[data-del]').forEach(b => b.onclick = async () => {
    if (!confirm('Xóa người này và toàn bộ dữ liệu khuôn mặt?')) return;
    try { await api('/api/persons/' + b.dataset.del, { method: 'DELETE' }); loadPeople(); }
    catch (e) { alert(e.message); }
  });
}
async function loadLog() {
  let rows;
  try { rows = await api('/api/attendance?limit=200'); }
  catch (error) {
    $('#logBody').innerHTML = `<tr><td colspan="5" class="empty-log">${esc(error.message)}</td></tr>`;
    return;
  }
  $('#logBody').innerHTML = rows.length ? rows.map(r => `<tr>
    <td>${new Date(r.ts * 1000).toLocaleString('vi-VN')}</td><td>${esc(r.name)}</td>
    <td>${esc(r.code) || '—'}</td><td>${(r.score ?? 0).toFixed(2)}</td>
    <td><span class="log-state"><span class="system-dot"></span> ĐÃ XÁC THỰC</span></td></tr>`).join('')
    : '<tr><td colspan="5" class="empty-log">Chưa có bản ghi điểm danh.</td></tr>';
}
setInterval(() => { if ($('#log').classList.contains('active')) loadLog(); }, 5000);
