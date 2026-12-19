# 학습한 YOLO로 캔/박스 실시간 검출 테스트 (웹캠, 영상, 이미지 폴더)
# python vision/detect.py --weights models/yolo/best.pt --source 0
# python vision/detect.py --weights models/yolo/best.pt --source test.mp4 --save results/test_out.mp4
import argparse
import time
from collections import deque

import cv2

COLORS = {'can': (40, 40, 220), 'box': (40, 170, 240)}


def draw(frame, result, fps):
    counts = {}
    for b in result.boxes:
        name = result.names[int(b.cls.item())]
        conf = float(b.conf.item())
        x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())
        color = COLORS.get(name, (0, 200, 0))
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        cv2.putText(frame, f'{name} {conf:.2f}', (x1, max(15, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
        counts[name] = counts.get(name, 0) + 1
    text = f'FPS {fps:.1f}  ' + '  '.join(f'{k}:{v}' for k, v in counts.items())
    cv2.putText(frame, text, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--weights', default='models/yolo/best.pt')
    ap.add_argument('--source', default='0')
    ap.add_argument('--conf', type=float, default=0.5)
    ap.add_argument('--imgsz', type=int, default=640)
    ap.add_argument('--save', default=None, help='결과 영상 저장 경로')
    ap.add_argument('--no-show', action='store_true')
    args = ap.parse_args()

    from ultralytics import YOLO
    model = YOLO(args.weights)

    src = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(src)
    writer = None
    times = deque(maxlen=30)

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t0 = time.time()
        result = model.predict(frame, conf=args.conf, imgsz=args.imgsz, verbose=False)[0]
        times.append(time.time() - t0)
        fps = len(times) / sum(times)
        out = draw(frame, result, fps)

        if args.save:
            if writer is None:
                h, w = out.shape[:2]
                writer = cv2.VideoWriter(args.save, cv2.VideoWriter_fourcc(*'mp4v'), 20, (w, h))
            writer.write(out)
        if not args.no_show:
            cv2.imshow('detect (q: quit)', out)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

    cap.release()
    if writer:
        writer.release()
    if not args.no_show:
        cv2.destroyAllWindows()
    if times:
        print(f'평균 추론 {1000 * sum(times) / len(times):.1f} ms')


if __name__ == '__main__':
    main()
