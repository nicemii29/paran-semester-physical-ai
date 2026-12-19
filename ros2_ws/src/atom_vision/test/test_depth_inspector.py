import numpy as np
import pytest

from atom_vision.depth_inspector import DepthInspector, DepthInspectorConfig
from atom_vision.roi import crop_roi, expand_box, letterbox


def make_can(h=120, w=70, dist=420.0, radius_px=30, mm_per_px=1.1, noise=0.6, seed=0):
    # 카메라를 보고 서 있는 캔 모양 depth (mm)
    rng = np.random.default_rng(seed)
    cx = w / 2
    x = np.arange(w)
    dx = np.clip(np.abs(x - cx), 0, radius_px)
    r_mm = radius_px * mm_per_px
    profile = dist + r_mm - np.sqrt(np.maximum(r_mm ** 2 - (dx * mm_per_px) ** 2, 0))
    depth = np.tile(profile, (h, 1)) + rng.normal(0, noise, (h, w))
    depth[:, np.abs(x - cx) > radius_px] = 0          # 배경은 무효(0)
    return depth.astype(np.float32), cx


def dent(depth, cx, row_from, row_to, depth_mm=9.0, width=10, shift=0):
    d = depth.copy()
    h, w = d.shape
    yy, xx = np.mgrid[0:h, 0:w]
    cy = (row_from + row_to) / 2
    sy = (row_to - row_from) / 2
    blob = depth_mm * np.exp(-(((xx - (cx + shift)) / width) ** 2 + ((yy - cy) / sy) ** 2))
    d[d > 0] += blob[d > 0]
    return d


def test_normal_can_passes():
    depth, _ = make_can()
    r = DepthInspector().inspect_roi(depth)
    assert r.is_defect is False, r.reason
    assert r.valid_lines >= 6


@pytest.mark.parametrize('seed', range(5))
def test_normal_can_is_stable_under_noise(seed):
    depth, _ = make_can(noise=1.0, seed=seed)
    assert DepthInspector().inspect_roi(depth).is_defect is False


def test_center_dent_detected():
    depth, cx = make_can()
    bad = dent(depth, cx, 45, 80)
    r = DepthInspector().inspect_roi(bad)
    assert r.is_defect is True
    assert r.x_run >= 2 or r.depth_run >= 2


def test_side_dent_detected_by_side_lines():
    depth, cx = make_can()
    # 옆면이 짧고 깊게 접힌 경우
    bad = dent(depth, cx, 50, 62, depth_mm=12.0, width=6, shift=15)
    r = DepthInspector().inspect_roi(bad)
    assert r.is_defect is True
    assert r.depth_run >= 2


def test_missing_depth_is_undetermined():
    depth = np.zeros((100, 60), dtype=np.uint16)
    r = DepthInspector().inspect_roi(depth)
    assert r.is_defect is None


def test_meters_input_with_scale():
    depth, cx = make_can()
    r = DepthInspector().inspect_roi(depth / 1000.0, depth_scale_mm=1000.0)
    assert r.is_defect is False


def test_inspect_with_box_on_full_frame():
    depth, cx = make_can()
    frame = np.zeros((480, 640), dtype=np.float32)
    frame[200:320, 300:370] = depth
    insp = DepthInspector(DepthInspectorConfig())
    assert insp.inspect(frame, (300, 200, 370, 320)).is_defect is False
    assert insp.inspect(frame, (700, 500, 800, 600)).is_defect is None


def test_roi_keeps_aspect_and_margin():
    img = np.full((480, 640, 3), 255, np.uint8)
    roi, box = crop_roi(img, (300, 100, 340, 300), size=256, margin_ratio=0.1)
    assert roi.shape == (256, 256, 3)
    assert box[0] < 300 and box[2] > 340
    # 세로로 긴 박스면 좌우가 0으로 채워져야 함
    assert roi[:, 0].max() == 0 and roi[128, 128].min() == 255


def test_expand_box_clips_to_image():
    assert expand_box((0, 0, 10, 10), (20, 20), margin_ratio=0.5) == (0, 0, 15, 15)


def test_letterbox_square_passthrough():
    img = np.arange(16, dtype=np.uint8).reshape(4, 4)
    assert letterbox(img, 4).shape == (4, 4)
