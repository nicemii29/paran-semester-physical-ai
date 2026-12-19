'use strict';

const http = require('http');
const path = require('path');
const express = require('express');
const { WebSocketServer, WebSocket } = require('ws');

const {
  ROLES, LOCATIONS, ITEMS, LEGACY_ROOMS, ProtocolError, parseMessage, validateForRole,
} = require('./protocol');
const { TaskSequencer, SequencerError } = require('./sequencer');

const CAMERA_MAX_BUFFER = 512 * 1024; // 느린 클라이언트에는 프레임을 건너뜀
const LOG_HISTORY = 200;

function createServer({
  port = 3000,
  host = '127.0.0.1',
  webRoot = path.join(__dirname, '..', '..', 'web'),
  stepTimeoutMs = 120000,
  heartbeatMs = 10000,
  quiet = false,
} = {}) {
  const sequencer = new TaskSequencer({ stepTimeoutMs });
  const clients = new Map(); // ws -> { id, role, name, legacy }
  const logs = [];
  let nextClientId = 1;

  function log(level, text) {
    const entry = { type: 'log', level, text, at: new Date().toISOString() };
    logs.push(entry);
    if (logs.length > LOG_HISTORY) logs.shift();
    if (!quiet) console.log(`[${entry.at}] ${level.toUpperCase()} ${text}`);
    broadcastUi(entry);
  }

  function sendTo(ws, msg) {
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }

  function clientsOf(role) {
    const list = [];
    for (const [ws, c] of clients) if (c.role === role) list.push(ws);
    return list;
  }

  function broadcastUi(msg) {
    const text = JSON.stringify(msg);
    for (const [ws, c] of clients) {
      if (c.role !== 'ui' || ws.readyState !== WebSocket.OPEN) continue;
      if (c.legacy) {
        const old = toLegacy(msg);
        if (old) ws.send(JSON.stringify(old));
      } else {
        ws.send(text);
      }
    }
  }

  function sendToRole(role, msg) {
    const targets = clientsOf(role).filter((ws) => ws.readyState === WebSocket.OPEN);
    if (targets.length === 0) {
      log('warn', `${role.toUpperCase()} 연결 안 됨, ${msg.type} 전송 실패`);
      return false;
    }
    targets.forEach((ws) => sendTo(ws, msg));
    return true;
  }

  sequencer.on('send', (role, msg) => {
    const ok = sendToRole(role, msg);
    if (ok && msg.type !== 'resume' && msg.type !== 'emergency_stop') {
      log('info', `${role.toUpperCase()} <- ${msg.type} ${msg.destination || ''}`.trim());
    }
  });
  sequencer.on('broadcast', broadcastUi);
  sequencer.on('log', log);

  // 예전 화면(legacy.html)용 변환
  function legacyIndex(location) {
    const i = LEGACY_ROOMS.indexOf(location);
    return i >= 0 ? i : undefined;
  }

  function legacyState() {
    const s = sequencer.snapshot();
    return { status: s.state === 'IDLE' ? 'available' : 'busy', position: legacyIndex(s.currentLocation) };
  }

  function toLegacy(msg) {
    if (msg.type === 'robot_status') return { type: 'robot_update', ...legacyState() };
    if (msg.type === 'arrival_notification') {
      return { type: 'arrival_notification', destination: legacyIndex(msg.destination) };
    }
    return null;
  }

  function handleLegacy(ws, info, msg) {
    if (!info.role) {
      info.role = 'ui';
      info.legacy = true;
      info.name = 'legacy-ui';
      log('info', `#${info.id} 예전 화면 연결`);
      sendTo(ws, { type: 'initial_state', ...legacyState() });
    }
    if (msg.type !== 'legacy:move_to_room') {
      sendTo(ws, { type: 'move_response', success: false, message: `알 수 없는 명령: ${msg.action}` });
      return;
    }
    const destination = LEGACY_ROOMS[Number(msg.room)];
    if (!destination) {
      sendTo(ws, { type: 'move_response', success: false, message: `없는 방 번호: ${msg.room}` });
      return;
    }
    try {
      requireRobots('amr');
      sequencer.moveTo(destination);
      sendTo(ws, { type: 'move_response', success: true, message: `${LOCATIONS[destination].label}(으)로 이동합니다` });
    } catch (e) {
      if (!(e instanceof SequencerError)) throw e;
      sendTo(ws, { type: 'move_response', success: false, message: e.message });
    }
  }

  // HTTP
  const app = express();
  app.get('/health', (req, res) => {
    res.json({
      ok: true,
      state: sequencer.state,
      clients: [...clients.values()].map(({ id, role, name }) => ({ id, role, name })),
    });
  });
  app.get('/config', (req, res) => res.json({ locations: LOCATIONS, items: ITEMS }));
  app.use(express.static(webRoot));

  const httpServer = http.createServer(app);

  // 웹소켓 경로는 /ws. 예전 화면은 / 로 접속해서 둘 다 허용
  const wss = new WebSocketServer({
    server: httpServer,
    maxPayload: 4 * 1024 * 1024,
    verifyClient: ({ req }) => ['/', '/ws'].includes(new URL(req.url, 'http://localhost').pathname),
  });

  wss.on('connection', (ws, req) => {
    const info = { id: nextClientId++, role: null, name: null, legacy: false, addr: req.socket.remoteAddress };
    clients.set(ws, info);
    ws.isAlive = true;
    ws.on('pong', () => { ws.isAlive = true; });

    ws.on('message', (raw, isBinary) => {
      if (isBinary) return;
      let msg;
      try {
        msg = validateForRole(info.role, parseMessage(raw));
        handle(ws, info, msg);
      } catch (e) {
        if (e instanceof ProtocolError || e instanceof SequencerError) {
          log('warn', `#${info.id} ${msg ? msg.type : ''} 거부: ${e.message}`);
          sendTo(ws, { type: 'error', code: e.code, message: e.message, ref: msg ? msg.type : undefined });
          return;
        }
        log('error', `메시지 처리 오류: ${e.stack || e}`);
        sendTo(ws, { type: 'error', code: 'internal', message: '서버 오류' });
      }
    });

    ws.on('close', () => {
      clients.delete(ws);
      if (!info.role) return;
      log('info', `#${info.id} ${info.role.toUpperCase()} 연결 종료`);
      if (info.role !== 'ui' && clientsOf(info.role).length === 0) {
        sequencer.setRobotConnected(info.role, false);
      }
    });
    ws.on('error', (e) => log('warn', `#${info.id} 소켓 오류: ${e.message}`));
  });

  function requireRobots(...roles) {
    if (roles.some((role) => !sequencer.robots[role])) throw new SequencerError('robot_offline', '필요한 로봇이 연결되어 있지 않습니다');
  }

  function handle(ws, info, msg) {
    if (msg.type.startsWith('legacy:')) {
      if (info.role && !info.legacy) throw new ProtocolError('unknown_type', `${msg.action}는 예전 화면 전용입니다`);
      handleLegacy(ws, info, msg);
      return;
    }

    if (msg.type === 'hello') {
      if (!ROLES.includes(msg.role)) throw new ProtocolError('bad_role', 'role은 ui, amr, arm 중 하나');
      if (info.role && info.role !== msg.role) throw new SequencerError('role_locked', '역할을 바꿀 수 없습니다');
      if (msg.role !== 'ui' && clientsOf(msg.role).some((client) => client !== ws)) {
        throw new ProtocolError('duplicate_role', '이미 같은 역할의 로봇이 연결되어 있습니다');
      }
      info.role = msg.role;
      info.name = typeof msg.name === 'string' ? msg.name.slice(0, 40) : null;
      log('info', `#${info.id} ${info.role.toUpperCase()} 연결 (${info.name || 'client'})`);
      sendTo(ws, { type: 'welcome', clientId: info.id, role: info.role, locations: LOCATIONS, items: ITEMS });
      if (info.role === 'ui') {
        sendTo(ws, sequencer.snapshot());
        sendTo(ws, { type: 'log_history', entries: logs });
      } else {
        sequencer.setRobotConnected(info.role, true);
        if (sequencer.state === 'E_STOP') sendTo(ws, { type: 'emergency_stop' });
      }
      return;
    }

    if (msg.type === 'ping') {
      sendTo(ws, { type: 'pong', t: msg.t || null });
      return;
    }

    switch (`${info.role}:${msg.type}`) {
      case 'ui:transport_item': {
        requireRobots('amr', 'arm');
        const task = sequencer.startTransport(msg.item, msg.destination);
        sendTo(ws, { type: 'ack', ref: 'transport_item', taskId: task.id, requestId: msg.requestId || null });
        break;
      }
      case 'ui:move_to': {
        requireRobots('amr');
        const task = sequencer.moveTo(msg.destination);
        sendTo(ws, { type: 'ack', ref: 'move_to', taskId: task.id, requestId: msg.requestId || null });
        break;
      }
      case 'ui:emergency_stop':
        sequencer.emergencyStop();
        broadcastUi({ type: 'alert', level: 'warn', message: '긴급정지 명령 전송' });
        sendTo(ws, { type: 'ack', ref: 'emergency_stop' });
        break;
      case 'ui:resume':
        requireRobots(...(sequencer.task?.kind === 'transport' ? ['amr', 'arm'] : ['amr']));
        sequencer.resume();
        broadcastUi({ type: 'alert', level: 'info', message: '정지 해제 명령 전송' });
        sendTo(ws, { type: 'ack', ref: 'resume' });
        break;
      case 'ui:cancel_task':
        sequencer.cancelTask();
        sendTo(ws, { type: 'ack', ref: 'cancel_task' });
        break;

      case 'amr:move_finish':
        sequencer.onMoveFinish({ destination: msg.destination, ok: msg.ok !== false });
        break;
      case 'amr:robot_pose':
        sequencer.updatePose(msg);
        break;

      case 'arm:work_finish':
        sequencer.onWorkFinish({ destination: msg.destination, ok: msg.ok !== false });
        break;
      case 'arm:move_request':
        sequencer.onArmMoveRequest({ destination: msg.destination });
        break;
      case 'arm:inspection_result':
        sequencer.onInspectionResult(msg);
        log(msg.result === 'defect' ? 'warn' : 'info', `검사 결과: ${msg.result === 'defect' ? '불량' : msg.result === 'normal' ? '정상' : '판정 불가'}`);
        break;
      case 'arm:intervention_request':
        sequencer.onInterventionRequest(msg);
        break;

      case 'amr:camera_frame':
      case 'arm:camera_frame':
        relayCamera(info.role, msg);
        break;

      default:
        throw new ProtocolError('unhandled', `처리할 수 없는 메시지: ${msg.type}`);
    }
  }

  function relayCamera(source, msg) {
    const text = JSON.stringify({
      type: 'camera_frame',
      source,
      stream: msg.stream || 'color',
      format: msg.format || 'jpeg',
      data: msg.data,
    });
    for (const ws of clientsOf('ui')) {
      if (clients.get(ws).legacy) continue;
      if (ws.readyState === WebSocket.OPEN && ws.bufferedAmount < CAMERA_MAX_BUFFER) ws.send(text);
    }
  }

  // 응답 없는 연결 정리
  const heartbeat = setInterval(() => {
    for (const ws of wss.clients) {
      if (!ws.isAlive) {
        ws.terminate();
        continue;
      }
      ws.isAlive = false;
      ws.ping();
    }
  }, heartbeatMs);
  heartbeat.unref();

  return {
    app,
    httpServer,
    wss,
    sequencer,
    listen() {
      return new Promise((resolve) => {
        httpServer.listen(port, host, () => {
          const addr = httpServer.address();
          log('info', `서버 시작 http://${host}:${addr.port}`);
          resolve(addr);
        });
      });
    },
    close() {
      clearInterval(heartbeat);
      sequencer.dispose();
      for (const ws of wss.clients) ws.terminate();
      return new Promise((resolve) => wss.close(() => httpServer.close(() => resolve())));
    },
  };
}

module.exports = { createServer };
