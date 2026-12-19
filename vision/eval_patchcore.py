# 불량 판정 평가 (정확도, 혼동 행렬, CSV)
#   datasets/patchcore/can/test/good, test/defect
#   같은 이름의 .npy(Depth ROI)가 있으면 Depth 검사까지 같이 평가
# python vision/eval_patchcore.py --ckpt models/patchcore/can.ckpt --root datasets/patchcore/can/test --sweep
import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

import _path  # noqa: F401
from atom_vision.depth_inspector import DepthInspector
from atom_vision.patchcore_inspector import PatchCoreConfig, PatchCoreInspector

IMG_EXT = {'.png', '.jpg', '.jpeg', '.bmp'}


def confusion(y_true, y_pred):
    tp = sum(t and p for t, p in zip(y_true, y_pred))
    tn = sum((not t) and (not p) for t, p in zip(y_true, y_pred))
    fp = sum((not t) and p for t, p in zip(y_true, y_pred))
    fn = sum(t and (not p) for t, p in zip(y_true, y_pred))
    return tp, tn, fp, fn


def report(title, y_true, y_pred):
    tp, tn, fp, fn = confusion(y_true, y_pred)
    n = len(y_true)
    acc = (tp + tn) / n if n else 0
    prec = tp / (tp + fp) if tp + fp else 0
    rec = tp / (tp + fn) if tp + fn else 0
    print(f'\n[{title}] {n}장 중 {tp + tn}장 정분류 (정확도 {acc * 100:.1f}%)  precision {prec:.3f}  recall {rec:.3f}')
    print('              예측:정상  예측:불량')
    print(f'  실제:정상    {tn:8d}  {fp:9d}')
    print(f'  실제:불량    {fn:8d}  {tp:9d}')
    return acc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ckpt', default='models/patchcore/can.ckpt')
    ap.add_argument('--root', default='datasets/patchcore/can/test')
    ap.add_argument('--score-threshold', type=float, default=0.5)
    ap.add_argument('--min-area', type=int, default=0)
    ap.add_argument('--sweep', action='store_true')
    ap.add_argument('--csv', default='results/eval_patchcore.csv')
    ap.add_argument('--save-overlay', default=None, help='anomaly map 저장 폴더')
    args = ap.parse_args()

    insp = PatchCoreInspector(PatchCoreConfig(checkpoint=args.ckpt, score_threshold=args.score_threshold,
                                              min_area=args.min_area))
    depth = DepthInspector()
    rows = []
    for label in ('good', 'defect'):
        for p in sorted(Path(args.root, label).glob('*')):
            if p.suffix.lower() not in IMG_EXT:
                continue
            img = cv2.imread(str(p))
            r = insp.infer(img, smooth=False)
            d = None
            npy = p.with_suffix('.npy')
            if npy.exists():
                d = depth.inspect_roi(np.load(npy)).is_defect
            rows.append({'file': str(p), 'label': label, 'score': r.score, 'area': r.defect_area,
                         'patchcore': r.is_defect, 'depth': d})
            if args.save_overlay:
                out = Path(args.save_overlay, label)
                out.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(out / p.name), insp.overlay(img, r))

    if not rows:
        raise SystemExit(f'이미지가 없습니다: {args.root}/good, {args.root}/defect')

    y = [r['label'] == 'defect' for r in rows]
    report('PatchCore (1차)', y, [r['patchcore'] for r in rows])
    if any(r['depth'] is not None for r in rows):
        both = [bool(r['patchcore'] or r['depth']) for r in rows]
        report('PatchCore + Depth (2중)', y, both)

    if args.sweep:
        print('\n임계값별 정확도')
        for t in np.linspace(0.3, 0.95, 14):
            pred = [r['score'] >= t and (args.min_area <= 0 or r['area'] >= args.min_area) for r in rows]
            tp, tn, fp, fn = confusion(y, pred)
            print(f'  thr={t:.2f}  acc={(tp + tn) / len(y) * 100:5.1f}%  FP={fp:3d}  FN={fn:3d}')

    Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
    with open(args.csv, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f'\nCSV 저장: {args.csv}')


if __name__ == '__main__':
    main()
