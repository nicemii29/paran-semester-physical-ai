'use strict';

const { EventEmitter } = require('events');
const { LOCATIONS, ITEMS, HOME_LOCATION } = require('./protocol');

// 작업 순서
// 1. 웹에서 작업 요청
// 2. /move_request 로 AMR 작업 장소 이동, /move_finish 대기
// 3. /work_request 로 로봇팔 작업 요청, /work_finish 대기
//    (작업 중 로봇팔이 이동을 요청하면 AMR을 보냈다가 다시 작업 상태로)
// 4. AMR 복귀 이동, /move_finish 대기
// 5. 웹에 작업 완료 전달
//
// 이벤트: send(role, msg), broadcast(msg), log(level, text)

const STATE = {
  IDLE: 'IDLE',
  MOVING: 'MOVING',
  WORKING: 'WORKING',
  WORK_MOVING: 'WORK_MOVING',
  RETURNING: 'RETURNING',
  E_STOP: 'E_STOP',
};

const STATE_LABEL = {
  IDLE: '대기 중',
  MOVING: '이동 중',
  WORKING: '작업 중',
  WORK_MOVING: '랙 운반 중',
  RETURNING: '복귀 중',
  E_STOP: '긴급정지',
};

class SequencerError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

class TaskSequencer extends EventEmitter {
  constructor(opts = {}) {
    super();
    this.moveRetries = opts.moveRetries ?? 1; // 도착 실패 시 다시 보낼 횟수
    this.stepTimeoutMs = opts.stepTimeoutMs ?? 0; // 0이면 시간 제한 없음

    this.state = STATE.IDLE;
    this.stateBeforeStop = null;
    this.currentLocation = HOME_LOCATION;
    this.targetLocation = null;
    this.task = null;
    this.retriesLeft = 0;
    this.stats = { processed: 0, defects: 0 };
    this.lastInspection = null;
    this.robots = { amr: false, arm: false };
    this.timer = null;
    this.nextId = 1;
  }

  // ----- 웹 명령 -----

  startTransport(item, destination) {
    this.checkCanStart();
    if (!Object.hasOwn(LOCATIONS, destination) || LOCATIONS[destination].type !== 'destination') throw new SequencerError('bad_destination', '잘못된 작업 목적지');
    if (!Object.hasOwn(ITEMS, item)) throw new SequencerError('bad_item', `없는 물품: ${item}`);
    this.task = { id: this.nextId++, kind: 'transport', item, destination };
    this.log('info', `작업 #${this.task.id} 시작: ${ITEMS[item].label} -> ${LOCATIONS[destination].label}`);
    this.move(STATE.MOVING, destination);
    return this.task;
  }

  moveTo(destination) {
    this.checkCanStart();
    if (!Object.hasOwn(LOCATIONS, destination)) throw new SequencerError('bad_destination', '잘못된 목적지');
    this.task = { id: this.nextId++, kind: 'move', item: null, destination };
    this.log('info', `이동 #${this.task.id}: ${LOCATIONS[destination].label}`);
    this.move(STATE.MOVING, destination);
    return this.task;
  }

  emergencyStop() {
    if (this.state === STATE.E_STOP) return;
    this.clearTimer();
    this.stateBeforeStop = this.state;
    this.state = STATE.E_STOP;
    this.emit('send', 'amr', { type: 'emergency_stop' });
    this.emit('send', 'arm', { type: 'emergency_stop' });
    this.log('warn', '긴급정지');
    this.publish();
  }

  resume() {
    if (this.state !== STATE.E_STOP) {
      throw new SequencerError('not_stopped', '긴급정지 상태가 아닙니다');
    }
    const prev = this.stateBeforeStop || STATE.IDLE;
    this.stateBeforeStop = null;
    this.state = prev;
    this.emit('send', 'amr', { type: 'resume' });
    this.emit('send', 'arm', { type: 'resume' });
    this.log('info', `정지 해제 (${STATE_LABEL[prev]})`);

    // 정지하면서 Nav2 목표가 취소되므로 이동 중이었다면 다시 보낸다
    if (prev === STATE.MOVING || prev === STATE.RETURNING || prev === STATE.WORK_MOVING) {
      this.sendMove(this.targetLocation);
    } else if (prev === STATE.WORKING) {
      this.startTimer('work_finish');
    }
    this.publish();
  }

  cancelTask() {
    if (this.state === STATE.IDLE) return;
    if (this.state === STATE.E_STOP) {
      throw new SequencerError('estop', '정지 해제 후 취소할 수 있습니다');
    }
    if (this.task) this.task.failed = true;
    this.log('warn', `작업 #${this.task ? this.task.id : '-'} 취소, 복귀`);
    this.emit('send', 'arm', { type: 'work_cancel' });
    this.goHome();
  }

  // ----- 로봇 응답 -----

  onMoveFinish({ destination, ok = true }) {
    const moving = [STATE.MOVING, STATE.RETURNING, STATE.WORK_MOVING];
    if (!moving.includes(this.state)) {
      this.log('warn', `move_finish 무시 (현재 상태 ${this.state})`);
      return;
    }
    if (destination !== this.targetLocation) {
      this.log('warn', `move_finish 목적지가 다름: ${destination} / ${this.targetLocation}`);
      return;
    }
    this.clearTimer();

    if (!ok) {
      if (this.retriesLeft > 0) {
        this.retriesLeft -= 1;
        this.log('warn', `${LOCATIONS[destination].label} 도착 실패, 다시 이동`);
        this.sendMove(destination);
        return;
      }
      this.fail(`${LOCATIONS[destination].label} 도착 실패`);
      return;
    }

    this.currentLocation = destination;
    this.emit('broadcast', { type: 'arrival_notification', destination });

    if (this.state === STATE.WORK_MOVING) {
      this.state = STATE.WORKING;
      this.targetLocation = this.task.destination;
      this.emit('send', 'arm', { type: 'move_finish', destination });
      this.startTimer('work_finish');
      this.publish();
      return;
    }

    if (this.state === STATE.RETURNING || this.task.kind === 'move') {
      this.finish(this.task, !!this.task?.failed);
      return;
    }

    // 작업 장소 도착 -> 로봇팔 작업 요청
    this.state = STATE.WORKING;
    this.emit('send', 'arm', {
      type: 'work_request',
      destination: this.task.destination,
      item: this.task.item,
      taskId: this.task.id,
    });
    this.startTimer('work_finish');
    this.publish();
  }

  onWorkFinish({ destination, ok = true }) {
    if (this.state !== STATE.WORKING) {
      this.log('warn', `work_finish 무시 (현재 상태 ${this.state})`);
      return;
    }
    if (destination !== this.task.destination) {
      this.log('warn', `work_finish 위치가 다름: ${destination} / ${this.task.destination}`);
      return;
    }
    this.clearTimer();
    if (!ok) this.task.failed = true;
    this.log(ok ? 'info' : 'warn', ok ? '로봇팔 작업 완료' : '로봇팔 작업 실패, 복귀');
    this.goHome();
  }

  onArmMoveRequest({ destination }) {
    if (this.state !== STATE.WORKING) {
      throw new SequencerError('bad_state', '작업 중에만 이동 요청 가능');
    }
    this.clearTimer();
    this.log('info', `로봇팔 이동 요청: ${LOCATIONS[destination].label}`);
    this.move(STATE.WORK_MOVING, destination);
  }

  onInspectionResult(result) {
    const validResult = ['normal', 'defect', 'unknown'].includes(result.result) ? result.result : 'unknown';
    const defect = validResult === 'defect';
    if (validResult !== 'unknown') this.stats.processed += 1;
    if (defect) this.stats.defects += 1;
    this.lastInspection = {
      result: validResult,
      score: typeof result.score === 'number' ? result.score : null,
      stage: result.stage || null,
      item: result.item || (this.task && this.task.item) || null,
      at: new Date().toISOString(),
    };
    this.publish();
  }

  onInterventionRequest({ reason }) {
    this.log('error', `사용자 확인 필요: ${reason}`);
    this.emit('broadcast', { type: 'alert', level: 'error', message: `사용자 확인 필요: ${reason}` });
  }

  setRobotConnected(role, connected) {
    if (!(role in this.robots)) return;
    this.robots[role] = connected;
    if (!connected && this.state !== STATE.IDLE && this.state !== STATE.E_STOP) {
      this.log('error', `${role.toUpperCase()} 연결 끊김 (작업 중)`);
      this.emit('broadcast', { type: 'alert', level: 'error', message: `${role.toUpperCase()} 연결이 끊겼습니다` });
      this.emergencyStop();
    }
    this.publish();
  }

  updatePose(pose) {
    this.emit('broadcast', { type: 'robot_pose', x: pose.x, y: pose.y, theta: pose.theta || 0 });
  }

  snapshot() {
    return {
      type: 'robot_status',
      state: this.state,
      label: STATE_LABEL[this.state],
      currentLocation: this.currentLocation,
      targetLocation: this.targetLocation,
      task: this.task,
      stats: { ...this.stats },
      lastInspection: this.lastInspection,
      robots: { ...this.robots },
    };
  }

  dispose() {
    this.clearTimer();
  }

  // ----- 내부 함수 -----

  checkCanStart() {
    if (this.state === STATE.E_STOP) throw new SequencerError('estop', '긴급정지 상태입니다');
    if (this.state !== STATE.IDLE) throw new SequencerError('busy', '이전 작업이 끝나지 않았습니다');
  }

  move(state, destination) {
    this.state = state;
    this.targetLocation = destination;
    this.retriesLeft = this.moveRetries;
    this.sendMove(destination);
    this.publish();
  }

  sendMove(destination) {
    this.emit('send', 'amr', {
      type: 'move_request',
      destination,
      item: this.task ? this.task.item : null,
      taskId: this.task ? this.task.id : null,
    });
    this.startTimer('move_finish');
  }

  goHome() {
    if (this.currentLocation === HOME_LOCATION && this.state !== STATE.MOVING) {
      this.finish(this.task, !!this.task?.failed);
      return;
    }
    this.move(STATE.RETURNING, HOME_LOCATION);
  }

  finish(task, failed = false) {
    this.clearTimer();
    this.state = STATE.IDLE;
    this.task = null;
    this.targetLocation = null;
    if (!failed) this.log('info', `작업 #${task ? task.id : '-'} 완료`);
    const msg = { type: 'robot_update', finish: true, taskId: task ? task.id : null };
    if (failed) msg.failed = true;
    this.emit('broadcast', msg);
    this.publish();
  }

  fail(reason) {
    this.log('error', reason);
    this.emit('broadcast', { type: 'alert', level: 'error', message: reason });
    this.finish(this.task, true);
  }

  startTimer(waitingFor) {
    this.clearTimer();
    if (!this.stepTimeoutMs) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.log('error', `${waitingFor} 응답 없음 (${this.stepTimeoutMs / 1000}초)`);
      this.emergencyStop();
    }, this.stepTimeoutMs);
    if (this.timer.unref) this.timer.unref();
  }

  clearTimer() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  publish() {
    this.emit('broadcast', this.snapshot());
  }

  log(level, text) {
    this.emit('log', level, text);
  }
}

module.exports = { TaskSequencer, SequencerError, STATE, STATE_LABEL };
