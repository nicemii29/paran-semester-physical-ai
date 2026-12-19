# 영상에서 학습용 프레임 뽑기
# 4K는 메모리 부족, 저해상도는 특징이 부족해서 HD(1280)로 맞춤. 흔들린 프레임은 제외
# python vision/tools/extract_frames.py videos/can.mp4 -o datasets/raw/normal --every 5
import argparse
from pathlib import Path

import cv2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('videos', nargs='+')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--every', type=int, default=5, help='N 프레임마다 1장')
    ap.add_argument('--max-side', type=int, default=1280, help='긴 변 최대 길이 (0이면 원본)')
    ap.add_argument('--blur-threshold', type=float, default=60.0, help='이보다 흐리면 버림')
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for v in args.videos:
        cap = cv2.VideoCapture(v)
        idx = saved = skipped = 0
        stem = Path(v).stem
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if idx % args.every == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                if cv2.Laplacian(gray, cv2.CV_64F).var() < args.blur_threshold:
                    skipped += 1
                else:
                    h, w = frame.shape[:2]
                    if args.max_side and max(h, w) > args.max_side:
                        s = args.max_side / max(h, w)
                        frame = cv2.resize(frame, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
                    cv2.imwrite(str(out / f'{stem}_{idx:06d}.png'), frame)
                    saved += 1
            idx += 1
        cap.release()
        print(f'{v}: {saved}장 저장, 흔들림 {skipped}장 제외')
        total += saved
    print(f'총 {total}장 저장: {out}')


if __name__ == '__main__':
    main()
