'use strict';

const RECONNECT_MS = 5000;
const STORAGE = { server: 'atom.serverUrl', camera: 'atom.cameraUrl' };

// 지도 위치 (SVG viewBox 400x240). anchor는 로봇 마커를 놓을 좌표
const positions = {
  inlet: { label: '투입구', type: 'destination', shape: 'box', x: 26, y: 92, w: 56, h: 42, anchor: [54, 154] },
  conveyor1: { label: '컨베이어 1', type: 'destination', shape: 'conveyor', x: 120, y: 52, w: 160, h: 34, anchor: [200, 102], text: 'CONVEYOR 1' },
  conveyor2: { label: '컨베이어 2', type: 'destination', shape: 'conveyor', x: 120, y: 118, w: 160, h: 34, anchor: [200, 168], text: 'CONVEYOR 2' },
  inspection: { label: '검사대', type: 'destination', shape: 'box', x: 306, y: 46, w: 62, h: 44, anchor: [290, 68] },
  storage: { label: '적재구역', type: 'destination', shape: 'box dim', x: 306, y: 112, w: 62, h: 44, anchor: [290, 134] },
  charging: { label: '충전소', type: 'station', shape: 'station', x: 30, y: 186, w: 64, h: 30, anchor: [114, 201] },
  can: { label: '캔', type: 'item' },
  box: { label: '박스', type: 'item' },
};

let ws = null;
let reconnectTimer = null;
let WS_URL = loadSetting(STORAGE.server) || defaultServerUrl();
let CAMERA_URL = loadSetting(STORAGE.camera) || '';
let robot = { state: 'IDLE', currentLocation: 'charging', targetLocation: null, task: null };
let statusReady = false;
const orderQueue = []; // 먼저 들어온 주문부터 처리
let activeOrder = null; // 서버로 보내고 완료를 기다리는 주문
let cameraTimeout = null;
let arrivalTimer = null;
let toastTimer = null;
let audioCtx = null;

const $ = (id) => document.getElementById(id);

function loadSetting(key) {
  try {
    return localStorage.getItem(key) || '';
  } catch (e) {
    return '';
  }
}

function saveSetting(key, value) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch (e) {
    // 저장 안 되는 환경이면 무시
  }
}

function defaultServerUrl() {
  if (location.protocol === 'http:' || location.protocol === 'https:') {
    return `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`;
  }
  return 'ws://localhost:3000/ws';
}

function labelOf(key) {
  return (key && positions[key] && positions[key].label) || '-';
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function log(text, cls) {
  const box = $('log');
  const line = document.createElement('div');
  if (cls) line.className = cls;
  const t = new Date().toTimeString().slice(0, 8);
  line.innerHTML = `<span class="t">${t}</span>${escapeHtml(text)}`;
  box.appendChild(line);
  while (box.childElementCount > 300) box.firstChild.remove();
  box.scrollTop = box.scrollHeight;
}

function toast(text, isError) {
  const el = $('toast');
  el.textContent = text;
  el.classList.toggle('error', !!isError);
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}

// ===== WebSocket =====

function connectWebSocket() {
  if (ws) {
    ws.onclose = null;
    ws.close();
  }
  clearTimeout(reconnectTimer);
  statusReady = false;
  resetLocalOrders();
  renderStatus();

  try {
    ws = new WebSocket(WS_URL);

    ws.onopen = function () {
      document.getElementById('statusDot').classList.add('connected');
      document.getElementById('statusText').textContent = '연결됨';
      log(`WebSocket 연결됨: ${WS_URL}`);
      send({ type: 'hello', role: 'ui', name: navigator.userAgent.includes('Mobile') ? 'mobile' : 'pc' }, true);
    };

    ws.onmessage = function (event) {
      try {
        const data = JSON.parse(event.data);
        if (data.type !== 'camera_frame' && data.type !== 'robot_pose') log(`수신: ${summarize(data)}`);
        handleMessage(data);
      } catch (e) {
        log('수신 데이터 JSON 변환 실패', 'error');
      }
    };

    ws.onclose = function () {
      document.getElementById('statusDot').classList.remove('connected');
      document.getElementById('statusText').textContent = '연결 끊김';
      statusReady = false;
      resetLocalOrders();
      renderStatus();
      log('WebSocket 연결 끊김', 'warn');
      reconnectTimer = setTimeout(connectWebSocket, RECONNECT_MS);
    };

    ws.onerror = function () {
      log('WebSocket 오류', 'error');
    };
  } catch (e) {
    log(`WebSocket 생성 실패: ${e.message}`, 'error');
    reconnectTimer = setTimeout(connectWebSocket, RECONNECT_MS);
  }
}

function isConnected() {
  return ws && ws.readyState === WebSocket.OPEN;
}

function send(msg, silent) {
  if (!isConnected()) {
    toast('서버에 연결되어 있지 않습니다', true);
    return false;
  }
  ws.send(JSON.stringify(msg));
  if (!silent) log(`송신: ${JSON.stringify(msg)}`, 'tx');
  return true;
}

function summarize(data) {
  if (data.type === 'robot_status') return `robot_status ${data.state} @${data.currentLocation}`;
  if (data.type === 'log_history') return `log_history (${data.entries.length})`;
  if (data.type === 'log') return `[서버] ${data.text}`;
  if (data.type === 'ack') return `ack ${data.ref}${data.taskId ? ' #' + data.taskId : ''}`;
  return JSON.stringify(data);
}

function handleMessage(data) {
  switch (data.type) {
    case 'welcome':
      if (data.locations) {
        for (const k in data.locations) positions[k] = Object.assign({}, positions[k], data.locations[k]);
      }
      if (data.items) {
        for (const k in data.items) positions[k] = Object.assign({}, positions[k], data.items[k], { type: 'item' });
      }
      populateSelects();
      break;
    case 'robot_status':
      robot = data;
      statusReady = true;
      renderStatus();
      pumpQueue();
      break;
    case 'robot_update':
      if (data.finish) onTaskFinished(data);
      break;
    case 'robot_pose':
      // 선택형 지도: 위치 수신 메시지로 마커를 움직이지 않음.
      break;
    case 'arrival_notification':
      showArrivalNotification(data.destination);
      break;
    case 'camera_frame':
      if (!CAMERA_URL && data.source === 'arm') showFrame(data);
      break;
    case 'ack':
      if (activeOrder && data.requestId && data.requestId === activeOrder.requestId) {
        activeOrder.taskId = data.taskId;
      }
      break;
    case 'alert':
      toast(data.message, data.level === 'error');
      break;
    case 'error':
      onServerError(data);
      break;
    case 'log_history':
      data.entries.forEach((e) => log(`[서버] ${e.text}`, e.level === 'info' ? '' : e.level));
      break;
    default:
      break;
  }
}

function resetLocalOrders() {
  if (activeOrder || orderQueue.length) log('연결 변경: 자동 재전송을 막기 위해 로컬 대기열을 비웠습니다. 서버 상태를 확인하세요.', 'warn');
  activeOrder = null;
  orderQueue.length = 0;
  renderQueue();
}

function onTaskFinished(data) {
  if (activeOrder && (data.taskId == null || activeOrder.taskId === data.taskId)) {
    if (data.failed) toast('작업 실패, 다음 작업을 진행합니다', true);
    else toast(`완료: ${orderText(activeOrder)}`);
    activeOrder = null;
  }
  renderQueue();
  pumpQueue();
}

function onServerError(data) {
  if (data.ref === 'transport_item' || data.ref === 'move_to') {
    // 다른 화면에서 먼저 명령을 보낸 경우 등: 다시 대기열 앞에 넣는다
    if ((data.code === 'busy' || data.code === 'estop') && activeOrder) {
      orderQueue.unshift(activeOrder);
    }
    activeOrder = null;
    renderQueue();
    if (data.code === 'busy') return;
  }
  toast(data.message || '요청이 거부되었습니다', true);
}

// ===== 도착 알림 =====

function showArrivalNotification(destination) {
  const cell = $('stCurrentCell');
  const old = cell.querySelector('.arrival-badge');
  if (old) old.remove();
  cell.classList.remove('arrived');
  void cell.offsetWidth; // 애니메이션 다시 시작
  cell.classList.add('arrived');

  const badge = document.createElement('span');
  badge.className = 'arrival-badge';
  badge.textContent = `${labelOf(destination)} 도착!`;
  cell.appendChild(badge);
  playNotificationSound();

  clearTimeout(arrivalTimer);
  arrivalTimer = setTimeout(() => {
    cell.classList.remove('arrived');
    badge.remove();
  }, 3000);
}

// 브라우저 정책상 사용자가 한 번 클릭한 뒤에야 소리를 낼 수 있음
function unlockAudio() {
  try {
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === 'suspended') audioCtx.resume();
  } catch (e) {
    audioCtx = null;
  }
}

function playNotificationSound() {
  if (!audioCtx) return;
  try {
    const oscillator = audioCtx.createOscillator();
    const gainNode = audioCtx.createGain();
    oscillator.connect(gainNode);
    gainNode.connect(audioCtx.destination);
    oscillator.frequency.value = 800;
    oscillator.type = 'sine';
    gainNode.gain.setValueAtTime(0.3, audioCtx.currentTime);
    gainNode.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.5);
    oscillator.start(audioCtx.currentTime);
    oscillator.stop(audioCtx.currentTime + 0.5);
  } catch (e) {
    console.log('알림음 재생 실패:', e);
  }
}

// ===== 카메라 =====

function showFrame(frame) {
  const img = $('cameraImg');
  img.src = `data:image/${frame.format === 'png' ? 'png' : 'jpeg'};base64,${frame.data}`;
  setCameraLive(true);
  clearTimeout(cameraTimeout);
  cameraTimeout = setTimeout(() => setCameraLive(false), 3000);
}

function setCameraLive(live) {
  $('cameraImg').hidden = !live;
  $('cameraEmpty').hidden = live;
  $('liveBadge').hidden = !live;
}

function applyCameraUrl() {
  const img = $('cameraImg');
  clearTimeout(cameraTimeout);
  if (CAMERA_URL) {
    // web_video_server 같은 MJPEG 주소를 바로 띄움
    img.onload = () => setCameraLive(true);
    img.onerror = () => {
      setCameraLive(false);
      log('카메라 URL 연결 실패', 'warn');
    };
    img.src = CAMERA_URL;
  } else {
    img.onload = null;
    img.onerror = null;
    img.removeAttribute('src');
    setCameraLive(false);
  }
}

// ===== 지도 =====

function buildMap() {
  const g = $('mapNodes');
  g.innerHTML = '';
  for (const key in positions) {
    const p = positions[key];
    if (p.x === undefined) continue;
    const node = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    node.setAttribute('class', `node ${p.shape}`);
    node.dataset.key = key;
    node.innerHTML = `<rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="6"/>
      <text x="${p.x + p.w / 2}" y="${p.y + p.h / 2}">${escapeHtml(p.text || p.label)}</text>`;
    node.addEventListener('click', () => selectMapTarget(key));
    g.appendChild(node);
  }
}

function renderMap() {
  const marker = $('robotMarker');
  const selected = positions[$('orderDestinationSelect').value];
  marker.setAttribute('visibility', selected ? 'visible' : 'hidden');
  if (selected) marker.setAttribute('transform', `translate(${selected.anchor[0]},${selected.anchor[1]})`);

  $('routeLine').setAttribute('visibility', 'hidden');

  const selectedDest = $('orderDestinationSelect').value;
  for (const node of $('mapNodes').children) {
    const key = node.dataset.key;
    // 최근 도착 상태는 별도 상태 카드에서 확인합니다.
    node.classList.toggle('target', key === robot.targetLocation);
    node.classList.toggle('selected', key === selectedDest);
  }
}

function selectMapTarget(positionKey) {
  const target = positions[positionKey];

  if (!target) {
    toast('알 수 없는 지도 위치입니다');
    return;
  }

  if (target.type !== 'destination') {
    toast('목적지를 선택하세요');
    return;
  }

  const destinationSelect = document.getElementById('orderDestinationSelect');
  if (destinationSelect) {
    destinationSelect.value = positionKey;
  }
  renderMap();

  toast(`${target.label} 선택됨`);
}

// ===== 주문 =====

function placeOrder() {
  const itemSelect = document.getElementById('orderItemSelect');
  const destinationSelect = document.getElementById('orderDestinationSelect');

  if (!itemSelect || !destinationSelect) {
    toast('주문 선택칸을 찾을 수 없습니다');
    return;
  }

  const itemKey = itemSelect.value;
  const destinationKey = destinationSelect.value;

  if (!itemKey) {
    toast('물품을 선택하세요');
    return;
  }

  if (!destinationKey) {
    toast('목적지를 선택하세요');
    return;
  }

  const item = positions[itemKey];
  const destination = positions[destinationKey];

  if (!item || item.type !== 'item') {
    toast('올바른 물품을 선택하세요');
    return;
  }

  if (!destination || destination.type !== 'destination') {
    toast('올바른 목적지를 선택하세요');
    return;
  }

  transportItem(itemKey, destinationKey);
}

function transportItem(item, destination) {
  addOrder({ kind: 'transport', item, destination });
}

function moveRobot(destination) {
  addOrder({ kind: 'move', item: null, destination });
}

function moveHome() {
  if (robot.state === 'IDLE' && !activeOrder && robot.currentLocation === 'charging') {
    toast('이미 홈(충전소)에 있습니다');
    return;
  }
  if (orderQueue.some((o) => o.kind === 'move' && o.destination === 'charging')) {
    toast('홈 이동이 이미 대기열에 있습니다');
    return;
  }
  moveRobot('charging');
}

function addOrder(order) {
  if (!isConnected() || !statusReady) {
    toast('서버 상태를 확인한 뒤 다시 시도하세요', true);
    return;
  }
  if (!robot.robots?.amr || (order.kind === 'transport' && !robot.robots?.arm)) {
    toast('필요한 로봇이 연결되어 있지 않습니다', true);
    return;
  }
  orderQueue.push(order);
  const busy = activeOrder || robot.state !== 'IDLE';
  toast(busy ? `대기열에 추가 (${orderQueue.length}번째)` : '작업 명령 전송');
  renderQueue();
  pumpQueue();
}

// 이전 작업이 끝나고 로봇이 대기 상태일 때만 다음 주문을 보냄
function pumpQueue() {
  if (activeOrder || orderQueue.length === 0) return;
  if (!isConnected() || !statusReady || robot.state !== 'IDLE') return;

  const next = orderQueue.shift();
  const requestId = Date.now() + '-' + Math.random().toString(36).slice(2, 7);
  let msg;
  if (next.kind === 'transport') {
    msg = { type: 'transport_item', item: next.item, destination: next.destination, requestId };
  } else {
    msg = { type: 'move_to', destination: next.destination, requestId };
  }

  if (send(msg)) {
    activeOrder = Object.assign({}, next, { requestId, taskId: null });
  } else {
    orderQueue.unshift(next);
  }
  renderQueue();
}

function orderText(o) {
  if (o.kind === 'transport') return `${labelOf(o.item)} → ${labelOf(o.destination)}`;
  return `이동 → ${labelOf(o.destination)}`;
}

function renderQueue() {
  const list = $('queueList');
  list.innerHTML = '';

  if (activeOrder) {
    const li = document.createElement('li');
    li.className = 'active';
    li.innerHTML = `<span>진행 중 · ${escapeHtml(orderText(activeOrder))}</span>`;
    list.appendChild(li);
  }

  orderQueue.forEach((o, i) => {
    const li = document.createElement('li');
    li.innerHTML = `<span>${i + 1}. ${escapeHtml(orderText(o))}</span>`;
    const rm = document.createElement('button');
    rm.className = 'rm';
    rm.setAttribute('aria-label', '대기열에서 삭제');
    rm.textContent = '✕';
    rm.onclick = () => {
      orderQueue.splice(i, 1);
      renderQueue();
    };
    li.appendChild(rm);
    list.appendChild(li);
  });

  $('queueEmpty').hidden = !!activeOrder || orderQueue.length > 0;
}

// ===== 제어 =====

function emergencyStop() {
  if (send({ type: 'emergency_stop' })) {
    // 화면은 바로 바꾸고, 서버 상태가 오면 다시 맞춘다
    robot = Object.assign({}, robot, { state: 'E_STOP', label: '긴급정지' });
    renderStatus();
  }
}

function resumeRobot() {
  if (robot.state !== 'E_STOP') {
    toast('긴급정지 상태가 아닙니다');
    return;
  }
  send({ type: 'resume' });
}

function cancelTask() {
  if (confirm('현재 작업을 취소하고 홈으로 복귀할까요?')) send({ type: 'cancel_task' });
}

// ===== 화면 갱신 =====

function populateSelects() {
  const itemSel = $('orderItemSelect');
  const destSel = $('orderDestinationSelect');
  const keepItem = itemSel.value;
  const keepDest = destSel.value;
  itemSel.innerHTML = '<option value="">물품 선택</option>';
  destSel.innerHTML = '<option value="">목적지 선택</option>';
  for (const k in positions) {
    const v = positions[k];
    if (v.type === 'item') itemSel.add(new Option(v.label, k));
    if (v.type === 'destination') destSel.add(new Option(v.label, k));
  }
  itemSel.value = keepItem;
  destSel.value = keepDest;
}

function renderStatus() {
  const st = $('stState');
  st.textContent = statusReady ? (robot.label || robot.state) : '연결 확인 중';
  $('orderBtn').disabled = !statusReady;
  $('homeBtn').disabled = !statusReady;
  $('estopBtn').disabled = !statusReady;
  st.classList.toggle('estop', robot.state === 'E_STOP');

  let dot = 'state-dot';
  if (robot.state === 'E_STOP') dot += ' estop';
  else if (robot.state !== 'IDLE') dot += ' busy';
  $('stDot').className = dot;

  $('stCurrent').textContent = labelOf(robot.currentLocation);
  $('stTarget').textContent = labelOf(robot.targetLocation);
  if (robot.stats) {
    $('stProcessed').textContent = robot.stats.processed;
    $('stDefects').textContent = robot.stats.defects;
  }
  if (robot.robots) {
    $('stRobots').textContent = `AMR ${robot.robots.amr ? '●' : '○'} · ARM ${robot.robots.arm ? '●' : '○'}`;
  }
  $('cancelBtn').hidden = !statusReady || !['MOVING', 'WORKING', 'WORK_MOVING'].includes(robot.state);
  $('resumeBtn').disabled = !statusReady || robot.state !== 'E_STOP';

  const insp = robot.lastInspection;
  if (insp) {
    $('inspection').hidden = false;
    const badge = $('inspectionBadge');
    badge.className = `badge ${insp.result}`;
    badge.textContent = insp.result === 'defect' ? '불량' : insp.result === 'normal' ? '정상' : '판정 불가';
    let text = `최근 검사 ${labelOf(insp.item)}`;
    if (insp.stage) text += ` · ${insp.stage}`;
    if (typeof insp.score === 'number') text += ` · score ${insp.score.toFixed(2)}`;
    $('inspectionText').textContent = text;
  }
  renderMap();
}

// ===== 설정 =====

function openSheet(open) {
  $('sheet').classList.toggle('open', open);
  $('sheet').setAttribute('aria-hidden', String(!open));
  $('sheetBackdrop').hidden = !open;
  if (open) {
    $('serverUrlInput').value = WS_URL;
    $('cameraUrlInput').value = CAMERA_URL;
  }
}

function saveSettings() {
  const server = $('serverUrlInput').value.trim();
  const camera = $('cameraUrlInput').value.trim();
  if (server && !/^wss?:\/\//.test(server)) {
    toast('서버 URL은 ws:// 또는 wss:// 로 시작해야 합니다', true);
    return;
  }
  WS_URL = server || defaultServerUrl();
  CAMERA_URL = camera;
  saveSetting(STORAGE.server, server);
  saveSetting(STORAGE.camera, camera);
  applyCameraUrl();
  connectWebSocket();
  openSheet(false);
  toast('설정 저장됨');
}

document.addEventListener('DOMContentLoaded', () => {
  buildMap();
  populateSelects();
  renderStatus();
  renderQueue();

  $('orderDestinationSelect').addEventListener('change', renderMap);
  $('orderBtn').addEventListener('click', placeOrder);
  $('homeBtn').addEventListener('click', moveHome);
  $('estopBtn').addEventListener('click', emergencyStop);
  $('resumeBtn').addEventListener('click', resumeRobot);
  $('cancelBtn').addEventListener('click', cancelTask);
  $('settingsBtn').addEventListener('click', () => openSheet(true));
  $('sheetClose').addEventListener('click', () => openSheet(false));
  $('sheetBackdrop').addEventListener('click', () => openSheet(false));
  $('saveSettingsBtn').addEventListener('click', saveSettings);
  $('clearLogBtn').addEventListener('click', () => { $('log').innerHTML = ''; });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') openSheet(false); });
  document.addEventListener('pointerdown', unlockAudio, { once: true });

  applyCameraUrl();
  connectWebSocket();
});
