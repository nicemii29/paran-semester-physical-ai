'use strict';

// 클라이언트 역할
//  ui  : 웹 화면 (PC, 모바일)
//  amr : 하부 Jetson의 AMR 클라이언트
//  arm : 상부 Jetson의 로봇팔/비전 브리지
const ROLES = ['ui', 'amr', 'arm'];

// 지도 위치. destination만 작업 목적지로 선택 가능
const LOCATIONS = {
  inlet: { label: '투입구', type: 'destination' },
  conveyor1: { label: '컨베이어 1', type: 'destination' },
  conveyor2: { label: '컨베이어 2', type: 'destination' },
  inspection: { label: '검사대', type: 'destination' },
  storage: { label: '적재구역', type: 'destination' },
  charging: { label: '충전소', type: 'station' },
};

const ITEMS = {
  can: { label: '캔' },
  box: { label: '박스' },
};

const HOME_LOCATION = 'charging';

// 예전 화면(legacy.html)의 방 번호. 0번이 Home
const LEGACY_ROOMS = ['charging', 'conveyor1', 'conveyor2', 'inspection', 'storage'];

// 역할별로 보낼 수 있는 메시지와 필수 필드
const SCHEMA = {
  ui: {
    transport_item: ['item', 'destination'],
    move_to: ['destination'],
    emergency_stop: [],
    resume: [],
    cancel_task: [],
    ping: [],
  },
  amr: {
    move_finish: ['destination'],
    robot_pose: ['x', 'y'],
    camera_frame: ['data'],
    ping: [],
  },
  arm: {
    work_finish: ['destination'],
    move_request: ['destination'],
    inspection_result: ['result'],
    intervention_request: ['reason'],
    camera_frame: ['data'],
    ping: [],
  },
};

class ProtocolError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

function parseMessage(raw) {
  let msg;
  try {
    msg = JSON.parse(raw.toString());
  } catch (e) {
    throw new ProtocolError('bad_json', 'JSON 파싱 실패');
  }
  if (!msg || typeof msg !== 'object' || Array.isArray(msg)) {
    throw new ProtocolError('bad_message', '잘못된 메시지 형식');
  }
  // 예전 화면은 type 대신 action을 보냄
  if (msg.type === undefined && typeof msg.action === 'string') {
    msg.type = 'legacy:' + msg.action;
  }
  if (typeof msg.type !== 'string' || msg.type === '') {
    throw new ProtocolError('missing_type', 'type이 없습니다');
  }
  return msg;
}

function validateForRole(role, msg) {
  if (msg.type === 'hello' || msg.type.startsWith('legacy:')) return msg;

  const allowed = SCHEMA[role];
  if (!allowed) throw new ProtocolError('no_role', 'hello로 먼저 역할을 등록해야 합니다');

  const required = Object.hasOwn(allowed, msg.type) ? allowed[msg.type] : null;
  if (!required) throw new ProtocolError('unknown_type', `${role}에서 보낼 수 없는 메시지: ${msg.type}`);

  for (const field of required) {
    if (msg[field] === undefined || msg[field] === null || msg[field] === '') {
      throw new ProtocolError('missing_field', `${msg.type}에 ${field}가 없습니다`);
    }
  }
  if ('destination' in msg && (typeof msg.destination !== 'string' || !Object.hasOwn(LOCATIONS, msg.destination))) {
    throw new ProtocolError('bad_destination', `없는 위치: ${msg.destination}`);
  }
  if (msg.type === 'transport_item') {
    if ((typeof msg.item !== 'string' || !Object.hasOwn(ITEMS, msg.item))) throw new ProtocolError('bad_item', `없는 물품: ${msg.item}`);
    if (LOCATIONS[msg.destination].type !== 'destination') {
      throw new ProtocolError('bad_destination', '작업 목적지가 아닙니다');
    }
  }
  if (msg.type === 'inspection_result' && !['normal', 'defect', 'unknown'].includes(msg.result)) {
    throw new ProtocolError('bad_result', '검사 결과는 normal, defect, unknown 중 하나입니다');
  }
  if (msg.type === 'robot_pose' && ![msg.x, msg.y].every(Number.isFinite)) {
    throw new ProtocolError('bad_pose', '좌표는 유한한 숫자여야 합니다');
  }
  if (msg.type === 'camera_frame' && typeof msg.data !== 'string') {
    throw new ProtocolError('bad_frame', '영상 데이터 형식 오류');
  }
  if ('ok' in msg && typeof msg.ok !== 'boolean') throw new ProtocolError('bad_ok', 'ok는 Boolean이어야 합니다');
  return msg;
}

module.exports = {
  ROLES,
  LOCATIONS,
  ITEMS,
  HOME_LOCATION,
  LEGACY_ROOMS,
  ProtocolError,
  parseMessage,
  validateForRole,
};
