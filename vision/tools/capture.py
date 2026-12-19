# 카메라로 학습 이미지 찍기
# s: 한 장 저장, a: 자동 저장 켜기/끄기 (--interval 초마다), q: 종료
# python vision/tools/capture.py -o datasets/raw/can --cam 0
import argparse
import time
from pathlib import Path

import cv2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--cam', default='0', help='카메라 번호 또는 영상/스트림 주소')
    ap.add_argument('--width', type=int, default=1280)
    ap.add_argument('--height', type=int, default=720)
    ap.add_argument('--interval', type=float, default=0.5)
    ap.add_argument('--prefix', default='img')
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    src = int(args.cam) if args.cam.isdigit() else args.cam
    cap = cv2.VideoCapture(src)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)

    count = len(list(out.glob('*.png')))
    auto = False
    last = 0.0
    while True:
        ok, frame = cap.read()
        if not ok:
            print('카메라 프레임을 못 읽음')
            break

        save = False
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        if key == ord('s'):
            save = True
        if key == ord('a'):
            auto = not auto
        if auto and time.time() - last >= args.interval:
            save = True

        if save:
            name = out / f'{args.prefix}_{time.strftime("%m%d_%H%M%S")}_{count:04d}.png'
            cv2.imwrite(str(name), frame)
            count += 1
            last = time.time()

        view = frame.copy()
        cv2.putText(view, f'saved {count}  auto {"ON" if auto else "OFF"}', (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255) if auto else (0, 255, 0), 2)
        cv2.imshow('capture (s: save, a: auto, q: quit)', view)

    cap.release()
    cv2.destroyAllWindows()
    print(f'{count}장 저장됨: {out}')


if __name__ == '__main__':
    main()
