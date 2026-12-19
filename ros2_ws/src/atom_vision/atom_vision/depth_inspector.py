# Depth 형상 검사 (2차 검사)
# PatchCore는 2D 영상이라 작은 찌그러짐, 특히 가운데가 눌린 경우를 잘 못 잡아서 Depth로 한 번 더 확인
#
# 1. YOLO 박스 영역의 Depth에서 위/아래 일부는 빼고 사용
# 2. 0, NaN, 범위 밖 값은 제외
# 3. 가로 분석선마다 카메라에서 가장 가까운 점을 찾아 기준선을 만든다 (정상 캔이면 거의 세로 직선)
# 4. 1차: 기준선 x가 직선에서 크게 벗어나는 줄이 연속 N번 이상이면 불량
# 5. 2차: 기준선과 좌우 세로선에서 깊이가 크게 달라지는 줄이 연속 N번 이상이면 불량

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np


@dataclass
class DepthInspectorConfig:
    trim_top: float = 0.15          # 캔 윗부분 제외 비율
    trim_bottom: float = 0.15       # 바닥 쪽 제외 비율
    num_lines: int = 24             # 가로 분석선 개수
    min_depth: float = 150.0        # mm
    max_depth: float = 1500.0       # mm
    min_valid_ratio: float = 0.35   # 분석선에서 유효 픽셀 비율이 이보다 작으면 건너뜀
    smooth_kernel: int = 5          # 노이즈 줄이기용 중앙값 필터 크기
    tie_tolerance_mm: float = 1.5   # 가장 가까운 점 후보 범위
    x_jump_ratio: float = 0.10      # 1차 기준 (ROI 폭 대비)
    x_jump_min_px: int = 3
    x_consecutive: int = 2
    side_offsets: tuple = (0.0, 0.11, 0.22)  # 기준선에서 떨어진 세로선 위치 (ROI 폭 대비, 좌우)
    side_window: int = 2
    depth_jump_mm: float = 4.0      # 2차 기준 (mm)
    depth_consecutive: int = 2
    min_lines: int = 6


@dataclass
class DepthResult:
    is_defect: Optional[bool]       # None이면 판정 불가 (Depth 없음)
    reason: str
    baseline_x: List[int] = field(default_factory=list)
    baseline_depth: List[float] = field(default_factory=list)
    line_rows: List[int] = field(default_factory=list)
    x_run: int = 0
    depth_run: int = 0
    valid_lines: int = 0

    def to_dict(self):
        return {
            'is_defect': self.is_defect,
            'reason': self.reason,
            'x_run': self.x_run,
            'depth_run': self.depth_run,
            'valid_lines': self.valid_lines,
        }


def median_filter_1d(values, valid, k):
    out = np.full(values.shape, np.inf, dtype=np.float64)
    half = max(0, k // 2)
    n = values.shape[0]
    for i in np.flatnonzero(valid):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        out[i] = np.median(values[lo:hi][valid[lo:hi]])
    return out


def line_residual(t, y):
    # 직선으로 맞춘 뒤 남는 값. 카메라가 기울어 있어도 되게 직선 기준으로 비교
    # 찌그러진 부분이 직선을 끌고 가지 않게 튀는 값은 빼고 한 번 더 맞춤
    if len(t) < 3:
        return np.zeros_like(y)
    a, b = np.polyfit(t, y, 1)
    res = y - (a * t + b)
    mad = np.median(np.abs(res - np.median(res))) * 1.4826 + 1e-6
    keep = np.abs(res) <= max(2.5 * mad, 1e-3)
    if keep.sum() >= 3:
        a, b = np.polyfit(t[keep], y[keep], 1)
    return y - (a * t + b)


def max_run(flags):
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f else 0
        best = max(best, cur)
    return best


class DepthInspector:
    def __init__(self, config=None):
        self.cfg = config or DepthInspectorConfig()

    def inspect_roi(self, depth_roi, depth_scale_mm=1.0):
        # depth_roi: uint16(mm) 또는 float. 32FC1(m)이면 depth_scale_mm=1000
        cfg = self.cfg
        if depth_roi is None or depth_roi.ndim != 2 or min(depth_roi.shape) < 8:
            return DepthResult(None, 'ROI가 너무 작음')

        depth = depth_roi.astype(np.float64) * depth_scale_mm
        h, w = depth.shape
        top = int(round(h * cfg.trim_top))
        bottom = h - int(round(h * cfg.trim_bottom))
        if bottom - top < cfg.min_lines:
            return DepthResult(None, '분석 영역이 너무 작음')

        valid = np.isfinite(depth) & (depth >= cfg.min_depth) & (depth <= cfg.max_depth)
        rows = np.linspace(top, bottom - 1, num=min(cfg.num_lines, bottom - top)).round().astype(int)

        base_x, base_d, used_rows = [], [], []
        prev_x = w / 2.0
        for r in rows:
            v = valid[r]
            if v.mean() < cfg.min_valid_ratio:
                continue
            smooth = median_filter_1d(depth[r], v, cfg.smooth_kernel)
            # 캔 앞면은 거의 평평해서 그냥 최소값 위치를 쓰면 노이즈 때문에 좌우로 튐
            # 최소값 근처 후보 중 이전 줄과 가까운 점을 고른다
            cand = np.flatnonzero(smooth <= smooth.min() + cfg.tie_tolerance_mm)
            x = int(cand[np.argmin(np.abs(cand - prev_x))])
            prev_x = x
            base_x.append(x)
            base_d.append(float(smooth[x]))
            used_rows.append(int(r))

        n = len(used_rows)
        if n < cfg.min_lines:
            return DepthResult(None, f'유효 분석선 부족 ({n})', base_x, base_d, used_rows, valid_lines=n)

        rows_arr = np.asarray(used_rows, dtype=np.float64)

        # 1차: 기준선 x 이탈
        x_thr = max(cfg.x_jump_min_px, cfg.x_jump_ratio * w)
        x_res = line_residual(rows_arr, np.asarray(base_x, dtype=np.float64))
        x_run = max_run([abs(e) >= x_thr for e in x_res])

        # 2차: 세로선별 깊이 변화
        ref_x = int(np.median(base_x))
        columns = sorted({ref_x + s * int(round(o * w)) for o in cfg.side_offsets for s in (-1, 1)})
        side_runs = []
        for sx in columns:
            if sx - cfg.side_window < 0 or sx + cfg.side_window >= w:
                continue
            series = []
            for r in used_rows:
                seg = depth[r, sx - cfg.side_window: sx + cfg.side_window + 1]
                seg_v = valid[r, sx - cfg.side_window: sx + cfg.side_window + 1]
                series.append(float(np.median(seg[seg_v])) if seg_v.any() else np.nan)
            series = np.asarray(series)
            ok = np.isfinite(series)
            if ok.sum() < cfg.min_lines:
                continue
            res = np.zeros(series.shape)
            res[ok] = line_residual(rows_arr[ok], series[ok])
            side_runs.append(max_run([bool(ok[i] and abs(res[i]) >= cfg.depth_jump_mm) for i in range(len(series))]))
        depth_run = max(side_runs) if side_runs else 0

        reasons = []
        if x_run >= cfg.x_consecutive:
            reasons.append(f'기준선 이탈 {x_run}줄 연속')
        if depth_run >= cfg.depth_consecutive:
            reasons.append(f'깊이 변화 {depth_run}줄 연속')

        return DepthResult(
            is_defect=bool(reasons),
            reason=', '.join(reasons) if reasons else '정상',
            baseline_x=base_x,
            baseline_depth=base_d,
            line_rows=used_rows,
            x_run=x_run,
            depth_run=depth_run,
            valid_lines=n,
        )

    def inspect(self, depth_image, box, depth_scale_mm=1.0):
        # 전체 Depth 영상 + YOLO 박스(x1, y1, x2, y2). Depth가 컬러에 정합되어 있어야 함
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        hh, ww = depth_image.shape[:2]
        x1, x2 = max(0, x1), min(ww, x2)
        y1, y2 = max(0, y1), min(hh, y2)
        if x2 <= x1 or y2 <= y1:
            return DepthResult(None, '박스가 영상 밖')
        return self.inspect_roi(depth_image[y1:y2, x1:x2], depth_scale_mm)
