# YOLO 박스 -> PatchCore 입력 ROI
# 비율이 찌그러지거나 물체가 잘리는 문제 때문에 종횡비 유지 + 여백(margin) 추가
# 학습 데이터 만들 때와 추론할 때 같은 함수를 써야 점수가 맞음

from typing import Sequence, Tuple

import cv2
import numpy as np


def expand_box(box: Sequence[float], shape: Tuple[int, int], margin_ratio: float = 0.08,
               min_margin_px: int = 2) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = [float(v) for v in box]
    h, w = shape[:2]
    mx = max(min_margin_px, (x2 - x1) * margin_ratio)
    my = max(min_margin_px, (y2 - y1) * margin_ratio)
    return (
        int(max(0, np.floor(x1 - mx))),
        int(max(0, np.floor(y1 - my))),
        int(min(w, np.ceil(x2 + mx))),
        int(min(h, np.ceil(y2 + my))),
    )


def letterbox(image: np.ndarray, size: int, pad_value: int = 0) -> np.ndarray:
    # 비율 유지하고 남는 부분은 pad_value로 채움
    h, w = image.shape[:2]
    if h == 0 or w == 0:
        raise ValueError('empty image')
    scale = size / max(h, w)
    nh, nw = max(1, int(round(h * scale))), max(1, int(round(w * scale)))
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    resized = cv2.resize(image, (nw, nh), interpolation=interp)
    canvas_shape = (size, size) + image.shape[2:]
    canvas = np.full(canvas_shape, pad_value, dtype=image.dtype)
    top, left = (size - nh) // 2, (size - nw) // 2
    canvas[top:top + nh, left:left + nw] = resized
    return canvas


def crop_roi(image: np.ndarray, box: Sequence[float], size: int = 256,
             margin_ratio: float = 0.08) -> Tuple[np.ndarray, Tuple[int, int, int, int]]:
    bx = expand_box(box, image.shape, margin_ratio)
    x1, y1, x2, y2 = bx
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f'bad box: {box}')
    return letterbox(image[y1:y2, x1:x2], size), bx
