# 원본 이미지에서 YOLO로 물체를 찾아 ROI만 잘라 PatchCore 데이터셋 만들기
# 배경까지 학습되는 문제가 있어서 물체 영역만 사용. 클래스별 폴더로 저장
# python vision/tools/build_roi_dataset.py datasets/raw/normal --split train/good
#   -> datasets/patchcore/can/train/good, datasets/patchcore/box/train/good
# python vision/tools/build_roi_dataset.py datasets/raw/dent --split test/defect --classes can
import argparse
from pathlib import Path

import cv2

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import _path  # noqa
from atom_vision.roi import crop_roi  # noqa

IMG_EXT = {'.png', '.jpg', '.jpeg', '.bmp'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('-o', '--out', default='datasets/patchcore')
    ap.add_argument('--split', default='train/good', help='train/good, test/good, test/defect')
    ap.add_argument('--weights', default='models/yolo/best.pt')
    ap.add_argument('--classes', nargs='*', default=['can', 'box'])
    ap.add_argument('--conf', type=float, default=0.5)
    ap.add_argument('--size', type=int, default=256)
    ap.add_argument('--margin', type=float, default=0.08)
    ap.add_argument('--depth-dir', default=None, help='Depth 폴더 (.png 16bit 또는 .npy)')
    args = ap.parse_args()

    from ultralytics import YOLO
    yolo = YOLO(args.weights)
    n_img = n_roi = 0
    for p in sorted(Path(args.src).rglob('*')):
        if p.suffix.lower() not in IMG_EXT:
            continue
        img = cv2.imread(str(p))
        if img is None:
            continue
        n_img += 1
        res = yolo.predict(img, conf=args.conf, verbose=False)[0]
        depth = None
        if args.depth_dir:
            for ext in ('.npy', '.png'):
                dp = Path(args.depth_dir, p.stem + ext)
                if dp.exists():
                    import numpy as np
                    depth = np.load(dp) if ext == '.npy' else cv2.imread(str(dp), cv2.IMREAD_UNCHANGED)
                    break
        for i, b in enumerate(res.boxes):
            name = res.names[int(b.cls.item())]
            if args.classes and name not in args.classes:
                continue
            box = b.xyxy[0].tolist()
            roi, bx = crop_roi(img, box, args.size, args.margin)
            out = Path(args.out, name, args.split)
            out.mkdir(parents=True, exist_ok=True)
            stem = f'{p.stem}_{i}'
            cv2.imwrite(str(out / f'{stem}.png'), roi)
            if depth is not None:
                import numpy as np
                x1, y1, x2, y2 = [int(round(v)) for v in box]
                np.save(out / f'{stem}.npy', depth[y1:y2, x1:x2])   # depth는 여백 없이 원래 박스
            n_roi += 1
    print(f'{n_img}장에서 ROI {n_roi}개 저장: {args.out}/<class>/{args.split}')


if __name__ == '__main__':
    main()
