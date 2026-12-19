# 하부 Jetson(Orin Nano)에서 실행
# 서버 WebSocket <-> ROS2 (/move_request, /move_finish, /emergency_stop, 위치)

import base64
import math
import time

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Bool, String

from .ws_link import WsLink, decode_payload, encode_payload


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class AmrClient(Node):
    def __init__(self):
        super().__init__('atom_amr_client')
        self.declare_parameter('server_url', 'ws://localhost:3000/ws')
        self.declare_parameter('pose_topic', '/amcl_pose')
        self.declare_parameter('pose_type', 'amcl')  # amcl 또는 odom
        self.declare_parameter('pose_rate_hz', 2.0)
        self.declare_parameter('camera_topic', '')
        self.declare_parameter('camera_max_fps', 8.0)

        url = self.get_parameter('server_url').value
        self.pose_period = 1.0 / max(0.1, float(self.get_parameter('pose_rate_hz').value))
        self.cam_period = 1.0 / max(0.5, float(self.get_parameter('camera_max_fps').value))
        self.last_pose = 0.0
        self.last_cam = 0.0

        self.pub_move = self.create_publisher(String, '/move_request', 10)
        self.pub_estop = self.create_publisher(Bool, '/emergency_stop', 10)
        self.create_subscription(String, '/move_finish', self.on_move_finish, 10)

        pose_topic = self.get_parameter('pose_topic').value
        if self.get_parameter('pose_type').value == 'odom':
            self.create_subscription(Odometry, pose_topic, self.on_pose, 10)
        else:
            self.create_subscription(PoseWithCovarianceStamped, pose_topic, self.on_pose, 10)

        cam = self.get_parameter('camera_topic').value
        if cam:
            self.create_subscription(CompressedImage, cam, self.on_camera, qos_profile_sensor_data)

        self.link = WsLink(url, 'amr', 'amr-client', self.on_server_message, logger=self.get_logger())
        self.link.start()

    def on_server_message(self, msg):
        t = msg.get('type')
        if t == 'move_request':
            payload = encode_payload(msg['destination'], msg.get('item'))
            self.pub_move.publish(String(data=payload))
            self.get_logger().info(f'/move_request {payload}')
        elif t == 'emergency_stop':
            self.pub_estop.publish(Bool(data=True))
            self.get_logger().warn('긴급정지')
        elif t == 'resume':
            self.pub_estop.publish(Bool(data=False))

    def on_move_finish(self, msg):
        p = decode_payload(msg.data)
        self.link.send({'type': 'move_finish', 'destination': p['destination'], 'item': p['item'], 'ok': p['ok']})
        self.get_logger().info(f'/move_finish {msg.data}')

    def on_pose(self, msg):
        now = time.monotonic()
        if now - self.last_pose < self.pose_period:
            return
        self.last_pose = now
        p = msg.pose.pose  # Odometry, PoseWithCovarianceStamped 둘 다 pose.pose
        self.link.send({'type': 'robot_pose', 'x': round(p.position.x, 3), 'y': round(p.position.y, 3),
                        'theta': round(yaw_of(p.orientation), 3)})

    def on_camera(self, msg):
        now = time.monotonic()
        if now - self.last_cam < self.cam_period or not self.link.connected:
            return
        self.last_cam = now
        self.link.send({'type': 'camera_frame', 'stream': 'amr',
                        'format': 'png' if 'png' in msg.format.lower() else 'jpeg',
                        'data': base64.b64encode(bytes(msg.data)).decode('ascii')})

    def destroy_node(self):
        self.link.stop()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = AmrClient()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
