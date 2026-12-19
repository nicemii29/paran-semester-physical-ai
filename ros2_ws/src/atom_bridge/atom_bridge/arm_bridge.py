# 상부 Jetson(Orin NX)에서 실행
# 서버 WebSocket <-> ROS2 (로봇팔 작업, 비전 결과, 카메라)
#   서버 work_request  -> /work_request
#   /work_finish       -> 서버 work_finish
#   /arm_move_request  -> 서버 move_request (랙 운반 등)
#   서버 move_finish   -> /arm_move_finish
#   /vision/inspection_result -> 서버 inspection_result
#   /work_video (CompressedImage) -> 서버 camera_frame

import base64
import json
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Bool, Empty, String

from .ws_link import WsLink, decode_payload, encode_payload


class ArmBridge(Node):
    def __init__(self):
        super().__init__('atom_arm_bridge')
        self.declare_parameter('server_url', 'ws://127.0.0.1:3000/ws')
        self.declare_parameter('camera_topic', '/work_video')
        self.declare_parameter('camera_max_fps', 10.0)

        url = self.get_parameter('server_url').value
        self.cam_period = 1.0 / max(0.5, float(self.get_parameter('camera_max_fps').value))
        self.last_cam = 0.0

        self.pub_work = self.create_publisher(String, '/work_request', 10)
        self.pub_move_finish = self.create_publisher(String, '/arm_move_finish', 10)
        self.pub_cancel = self.create_publisher(Empty, '/work_cancel', 10)
        self.pub_estop = self.create_publisher(Bool, '/emergency_stop', 10)

        self.create_subscription(String, '/work_finish', self.on_work_finish, 10)
        self.create_subscription(String, '/arm_move_request', self.on_arm_move_request, 10)
        self.create_subscription(String, '/vision/inspection_result', self.on_inspection, 10)
        self.create_subscription(String, '/intervention_request', self.on_intervention, 10)
        cam = self.get_parameter('camera_topic').value
        if cam:
            self.create_subscription(CompressedImage, cam, self.on_camera, qos_profile_sensor_data)

        self.link = WsLink(url, 'arm', 'semi-humanoid', self.on_server_message, logger=self.get_logger())
        self.link.start()

    def on_server_message(self, msg):
        t = msg.get('type')
        if t == 'work_request':
            payload = encode_payload(msg['destination'], msg.get('item'))
            self.pub_work.publish(String(data=payload))
            self.get_logger().info(f'/work_request {payload}')
        elif t == 'move_finish':
            self.pub_move_finish.publish(String(data=msg['destination']))
        elif t == 'work_cancel':
            self.pub_cancel.publish(Empty())
        elif t == 'emergency_stop':
            self.pub_estop.publish(Bool(data=True))
            self.get_logger().warn('긴급정지')
        elif t == 'resume':
            self.pub_estop.publish(Bool(data=False))

    def on_work_finish(self, msg):
        p = decode_payload(msg.data)
        self.link.send({'type': 'work_finish', 'destination': p['destination'], 'item': p['item'], 'ok': p['ok']})
        self.get_logger().info(f'/work_finish {msg.data}')

    def on_arm_move_request(self, msg):
        self.link.send({'type': 'move_request', 'destination': msg.data.split(',')[0].strip()})

    def on_inspection(self, msg):
        try:
            data = json.loads(msg.data)
        except ValueError:
            data = {'result': msg.data.strip()}  # "defect" / "normal" 문자열만 와도 처리
        if not isinstance(data, dict):
            return
        data['type'] = 'inspection_result'
        self.link.send(data)

    def on_intervention(self, msg):
        self.link.send({'type': 'intervention_request', 'reason': msg.data or 'unknown'})

    def on_camera(self, msg):
        now = time.monotonic()
        if now - self.last_cam < self.cam_period or not self.link.connected:
            return
        self.last_cam = now
        self.link.send({'type': 'camera_frame', 'stream': 'work',
                        'format': 'png' if 'png' in msg.format.lower() else 'jpeg',
                        'data': base64.b64encode(bytes(msg.data)).decode('ascii')})

    def destroy_node(self):
        self.link.stop()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = ArmBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
