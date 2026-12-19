# 웹캠으로 YOLO + PatchCore 불량 검사 테스트 (PC)
# 캔/박스를 찾고 각 클래스 PatchCore 모델로 이상 점수와 anomaly map 표시
# python vision/inspect_cam.py --yolo models/yolo/best.pt --can models/patchcore/can.ckpt --source 0
import argparse
import time

import cv2

import _path  # noqa
from atom_vision.patchcore_inspector import PatchCoreConfig, PatchCoreInspector
from atom_vision.roi import crop_roi


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--yolo', default='models/yolo/best.pt')
    ap.add_argument('--can', default='models/patchcore/can.ckpt')
    ap.add_argument('--box', default='')
    ap.add_argument('--source', default='0')
    ap.add_argument('--conf', type=float, default=0.5)
    ap.add_argument('--score-threshold', type=float, default=0.5)
    ap.add_argument('--margin', type=float, default=0.08)
    ap.add_argument('--save', default=None, help='결과 영상 저장 경로')
    ap.add_argument('--no-show', action='store_true')
    args = ap.parse_args()

    from ultralytics import YOLO
    yolo = YOLO(args.yolo)
    models = {}
    for name, ckpt in (('can', args.can), ('box', args.box)):
        if ckpt:
            models[name] = PatchCoreInspector(PatchCoreConfig(checkpoint=ckpt, score_threshold=args.score_threshold))
    print('PatchCore 모델:', list(models) or '없음 (검출만)')

    src = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(src)
    writer = None
    defect_count = 0
    prev_defect = False

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t0 = time.time()
        res = yolo.predict(frame, conf=args.conf, verbose=False)[0]
        view = frame.copy()
        any_defect = False
        names = [res.names[int(b.cls.item())] for b in res.boxes]

        for b in res.boxes:
            name = res.names[int(b.cls.item())]
            box = b.xyxy[0].tolist()
            x1, y1, x2, y2 = map(int, box)
            label, color = name, (0, 200, 0)

            if name in models:
                roi, (rx1, ry1, rx2, ry2) = crop_roi(frame, box, 256, args.margin)
                # 같은 종류가 여러 개면 프레임 간 smoothing이 섞여서 끔
                r = models[name].infer(roi, smooth=names.count(name) == 1)
                label = f'{name} {"NG" if r.is_defect else "OK"} {r.score:.2f}'
                color = (0, 0, 255) if r.is_defect else (0, 200, 0)
                any_defect = any_defect or r.is_defect
                # ROI 위치에 anomaly map 겹쳐서 표시
                over = models[name].overlay(roi, r)
                h, w = ry2 - ry1, rx2 - rx1
                s = 256 / max(h, w)
                nh, nw = int(round(h * s)), int(round(w * s))
                top, left = (256 - nh) // 2, (256 - nw) // 2
                crop = over[top:top + nh, left:left + nw]
                view[ry1:ry2, rx1:rx2] = cv2.resize(crop, (w, h))

            cv2.rectangle(view, (x1, y1), (x2, y2), color, 2)
            cv2.putText(view, label, (x1, max(15, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        if any_defect and not prev_defect:
            defect_count += 1
        prev_defect = any_defect
        fps = 1.0 / max(1e-6, time.time() - t0)
        cv2.putText(view, f'FPS {fps:.1f}  defect {defect_count}', (10, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        if args.save:
            if writer is None:
                h, w = view.shape[:2]
                writer = cv2.VideoWriter(args.save, cv2.VideoWriter_fourcc(*'mp4v'), 20, (w, h))
            writer.write(view)
        if args.no_show:
            continue
        cv2.imshow('inspect (q: quit, r: reset)', view)
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        if key == ord('r'):
            defect_count = 0
            for m in models.values():
                m.reset()

    cap.release()
    if writer:
        writer.release()
    if not args.no_show:
        cv2.destroyAllWindows()
    print(f'불량 감지 {defect_count}회')


if __name__ == '__main__':
    main()
