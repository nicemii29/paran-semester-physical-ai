# 서버 WebSocket 연결 (끊기면 다시 접속)
# rclpy spin과 따로 돌도록 스레드에서 실행

import json
import threading
import time

import websocket  # pip install websocket-client


class WsLink:
    def __init__(self, url, role, name, on_message, logger=None, reconnect_sec=3.0):
        self.url = url
        self.role = role
        self.name = name
        self.on_message = on_message
        self.reconnect_sec = reconnect_sec
        self.logger = logger
        self.app = None
        self.connected_event = threading.Event()
        self.stop_event = threading.Event()
        self.send_lock = threading.Lock()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.app:
            self.app.close()

    @property
    def connected(self):
        return self.connected_event.is_set()

    def send(self, msg):
        if not self.connected or self.app is None:
            return False
        try:
            with self.send_lock:
                self.app.send(json.dumps(msg, ensure_ascii=False))
            return True
        except Exception as e:
            self.warn(f'send 실패: {e}')
            return False

    def run(self):
        while not self.stop_event.is_set():
            self.app = websocket.WebSocketApp(
                self.url,
                on_open=self.on_open,
                on_message=self.on_raw_message,
                on_close=self.on_close,
            )
            self.app.run_forever(ping_interval=10, ping_timeout=5)
            self.connected_event.clear()
            if not self.stop_event.is_set():
                time.sleep(self.reconnect_sec)

    def on_open(self, app):
        app.send(json.dumps({'type': 'hello', 'role': self.role, 'name': self.name}))
        self.connected_event.set()
        if self.logger:
            self.logger.info(f'서버 연결됨 {self.url} ({self.role})')

    def on_raw_message(self, _app, raw):
        try:
            msg = json.loads(raw)
        except ValueError:
            self.warn('JSON 아님')
            return
        if msg.get('type') == 'error':
            self.warn(f"서버 오류 [{msg.get('code')}] {msg.get('message')}")
        try:
            self.on_message(msg)
        except Exception as e:
            self.warn(f'메시지 처리 오류: {e}')

    def on_close(self, _app, code, reason):
        if self.connected:
            self.warn(f'연결 끊김 ({code}), {self.reconnect_sec}초 후 재접속')

    def warn(self, text):
        if self.logger:
            self.logger.warn(text)


# 토픽 문자열 형식: "ROOM,ITEM" 또는 실패 시 "ROOM,ITEM,FAIL"
def encode_payload(destination, item=None, status=None):
    parts = [destination, item or 'none']
    if status:
        parts.append(status)
    return ','.join(parts)


def decode_payload(text):
    parts = [p.strip() for p in text.split(',')]
    destination = parts[0] if parts else ''
    item = parts[1] if len(parts) > 1 and parts[1] else 'none'
    status = parts[2].upper() if len(parts) > 2 else 'OK'
    return {'destination': destination, 'item': item, 'ok': status != 'FAIL'}
