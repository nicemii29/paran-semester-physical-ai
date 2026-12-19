# 불량 검사 노드
# Astra 컬러/Depth 영상을 받아 YOLO + PatchCore + Depth 검사
#   입력: /camera/color/image_raw, /camera/depth/image_raw, /camera/color/camera_info
#         /vision/inspect_request (String, 물품 이름) -> 검사 1번 실행
#   출력: /vision/inspection_result (String, JSON), /vision/annotated/compressed
# vote_frames 장의 결과를 모아서 다수결로 판정
# Jetson에서 OpenCV 버전 충돌 때문에 cv_bridge 대신 직접 numpy로 변환

import json
import threading
from collections import Counter

import cv2
import message_filters
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, CompressedImage, Image
from std_msgs.msg import String

from .depth_inspector import DepthInspectorConfig
from .patchcore_inspector import PatchCoreConfig, PatchCoreInspector
from .pipeline import PipelineConfig, TwoStageInspector


def image_to_numpy(msg: Image) -> np.ndarray:
    enc = msg.encoding.lower()
    if enc in ('bgr8', 'rgb8'):
        arr = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.step // 1)[:, :msg.width * 3]
        arr = arr.reshape(msg.height, msg.width, 3)
        return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR) if enc == 'rgb8' else arr.copy()
    if enc in ('16uc1', 'mono16'):
        arr = np.frombuffer(msg.data, dtype=np.uint16).reshape(msg.height, msg.step // 2)[:, :msg.width]
        return arr.copy()
    if enc == '32fc1':
        arr = np.frombuffer(msg.data, dtype=np.float32).reshape(msg.height, msg.step // 4)[:, :msg.width]
        return arr.copy()
    raise ValueError(f'unsupported encoding: {msg.encoding}')


class InspectionNode(Node):
    def __init__(self):
        super().__init__('atom_inspection')
        p = self.declare_parameter
        p('yolo_weights', 'models/yolo/best.pt')
        p('patchcore_can', 'models/patchcore/can.ckpt')
        p('patchcore_box', '')  # 비워 두면 박스는 검출만 하고 PatchCore 검사 안 함
        p('target_classes', ['can', 'box'])
        p('conf', 0.5)
        p('color_topic', '/camera/color/image_raw')
        p('depth_topic', '/camera/depth/image_raw')
        p('camera_info_topic', '/camera/color/camera_info')
        p('vote_frames', 5)
        p('continuous', False)           # 디버깅용: 요청 없이 계속 검사
        p('use_depth', True)
        p('patchcore_score_threshold', 0.5)
        p('depth_jump_mm', 4.0)
        p('annotated_topic', '/vision/annotated/compressed')
        g = lambda n: self.get_parameter(n).value  # noqa: E731

        models = {}
        for name in ('can', 'box'):
            ckpt = g('patchcore_' + name)
            if ckpt:
                models[name] = PatchCoreInspector(PatchCoreConfig(
                    checkpoint=ckpt, score_threshold=float(g('patchcore_score_threshold'))))
        self.inspector = TwoStageInspector(
            PipelineConfig(yolo_weights=g('yolo_weights'), target_classes=list(g('target_classes')),
                           conf=float(g('conf')), use_depth=bool(g('use_depth'))),
            patchcore=models,
            depth_cfg=DepthInspectorConfig(depth_jump_mm=float(g('depth_jump_mm'))),
        )
        self.vote_frames = int(g('vote_frames'))
        self.continuous = bool(g('continuous'))

        self.pub_result = self.create_publisher(String, '/vision/inspection_result', 10)
        self.pub_annot = self.create_publisher(CompressedImage, g('annotated_topic'), qos_profile_sensor_data)
        self.create_subscription(String, '/vision/inspect_request', self.on_request, 10)
        self.create_subscription(CameraInfo, g('camera_info_topic'), self.on_info, 10)

        color_sub = message_filters.Subscriber(self, Image, g('color_topic'), qos_profile=qos_profile_sensor_data)
        depth_sub = message_filters.Subscriber(self, Image, g('depth_topic'), qos_profile=qos_profile_sensor_data)
        self.sync = message_filters.ApproximateTimeSynchronizer([color_sub, depth_sub], queue_size=5, slop=0.05)
        self.sync.registerCallback(self.on_frames)

        self.intrinsics = None
        self.lock = threading.Lock()
        self.busy = False
        self.request_item = None
        self.votes = []
        self.get_logger().info('inspection node ready')

    def on_info(self, msg: CameraInfo):
        self.intrinsics = (msg.k[0], msg.k[4], msg.k[2], msg.k[5])

    def on_request(self, msg: String):
        with self.lock:
            self.request_item = msg.data.strip() or 'none'
            self.votes = []
        self.inspector.reset()
        self.get_logger().info(f'inspect request: {self.request_item}')

    def on_frames(self, color_msg: Image, depth_msg: Image):
        if self.busy:
            return  # 추론 중이면 프레임 건너뜀
        with self.lock:
            active = self.request_item is not None or self.continuous
        if not active:
            return
        self.busy = True
        try:
            color = image_to_numpy(color_msg)
            depth = image_to_numpy(depth_msg)
            self.inspector.cfg.depth_scale_mm = 1000.0 if depth.dtype == np.float32 else 1.0
            results = self.inspector.inspect(color, depth, self.intrinsics)
            self.publish_annotated(color, results, color_msg.header)
            candidates = [r for r in results if not self.request_item or self.request_item == 'none' or r.detection.name == self.request_item]
            if candidates:
                self.add_vote(candidates[0])
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f'inspection failed: {e}')
        finally:
            self.busy = False

    def add_vote(self, r):
        with self.lock:
            self.votes.append(r)
            if len(self.votes) < self.vote_frames:
                return
            votes, item = self.votes, self.request_item or 'none'
            self.votes = []
            if not self.continuous:
                self.request_item = None

        tally = Counter(v.result for v in votes if v.result != 'unknown')
        defect = tally.get('defect', 0) * 2 >= max(1, sum(tally.values())) and tally.get('defect', 0) > 0
        verdict = 'defect' if defect else 'normal' if tally.get('normal', 0) > len(votes) / 2 else 'unknown'
        matching = [v for v in votes if v.result == verdict]
        best = max(matching or votes, key=lambda v: v.score)
        stages = Counter(v.stage for v in votes if v.result == 'defect')
        out = best.to_dict()
        out.update({
            'result': verdict,
            'stage': stages.most_common(1)[0][0] if defect and stages else out['stage'],
            'item': item,
            'votes': dict(tally),
        })
        self.pub_result.publish(String(data=json.dumps(out, ensure_ascii=False)))
        self.get_logger().info(f"result: {out['result']} ({out['stage']}) votes={dict(tally)}")

    def publish_annotated(self, color, results, header):
        img = self.inspector.draw(color, results)
        ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            msg = CompressedImage(format='jpeg', data=buf.tobytes())
            msg.header = header
            self.pub_annot.publish(msg)


def main(args=None):
    rclpy.init(args=args)
    node = InspectionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
