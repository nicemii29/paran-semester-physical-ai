# 데이터 증강 (밝기, 감마, 노이즈, 블러, 회전, 좌우반전)
#   roi : PatchCore 정상 이미지용, 약하게만 변형
#   yolo: YOLO 이미지 + 라벨, 좌우반전 시 라벨 x도 같이 뒤집음
# python vision/tools/augment.py roi datasets/patchcore/train/good -n 2
# python vision/tools/augment.py yolo datasets/yolo/images/train --labels datasets/yolo/labels/train
import argparse
from pathlib import Path

import cv2
import numpy as np

IMG_EXT = {'.png', '.jpg', '.jpeg', '.bmp'}


def brightness_contrast(img, alpha, beta):
    return cv2.convertScaleAbs(img, alpha=alpha, beta=beta)


def gamma(img, g):
    lut = np.clip(((np.arange(256) / 255.0) ** (1.0 / g)) * 255.0, 0, 255).astype(np.uint8)
    return cv2.LUT(img, lut)


def gaussian_noise(img, sigma, rng):
    noise = rng.normal(0, sigma, img.shape).astype(np.int16)
    return np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)


def blur(img, k):
    k = int(k) | 1
    return cv2.GaussianBlur(img, (k, k), 0)


def rotate(img, deg):
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    return cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REPLICATE)


def hflip_labels(lines):
    # 라벨 cls cx cy w h 에서 cx -> 1-cx
    out = []
    for ln in lines:
        parts = ln.split()
        if len(parts) < 5:
            continue
        parts[1] = f'{1.0 - float(parts[1]):.6f}'
        out.append(' '.join(parts))
    return out


def augment_roi(img, rng):
    x = brightness_contrast(img, rng.uniform(0.85, 1.15), rng.uniform(-20, 20))
    if rng.random() < 0.5:
        x = gamma(x, rng.uniform(0.8, 1.25))
    if rng.random() < 0.4:
        x = gaussian_noise(x, rng.uniform(2, 6), rng)
    if rng.random() < 0.3:
        x = blur(x, rng.choice([3, 5]))
    if rng.random() < 0.5:
        x = rotate(x, rng.uniform(-5, 5))
    return x


def augment_yolo(img, labels, rng):
    # 회전, 크기 변형은 ultralytics 학습 옵션으로 처리
    x = brightness_contrast(img, rng.uniform(0.7, 1.3), rng.uniform(-35, 35))
    if rng.random() < 0.5:
        x = gamma(x, rng.uniform(0.7, 1.4))
    if rng.random() < 0.5:
        x = gaussian_noise(x, rng.uniform(3, 10), rng)
    if rng.random() < 0.3:
        x = blur(x, rng.choice([3, 5, 7]))
    if rng.random() < 0.5:
        x = cv2.flip(x, 1)
        labels = hflip_labels(labels)
    return x, labels


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['roi', 'yolo'])
    ap.add_argument('src')
    ap.add_argument('--labels', help='yolo 모드: 라벨 폴더')
    ap.add_argument('-n', type=int, default=1, help='원본 1장당 생성 개수')
    ap.add_argument('--seed', type=int, default=0)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)

    files = [p for p in sorted(Path(args.src).glob('*')) if p.suffix.lower() in IMG_EXT and '_aug' not in p.stem]
    made = 0
    for p in files:
        img = cv2.imread(str(p))
        if img is None:
            continue
        for k in range(args.n):
            name = f'{p.stem}_aug{k}{p.suffix}'
            if args.mode == 'roi':
                cv2.imwrite(str(p.with_name(name)), augment_roi(img, rng))
            else:
                if not args.labels:
                    raise SystemExit('yolo 모드는 --labels 가 필요합니다')
                lp = Path(args.labels, p.stem + '.txt')
                lines = lp.read_text().splitlines() if lp.exists() else []
                out, new_lines = augment_yolo(img, lines, rng)
                cv2.imwrite(str(p.with_name(name)), out)
                Path(args.labels, f'{p.stem}_aug{k}.txt').write_text('\n'.join(new_lines) + ('\n' if new_lines else ''))
            made += 1
    print(f'원본 {len(files)}장, 증강 {made}장 생성')


if __name__ == '__main__':
    main()
