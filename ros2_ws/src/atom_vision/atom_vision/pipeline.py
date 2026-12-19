# YOLO -> ROI -> PatchCore(1차) + Depth(2차)
# Jetson 메모리가 부족해서 전체 영상 대신 YOLO로 자른 ROI만 PatchCore에 넣음
# PatchCore는 캔, 박스 따로 학습한 모델을 씀 (정상 모양이 달라서 한 모델로 하면 점수가 안 맞음)
# Depth 검사는 원통 모양 기준이라 캔에만 적용

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import cv2
import numpy as np

from .depth_inspector import DepthInspector, DepthInspectorConfig, DepthResult  # noqa: F401
from .roi import crop_roi


@dataclass
class Detection:
    box: Sequence[float]        # x1, y1, x2, y2
    cls: int
    name: str
    conf: float


@dataclass
class InspectionResult:
    detection: Detection
    result: str                         # 'normal' | 'defect' | 'unknown'
    stage: str                          # 'patchcore' | 'depth' | 'both' | 'none'
    score: float
    patchcore: Optional[dict] = None
    depth: Optional[dict] = None
    position_m: Optional[List[float]] = None   # 카메라 기준 x, y, z (m)
    roi_box: Optional[Sequence[int]] = None

    def to_dict(self) -> dict:
        return {
            'result': self.result,
            'stage': self.stage,
            'score': round(float(self.score), 4),
            'class': self.detection.name,
            'conf': round(float(self.detection.conf), 3),
            'bbox': [int(round(v)) for v in self.detection.box],
            'position_m': self.position_m,
            'patchcore': self.patchcore,
            'depth': self.depth,
        }


@dataclass
class PipelineConfig:
    yolo_weights: str = 'models/yolo/best.pt'
    target_classes: List[str] = field(default_factory=lambda: ['can', 'box'])
    depth_classes: List[str] = field(default_factory=lambda: ['can'])
    conf: float = 0.5
    imgsz: int = 640
    roi_size: int = 256
    roi_margin: float = 0.08
    depth_scale_mm: float = 1.0       # 16UC1은 1.0, 32FC1은 1000.0
    use_depth: bool = True


class TwoStageInspector:
    def __init__(self, cfg: PipelineConfig, patchcore=None, depth_cfg: Optional[DepthInspectorConfig] = None):
        # patchcore: {'can': PatchCoreInspector, 'box': PatchCoreInspector} 또는 None
        from ultralytics import YOLO

        self.cfg = cfg
        self.yolo = YOLO(cfg.yolo_weights)
        self.patchcore = patchcore or {}
        self.depth = DepthInspector(depth_cfg)

    def reset(self):
        for pc in self.patchcore.values():
            pc.reset()

    def detect(self, color_bgr: np.ndarray) -> List[Detection]:
        res = self.yolo.predict(color_bgr, conf=self.cfg.conf, imgsz=self.cfg.imgsz, verbose=False)[0]
        names = res.names
        dets = []
        for b in res.boxes:
            cls = int(b.cls.item())
            name = names.get(cls, str(cls)) if isinstance(names, dict) else names[cls]
            if self.cfg.target_classes and name not in self.cfg.target_classes:
                continue
            dets.append(Detection(b.xyxy[0].tolist(), cls, name, float(b.conf.item())))
        return sorted(dets, key=lambda d: d.conf, reverse=True)

    def inspect(self, color_bgr: np.ndarray, depth: Optional[np.ndarray] = None,
                intrinsics: Optional[Sequence[float]] = None) -> List[InspectionResult]:
        results = []
        for det in self.detect(color_bgr):
            results.append(self.inspect_detection(color_bgr, depth, det, intrinsics))
        return results

    def inspect_detection(self, color_bgr, depth, det: Detection, intrinsics=None) -> InspectionResult:
        roi, roi_box = crop_roi(color_bgr, det.box, self.cfg.roi_size, self.cfg.roi_margin)

        model = self.patchcore.get(det.name)
        pc = model.infer(roi) if model is not None else None
        dr: Optional[DepthResult] = None
        if self.cfg.use_depth and depth is not None and det.name in self.cfg.depth_classes:
            dr = self.depth.inspect(depth, det.box, self.cfg.depth_scale_mm)

        pc_bad = bool(pc and pc.is_defect)
        dp_bad = bool(dr and dr.is_defect)
        if pc is None and (dr is None or dr.is_defect is None):
            verdict, stage = 'unknown', 'none'
        elif pc_bad or dp_bad:
            verdict = 'defect'
            stage = 'both' if (pc_bad and dp_bad) else ('patchcore' if pc_bad else 'depth')
        else:
            verdict, stage = 'normal', 'both' if (pc is not None and dr is not None) else ('patchcore' if pc else 'depth')

        return InspectionResult(
            detection=det,
            result=verdict,
            stage=stage,
            score=pc.score if pc else (1.0 if dp_bad else 0.0),
            patchcore=pc.to_dict() if pc else None,
            depth=dr.to_dict() if dr else None,
            position_m=self._position(depth, det.box, intrinsics),
            roi_box=roi_box,
        )

    def _position(self, depth, box, intrinsics) -> Optional[List[float]]:
        # 박스 중심 주변 깊이로 3D 위치 계산 (로봇팔에 전달)
        if depth is None or intrinsics is None:
            return None
        fx, fy, cx, cy = intrinsics
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        u, v = (x1 + x2) // 2, (y1 + y2) // 2
        r = max(2, min(x2 - x1, y2 - y1) // 8)
        patch = depth[max(0, v - r): v + r + 1, max(0, u - r): u + r + 1].astype(np.float64) * self.cfg.depth_scale_mm
        patch = patch[np.isfinite(patch) & (patch > 0)]
        if patch.size == 0:
            return None
        z = float(np.median(patch)) / 1000.0
        return [round((u - cx) * z / fx, 4), round((v - cy) * z / fy, 4), round(z, 4)]

    def draw(self, image: np.ndarray, results: List[InspectionResult]) -> np.ndarray:
        out = image.copy()
        for r in results:
            x1, y1, x2, y2 = [int(round(v)) for v in r.detection.box]
            color = (60, 60, 230) if r.result == 'defect' else (80, 180, 60) if r.result == 'normal' else (160, 160, 160)
            cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
            label = {'defect': 'DEFECT', 'normal': 'OK'}.get(r.result, '?')
            text = f'{r.detection.name} {label} {r.score:.2f}'
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            cv2.rectangle(out, (x1, max(0, y1 - th - 8)), (x1 + tw + 6, y1), color, -1)
            cv2.putText(out, text, (x1 + 3, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
        return out
