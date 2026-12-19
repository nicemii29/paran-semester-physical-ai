// 로봇 없이 웹/서버 테스트용 가상 AMR, 로봇팔
// node scripts/test_robot.js ws://localhost:3000/ws
'use strict';

const path = require('path');
const WebSocket = require(require.resolve('ws', { paths: [path.join(__dirname, '..', 'server')] }));

const URL = process.argv[2] || 'ws://localhost:3000/ws';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const rand = (a, b) => a + Math.random() * (b - a);

function connect(role, onMessage) {
  const st = { ws: null, stopped: false };
  const open = () => {
    const ws = new WebSocket(URL);
    st.ws = ws;
    ws.on('open', () => {
      ws.send(JSON.stringify({ type: 'hello', role, name: `test-${role}` }));
      console.log(`[${role}] 연결됨`);
    });
    ws.on('message', (raw) => {
      const msg = JSON.parse(raw);
      if (msg.type === 'emergency_stop') st.stopped = true;
      if (msg.type === 'resume') st.stopped = false;
      onMessage(msg, st);
    });
    ws.on('close', () => {
      console.log(`[${role}] 연결 끊김, 3초 후 재접속`);
      setTimeout(open, 3000);
    });
    ws.on('error', () => {});
  };
  st.send = (m) => {
    if (st.ws && st.ws.readyState === WebSocket.OPEN) st.ws.send(JSON.stringify(m));
  };
  open();
  return st;
}

// 긴급정지 중에는 시간이 흐르지 않게
async function work(st, ms) {
  let left = ms;
  while (left > 0) {
    await sleep(100);
    if (!st.stopped) left -= 100;
  }
}

// AMR: move_request 받고 2~3초 뒤 도착 (10% 확률로 실패)
let moveSeq = 0;
const amr = connect('amr', async (msg, st) => {
  if (msg.type === 'emergency_stop') {
    moveSeq++;
    return;
  }
  if (msg.type !== 'move_request') return;
  const my = ++moveSeq;
  console.log(`[amr] 이동 -> ${msg.destination}`);
  await sleep(rand(2000, 3000));
  if (my !== moveSeq || st.stopped) return;
  const ok = Math.random() > 0.1;
  st.send({ type: 'move_finish', destination: msg.destination, item: msg.item, ok });
  console.log(`[amr] 도착 ${msg.destination} ${ok ? 'OK' : 'FAIL'}`);
});
setInterval(() => amr.send({ type: 'robot_pose', x: rand(-0.02, 0.02), y: rand(-0.02, 0.02), theta: 0 }), 1000);

// 로봇팔: 물품 3개 검사, 3번째 작업마다 랙이 찼다고 보고 적재구역 다녀옴
let taskCount = 0;
let waitMove = null;
connect('arm', async (msg, st) => {
  if (msg.type === 'move_finish' && waitMove) {
    waitMove();
    waitMove = null;
    return;
  }
  if (msg.type !== 'work_request') return;
  taskCount++;
  console.log(`[arm] 작업 ${msg.destination} / ${msg.item}`);

  for (let i = 0; i < 3; i++) {
    await work(st, 1200);
    const defect = Math.random() < 0.3;
    st.send({
      type: 'inspection_result',
      result: defect ? 'defect' : 'normal',
      score: defect ? rand(0.93, 0.99) : rand(0.4, 0.85),
      stage: defect ? (Math.random() < 0.5 ? 'patchcore' : 'depth') : 'both',
      item: msg.item,
    });
  }

  if (taskCount % 3 === 0) {
    console.log('[arm] 랙 가득 참 -> 적재구역');
    st.send({ type: 'move_request', destination: 'storage' });
    await new Promise((r) => { waitMove = r; });
    await work(st, 1500);
    st.send({ type: 'move_request', destination: msg.destination });
    await new Promise((r) => { waitMove = r; });
  }

  await work(st, 800);
  st.send({ type: 'work_finish', destination: msg.destination, item: msg.item, ok: true });
  console.log('[arm] 작업 완료');
});
