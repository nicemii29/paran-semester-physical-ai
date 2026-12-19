import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
from augment import augment_roi, augment_yolo, gamma, hflip_labels  # noqa: E402


def test_hflip_labels_mirrors_center_x():
    assert hflip_labels(['0 0.250000 0.5 0.1 0.2']) == ['0 0.750000 0.5 0.1 0.2']
    assert hflip_labels(['', 'bad']) == []


def test_augment_keeps_shape_and_dtype():
    rng = np.random.default_rng(0)
    img = np.full((64, 48, 3), 128, np.uint8)
    out = augment_roi(img, rng)
    assert out.shape == img.shape and out.dtype == np.uint8
    out2, labels = augment_yolo(img, ['1 0.3 0.4 0.2 0.2'], rng)
    assert out2.shape == img.shape and len(labels) == 1


def test_gamma_identity():
    img = np.arange(256, dtype=np.uint8).reshape(16, 16)
    assert np.array_equal(gamma(img, 1.0), img)
