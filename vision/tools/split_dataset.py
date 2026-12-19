# 라벨링한 이미지를 train/val로 나누고 클래스별 개수 확인
# 입력: 이미지 폴더 + 같은 이름의 YOLO 라벨(.txt) 폴더 (Label Studio 내보내기 결과)
# python vision/tools/split_dataset.py --images export/images --labels export/labels -o datasets/yolo --val 0.2
import argparse
import random
import shutil
from collections import Counter
from pathlib import Path

IMG_EXT = {'.png', '.jpg', '.jpeg', '.bmp'}
NAMES = {0: 'can', 1: 'box'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--images', required=True)
    ap.add_argument('--labels', required=True)
    ap.add_argument('-o', '--out', default='datasets/yolo')
    ap.add_argument('--val', type=float, default=0.2)
    ap.add_argument('--seed', type=int, default=0)
    args = ap.parse_args()

    images = [p for p in sorted(Path(args.images).glob('*')) if p.suffix.lower() in IMG_EXT]
    pairs, no_label = [], []
    for img in images:
        lab = Path(args.labels, img.stem + '.txt')
        if lab.exists():
            pairs.append((img, lab))
        else:
            no_label.append(img.name)

    random.Random(args.seed).shuffle(pairs)
    n_val = int(len(pairs) * args.val)
    splits = {'val': pairs[:n_val], 'train': pairs[n_val:]}

    out = Path(args.out)
    for split, items in splits.items():
        (out / 'images' / split).mkdir(parents=True, exist_ok=True)
        (out / 'labels' / split).mkdir(parents=True, exist_ok=True)
        counts = Counter()
        empty = 0
        for img, lab in items:
            shutil.copy2(img, out / 'images' / split / img.name)
            shutil.copy2(lab, out / 'labels' / split / lab.name)
            lines = [ln.split() for ln in lab.read_text().splitlines() if ln.strip()]
            if not lines:
                empty += 1  # 물체 없는 배경 이미지
            for ln in lines:
                counts[NAMES.get(int(ln[0]), ln[0])] += 1
        print(f'{split}: 이미지 {len(items)}장, 배경만 {empty}장, 박스 {dict(counts)}')

    if no_label:
        print(f'라벨 없는 이미지 {len(no_label)}장 제외 (예: {no_label[:3]})')


if __name__ == '__main__':
    main()
