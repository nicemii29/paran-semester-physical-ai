'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { TaskSequencer, STATE } = require('../src/sequencer');

function setup(opts) {
  const seq = new TaskSequencer({ stepTimeoutMs: 0, ...opts });
  const sent = [];
  const ui = [];
  seq.on('send', (role, msg) => sent.push({ role, ...msg }));
  seq.on('broadcast', (msg) => ui.push(msg));
  return { seq, sent, ui, last: () => sent[sent.length - 1] };
}

test('정상 순서: 이동, 작업, 복귀, 완료', () => {
  const { seq, sent, ui, last } = setup();
  seq.startTransport('can', 'conveyor1');
  assert.equal(seq.state, STATE.MOVING);
  assert.deepEqual(last(), { role: 'amr', type: 'move_request', destination: 'conveyor1', item: 'can', taskId: 1 });

  seq.onMoveFinish({ destination: 'conveyor1' });
  assert.equal(seq.state, STATE.WORKING);
  assert.equal(last().role, 'arm');
  assert.equal(last().type, 'work_request');

  seq.onWorkFinish({ destination: 'conveyor1' });
  assert.equal(seq.state, STATE.RETURNING);
  assert.equal(last().destination, 'charging');

  seq.onMoveFinish({ destination: 'charging' });
  assert.equal(seq.state, STATE.IDLE);
  assert.ok(ui.some((m) => m.type === 'robot_update' && m.finish && m.taskId === 1));
  assert.equal(sent.filter((m) => m.type === 'move_request').length, 2);
});

test('작업 중 새 주문은 busy 로 거부된다', () => {
  const { seq } = setup();
  seq.startTransport('can', 'conveyor1');
  assert.throws(() => seq.startTransport('box', 'conveyor2'), { code: 'busy' });
});

test('도착 실패 시 1회 재이동 후 실패 처리', () => {
  const { seq, sent, ui } = setup();
  seq.startTransport('box', 'inspection');
  seq.onMoveFinish({ destination: 'inspection', ok: false });
  assert.equal(seq.state, STATE.MOVING);
  assert.equal(sent.filter((m) => m.type === 'move_request').length, 2);
  seq.onMoveFinish({ destination: 'inspection', ok: false });
  assert.equal(seq.state, STATE.IDLE);
  assert.ok(ui.some((m) => m.type === 'robot_update' && m.failed));
});

test('긴급정지 후 해제하면 이동 명령을 다시 보냄', () => {
  const { seq, sent } = setup();
  seq.startTransport('can', 'conveyor2');
  seq.emergencyStop();
  assert.equal(seq.state, STATE.E_STOP);
  assert.ok(sent.some((m) => m.role === 'amr' && m.type === 'emergency_stop'));
  assert.ok(sent.some((m) => m.role === 'arm' && m.type === 'emergency_stop'));
  assert.throws(() => seq.moveTo('inlet'), { code: 'estop' });

  seq.resume();
  assert.equal(seq.state, STATE.MOVING);
  const moves = sent.filter((m) => m.type === 'move_request' && m.destination === 'conveyor2');
  assert.equal(moves.length, 2);
});

test('정지 상태가 아니면 정지 해제는 거부', () => {
  const { seq } = setup();
  assert.throws(() => seq.resume(), { code: 'not_stopped' });
});

test('로봇팔 이동 요청 후 도착하면 로봇팔에 move_finish 전달', () => {
  const { seq, last } = setup();
  seq.startTransport('can', 'conveyor1');
  seq.onMoveFinish({ destination: 'conveyor1' });
  seq.onArmMoveRequest({ destination: 'storage' });
  assert.equal(seq.state, STATE.WORK_MOVING);
  assert.equal(last().role, 'amr');
  seq.onMoveFinish({ destination: 'storage' });
  assert.equal(seq.state, STATE.WORKING);
  assert.deepEqual(last(), { role: 'arm', type: 'move_finish', destination: 'storage' });
  assert.equal(seq.currentLocation, 'storage');
});

test('목적지가 다른 move_finish 는 무시', () => {
  const { seq } = setup();
  seq.startTransport('can', 'conveyor1');
  seq.onMoveFinish({ destination: 'conveyor2' });
  assert.equal(seq.state, STATE.MOVING);
});

test('검사 결과 집계', () => {
  const { seq } = setup();
  seq.onInspectionResult({ result: 'normal', score: 0.5 });
  seq.onInspectionResult({ result: 'defect', score: 0.97, stage: 'depth' });
  assert.deepEqual(seq.stats, { processed: 2, defects: 1 });
  assert.equal(seq.snapshot().lastInspection.stage, 'depth');
});

test('단순 이동(move_to)은 도착하면 바로 완료', () => {
  const { seq, ui } = setup();
  seq.moveTo('inlet');
  seq.onMoveFinish({ destination: 'inlet' });
  assert.equal(seq.state, STATE.IDLE);
  assert.equal(seq.currentLocation, 'inlet');
  assert.ok(ui.some((m) => m.type === 'robot_update' && m.finish));
});

test('응답이 없으면 정지 처리', async () => {
  const { seq, ui } = setup({ stepTimeoutMs: 30 });
  seq.startTransport('can', 'conveyor1');
  await new Promise((r) => setTimeout(r, 60));
  assert.equal(seq.state, STATE.E_STOP);
  assert.ok(ui.some((m) => m.type === 'robot_status' && m.state === STATE.E_STOP));
});

test('실패한 로봇팔 작업은 복귀 이후에도 실패로 전달', () => {
  const {seq, ui} = setup();
  seq.startTransport('can', 'conveyor1');
  seq.onMoveFinish({destination: 'conveyor1'});
  seq.onWorkFinish({destination: 'conveyor1', ok: false});
  seq.onMoveFinish({destination: 'charging'});
  assert.ok(ui.some(m => m.type === 'robot_update' && m.failed));
});
test('판정 불가 항목은 정상 처리 수로 집계하지 않음', () => {
  const {seq} = setup();
  seq.onInspectionResult({result:'unknown'});
  assert.equal(seq.stats.processed, 0);
  assert.equal(seq.lastInspection.result, 'unknown');
});
test('작업 중 AMR 연결이 끊기면 정지 상태로 전환', () => {
  const {seq, sent} = setup();
  seq.setRobotConnected('amr', true);
  seq.startTransport('can', 'conveyor1');
  seq.setRobotConnected('amr', false);
  assert.equal(seq.state, STATE.E_STOP);
  assert.ok(sent.some(m => m.type === 'emergency_stop' && m.role === 'arm'));
});
