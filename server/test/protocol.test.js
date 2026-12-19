'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {validateForRole} = require('../src/protocol');
test('잘못된 검사 결과와 좌표는 거부', () => {
  assert.throws(() => validateForRole('arm', {type:'inspection_result',result:'bad'}), {code:'bad_result'});
  assert.throws(() => validateForRole('amr', {type:'robot_pose',x:'1',y:0}), {code:'bad_pose'});
  assert.doesNotThrow(() => validateForRole('arm', {type:'inspection_result',result:'unknown'}));
});
test('프로토타입 이름을 명령이나 목적지로 등록할 수 없음', () => {
  assert.throws(() => validateForRole('ui', {type:'constructor'}), {code:'unknown_type'});
  assert.throws(() => validateForRole('ui', {type:'move_to',destination:'toString'}), {code:'bad_destination'});
});
