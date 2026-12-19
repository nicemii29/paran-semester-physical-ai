# PatchCore 외관 검사 (1차 검사)
# anomalib으로 학습한 체크포인트를 불러와 ROI의 이상 점수와 anomaly map을 구함
# 모델이 내는 값은 정규화 전 거리값이라, 학습 때 정해진 임계값과 min/max로 0~1로 바꿔서 씀
# (학습 임계값이 0.5가 되도록. anomalib 테스트 결과와 같은 기준)
# 연속 프레임에서는 map을 이전 값과 섞어(smoothing) 흔들림을 줄임

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


@dataclass
class PatchCoreConfig:
    checkpoint: str = 'models/patchcore/model.ckpt'
    img_size: int = 256
    threshold: float = 0.5      # 정규화된 anomaly map에서 이상 픽셀로 볼 값
    score_threshold: float = 0.5  # 정규화 점수 기준 (0.5 = 학습 때 임계값)
    min_area: int = 0           # 이상 영역 최소 면적(px), 0이면 점수만 봄
    smoothing: float = 0.7      # 0~1, 클수록 이전 프레임 비중이 큼
    alpha: float = 0.35         # 오버레이 투명도
    device: str = 'auto'


@dataclass
class PatchCoreResult:
    is_defect: bool
    score: float
    defect_area: int
    anomaly_map: np.ndarray      # 0~1

    def to_dict(self) -> dict:
        return {'is_defect': self.is_defect, 'score': round(self.score, 4), 'defect_area': self.defect_area}


class PatchCoreInspector:
    def __init__(self, config: Optional[PatchCoreConfig] = None):
        import torch
        from anomalib.models import Patchcore

        self.cfg = config or PatchCoreConfig()
        self.torch = torch
        if self.cfg.device == 'auto':
            self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        else:
            self.device = self.cfg.device
        self.model = Patchcore.load_from_checkpoint(self.cfg.checkpoint, weights_only=False)
        self.model.eval().to(self.device)
        self._prev_map: Optional[np.ndarray] = None
        self.norm = self._read_norm()

    def _read_norm(self):
        # 학습 때 저장된 임계값, min/max 읽기. 없으면 None (예전 체크포인트)
        try:
            m = self.model.normalization_metrics
            return {
                'image_thr': float(self.model.image_threshold.value),
                'pixel_thr': float(self.model.pixel_threshold.value),
                'score_min': float(m.pred_scores.min), 'score_max': float(m.pred_scores.max),
                'map_min': float(m.anomaly_maps.min), 'map_max': float(m.anomaly_maps.max),
            }
        except Exception:
            return None

    @staticmethod
    def _normalize(x, thr, lo, hi):
        return np.clip((x - thr) / (hi - lo + 1e-8) + 0.5, 0.0, 1.0)

    def reset(self):
        # 새 물체 검사 시작할 때 호출
        self._prev_map = None

    def _to_tensor(self, roi_bgr: np.ndarray):
        rgb = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2RGB)
        if rgb.shape[:2] != (self.cfg.img_size, self.cfg.img_size):
            rgb = cv2.resize(rgb, (self.cfg.img_size, self.cfg.img_size))
        x = (rgb.astype(np.float32) / 255.0 - IMAGENET_MEAN) / IMAGENET_STD
        return self.torch.from_numpy(x.transpose(2, 0, 1)).unsqueeze(0).to(self.device)

    @staticmethod
    def _extract(output):
        # anomalib 버전마다 출력 형태가 달라서 맞춰줌
        if isinstance(output, dict):
            amap, score = output.get('anomaly_map'), output.get('pred_score')
        elif hasattr(output, 'anomaly_map'):
            amap, score = output.anomaly_map, getattr(output, 'pred_score', None)
        else:
            amap, score = output[0], (output[1] if len(output) > 1 else None)
        return amap, score

    def infer(self, roi_bgr: np.ndarray, smooth: bool = True) -> PatchCoreResult:
        with self.torch.no_grad():
            out = self.model(self._to_tensor(roi_bgr))
        amap_t, score_t = self._extract(out)
        amap = amap_t.squeeze().detach().float().cpu().numpy()
        raw_score = float(score_t.squeeze().item()) if score_t is not None else float(amap.max())

        if self.norm:
            n = self.norm
            amap = self._normalize(amap, n['pixel_thr'], n['map_min'], n['map_max'])
            score = float(self._normalize(raw_score, n['image_thr'], n['score_min'], n['score_max']))
        else:
            lo, hi = float(amap.min()), float(amap.max())
            amap = (amap - lo) / (hi - lo + 1e-8)
            score = raw_score

        if smooth and self._prev_map is not None and self._prev_map.shape == amap.shape:
            amap = self.cfg.smoothing * self._prev_map + (1 - self.cfg.smoothing) * amap
        self._prev_map = amap

        mask = (amap >= self.cfg.threshold).astype(np.uint8)
        area = self._largest_area(mask)
        is_defect = score >= self.cfg.score_threshold and (self.cfg.min_area <= 0 or area >= self.cfg.min_area)
        return PatchCoreResult(is_defect, score, area, amap)

    @staticmethod
    def _largest_area(mask: np.ndarray) -> int:
        n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n <= 1:
            return 0
        return int(stats[1:, cv2.CC_STAT_AREA].max())

    def overlay(self, roi_bgr: np.ndarray, result: PatchCoreResult) -> np.ndarray:
        h, w = roi_bgr.shape[:2]
        heat = cv2.applyColorMap((cv2.resize(result.anomaly_map, (w, h)) * 255).astype(np.uint8), cv2.COLORMAP_JET)
        return cv2.addWeighted(heat, self.cfg.alpha, roi_bgr, 1 - self.cfg.alpha, 0)
