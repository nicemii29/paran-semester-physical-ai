# 캔/박스 검출 노드 (YOLO만)
# 상부 카메라에서 캔, 박스 위치를 찾아 로봇팔 쪽으로 보냄
#   입력: /camera/color/image_raw, (선택) /camera/depth/image_raw, /camera/color/camera_info
#   출력: /vision/detections (String, JSON 리스트), /vision/detect/compressed
# depth가 있으면 박스 중심 깊이로 카메라 기준 3D 위치(m)도 같이 보냄

import json
import time

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, CompressedImage, Image
from std_msgs.msg import String

from .inspection_node import image_to_numpy

COLORS = {'can': (40, 40, 220), 'box': (40, 170, 240)}


class DetectorNode(Node):
    def __init__(self):
        super().__init__('atom_detector')
        self.declare_parameter('yolo_weights', 'models/yolo/best.pt')
        self.declare_parameter('classes', ['can', 'box'])
        self.declare_parameter('conf', 0.5)
        self.declare_parameter('imgsz', 640)
        self.declare_parameter('color_topic', '/camera/color/image_raw')
        self.declare_parameter('depth_topic', '/camera/depth/image_raw')
        self.declare_parameter('camera_info_topic', '/camera/color/camera_info')
        self.declare_parameter('max_fps', 10.0)

        from ultralytics import YOLO
        self.yolo = YOLO(self.get_parameter('yolo_weights').value)
        self.classes = list(self.get_parameter('classes').value)
        self.conf = float(self.get_parameter('conf').value)
        self.imgsz = int(self.get_parameter('imgsz').value)
        self.period = 1.0 / max(0.5, float(self.get_parameter('max_fps').value))
        self.last = 0.0
        self.depth = None
        self.intrinsics = None

        self.pub = self.create_publisher(String, '/vision/detections', 10)
        self.pub_img = self.create_publisher(CompressedImage, '/vision/detect/compressed', qos_profile_sensor_data)
        self.create_subscription(Image, self.get_parameter('color_topic').value, self.on_color, qos_profile_sensor_data)
        self.create_subscription(Image, self.get_parameter('depth_topic').value, self.on_depth, qos_profile_sensor_data)
        self.create_subscription(CameraInfo, self.get_parameter('camera_info_topic').value, self.on_info, 10)
        self.get_logger().info(f'detector ready {self.classes}')

    def on_info(self, msg):
        self.intrinsics = (msg.k[0], msg.k[4], msg.k[2], msg.k[5])

    def on_depth(self, msg):
        try:
            d = image_to_numpy(msg)
            self.depth = d.astype(np.float32) * (1000.0 if d.dtype == np.float32 else 1.0)  # mm
        except ValueError as e:
            self.get_logger().warn(str(e))

    def position(self, box):
        if self.depth is None or self.intrinsics is None:
            return None
        fx, fy, cx, cy = self.intrinsics
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        u, v = (x1 + x2) // 2, (y1 + y2) // 2
        r = max(2, min(x2 - x1, y2 - y1) // 8)
        patch = self.depth[max(0, v - r): v + r + 1, max(0, u - r): u + r + 1]
        patch = patch[np.isfinite(patch) & (patch > 0)]
        if patch.size == 0:
            return None
        z = float(np.median(patch)) / 1000.0
        return [round((u - cx) * z / fx, 4), round((v - cy) * z / fy, 4), round(z, 4)]

    def on_color(self, msg):
        now = time.monotonic()
        if now - self.last < self.period:
            return
        self.last = now
        try:
            frame = image_to_numpy(msg)
        except ValueError as e:
            self.get_logger().warn(str(e))
            return

        res = self.yolo.predict(frame, conf=self.conf, imgsz=self.imgsz, verbose=False)[0]
        dets = []
        for b in res.boxes:
            name = res.names[int(b.cls.item())]
            if self.classes and name not in self.classes:
                continue
            box = b.xyxy[0].tolist()
            dets.append({
                'class': name,
                'conf': round(float(b.conf.item()), 3),
                'bbox': [int(round(v)) for v in box],
                'position_m': self.position(box),
            })
            x1, y1, x2, y2 = map(int, box)
            color = COLORS.get(name, (0, 200, 0))
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
            cv2.putText(frame, f'{name} {b.conf.item():.2f}', (x1, max(15, y1 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        dets.sort(key=lambda d: d['conf'], reverse=True)
        self.pub.publish(String(data=json.dumps(dets)))
        ok, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            out = CompressedImage(format='jpeg', data=buf.tobytes())
            out.header = msg.header
            self.pub_img.publish(out)


def main(args=None):
    rclpy.init(args=args)
    node = DetectorNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
