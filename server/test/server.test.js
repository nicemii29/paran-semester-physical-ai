'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const WebSocket = require('ws');
const { createServer } = require('../src/server');

function open(url, role) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    const inbox = [];
    const waiters = [];
    ws.on('message', (raw) => {
      const msg = JSON.parse(raw);
      const i = waiters.findIndex((w) => w.pred(msg));
      if (i >= 0) waiters.splice(i, 1)[0].resolve(msg);
      else inbox.push(msg);
    });
    ws.next = (pred, ms = 2000) => {
      const i = inbox.findIndex(pred);
      if (i >= 0) return Promise.resolve(inbox.splice(i, 1)[0]);
      return new Promise((res, rej) => {
        const w = { pred, resolve: res };
        waiters.push(w);
        setTimeout(() => rej(new Error('timeout waiting for message')), ms).unref();
      });
    };
    ws.sendJson = (m) => ws.send(JSON.stringify(m));
    ws.on('open', () => {
      if (role) ws.sendJson({ type: 'hello', role, name: `test-${role}` });
      resolve(ws);
    });
    ws.on('error', reject);
  });
}

test('UI 주문이 AMR/ARM 을 거쳐 완료까지 중계된다', async (t) => {
  const server = createServer({ port: 0, quiet: true, stepTimeoutMs: 0 });
  const { port } = await server.listen();
  t.after(() => server.close());
  const url = `ws://127.0.0.1:${port}/ws`;

  const amr = await open(url, 'amr');
  const arm = await open(url, 'arm');
  const ui = await open(url, 'ui');
  await ui.next((m) => m.type === 'welcome');

  ui.sendJson({ type: 'transport_item', item: 'can', destination: 'conveyor1', requestId: 'r1' });
  const ack = await ui.next((m) => m.type === 'ack');
  assert.equal(ack.requestId, 'r1');

  const move = await amr.next((m) => m.type === 'move_request');
  assert.equal(move.destination, 'conveyor1');
  amr.sendJson({ type: 'move_finish', destination: 'conveyor1' });

  const work = await arm.next((m) => m.type === 'work_request');
  assert.equal(work.item, 'can');
  arm.sendJson({ type: 'camera_frame', data: 'AAAA' });
  const frame = await ui.next((m) => m.type === 'camera_frame');
  assert.equal(frame.source, 'arm');
  arm.sendJson({ type: 'inspection_result', result: 'defect', score: 0.97 });
  arm.sendJson({ type: 'work_finish', destination: 'conveyor1' });

  const home = await amr.next((m) => m.type === 'move_request');
  assert.equal(home.destination, 'charging');
  amr.sendJson({ type: 'move_finish', destination: 'charging' });

  const done = await ui.next((m) => m.type === 'robot_update' && m.finish);
  assert.equal(done.taskId, ack.taskId);
  const status = await ui.next((m) => m.type === 'robot_status' && m.state === 'IDLE' && m.stats.defects === 1);
  assert.equal(status.currentLocation, 'charging');

  for (const ws of [amr, arm, ui]) ws.close();
});

test('잘못된 메시지는 오류로 응답한다', async (t) => {
  const server = createServer({ port: 0, quiet: true });
  const { port } = await server.listen();
  t.after(() => server.close());
  const ui = await open(`ws://127.0.0.1:${port}/ws`, null);

  ui.sendJson({ type: 'transport_item', item: 'can', destination: 'conveyor1' });
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'no_role');

  ui.sendJson({ type: 'hello', role: 'ui' });
  await ui.next((m) => m.type === 'welcome');
  ui.send('{not json');
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'bad_json');
  ui.sendJson({ type: 'transport_item', item: 'banana', destination: 'conveyor1' });
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'bad_item');
  ui.sendJson({ type: 'transport_item', item: 'can', destination: 'charging' });
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'bad_destination');
  ui.sendJson({ type: 'work_finish', destination: 'conveyor1' });
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'unknown_type');
  ui.sendJson({ type: 'hello', role: 'arm' });
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'role_locked');
  ui.close();
});

test('정적 파일과 헬스체크', async (t) => {
  const server = createServer({ port: 0, quiet: true });
  const { port } = await server.listen();
  t.after(() => server.close());
  const index = await fetch(`http://127.0.0.1:${port}/`);
  assert.equal(index.status, 200);
  assert.match(await index.text(), /산업 현장 로봇 UI/);
  const health = await (await fetch(`http://127.0.0.1:${port}/health`)).json();
  assert.equal(health.ok, true);
  const traversal = await fetch(`http://127.0.0.1:${port}/..%2f..%2fpackage.json`);
  assert.ok([403, 404].includes(traversal.status));
});

test('예전 화면(move_to_room) 호환, 도착 알림', async (t) => {
  const server = createServer({ port: 0, quiet: true, stepTimeoutMs: 0 });
  const { port } = await server.listen();
  t.after(() => server.close());

  const amr = await open(`ws://127.0.0.1:${port}/ws`, 'amr');
  const ui = await open(`ws://127.0.0.1:${port}/ws`, 'ui');
  const legacy = await open(`ws://127.0.0.1:${port}/`, null);   // 예전 화면처럼 / 로 접속

  legacy.sendJson({ action: 'move_to_room', room: 2 });
  const init = await legacy.next((m) => m.type === 'initial_state');
  assert.deepEqual(init, { type: 'initial_state', status: 'available', position: 0 });
  const resp = await legacy.next((m) => m.type === 'move_response');
  assert.equal(resp.success, true);
  assert.equal((await legacy.next((m) => m.type === 'robot_update')).status, 'busy');

  const move = await amr.next((m) => m.type === 'move_request');
  assert.equal(move.destination, 'conveyor2');

  legacy.sendJson({ action: 'move_to_room', room: 3 });
  const busy = await legacy.next((m) => m.type === 'move_response');
  assert.equal(busy.success, false);

  amr.sendJson({ type: 'move_finish', destination: 'conveyor2' });
  assert.equal((await legacy.next((m) => m.type === 'arrival_notification')).destination, 2);
  assert.equal((await ui.next((m) => m.type === 'arrival_notification')).destination, 'conveyor2');
  const idle = await legacy.next((m) => m.type === 'robot_update' && m.status === 'available');
  assert.equal(idle.position, 2);

  legacy.sendJson({ action: 'move_to_room', room: 9 });
  assert.equal((await legacy.next((m) => m.type === 'move_response')).success, false);

  // 새 화면에서 예전 명령은 거부
  ui.sendJson({ action: 'move_to_room', room: 1 });
  assert.equal((await ui.next((m) => m.type === 'error')).code, 'unknown_type');
  for (const ws of [amr, ui, legacy]) ws.close();
});

test('정해진 경로 외 WebSocket 접속은 거부', async (t) => {
  const server = createServer({ port: 0, quiet: true });
  const { port } = await server.listen();
  t.after(() => server.close());
  await assert.rejects(open(`ws://127.0.0.1:${port}/other`, null));
});

test('로봇 연결 없이는 주문 거부, 중복 역할 거부', async (t) => {
  const server = createServer({port: 0, quiet: true});
  const {port} = await server.listen();
  t.after(() => server.close());
  const url = `ws://127.0.0.1:${port}/ws`;
  const ui = await open(url, 'ui');
  await ui.next(m => m.type === 'welcome');
  ui.sendJson({type: 'transport_item', item:'can', destination:'conveyor1'});
  assert.equal((await ui.next(m => m.type === 'error')).code, 'robot_offline');
  const amr = await open(url, 'amr');
  await amr.next(m => m.type === 'welcome');
  const duplicate = await open(url, 'amr');
  assert.equal((await duplicate.next(m => m.type === 'error')).code, 'duplicate_role');
  for (const ws of [ui, amr, duplicate]) ws.close();
});
