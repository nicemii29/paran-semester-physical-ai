# YOLO 성능 평가: mAP, 클래스별 결과, 혼동 행렬, 추론 속도
# python vision/eval_yolo.py --weights models/yolo/best.pt --data vision/configs/yolo_data.yaml
import argparse
import time
from pathlib import Path

import cv2

IMG_EXT = {'.png', '.jpg', '.jpeg', '.bmp'}


def speed_test(model, image_dir, imgsz, n, device):
    files = [p for p in sorted(Path(image_dir).glob('*')) if p.suffix.lower() in IMG_EXT][:n]
    if not files:
        return None
    imgs = [cv2.imread(str(p)) for p in files]
    for img in imgs[:3]:  # 워밍업
        model.predict(img, imgsz=imgsz, device=device, verbose=False)
    t0 = time.time()
    for img in imgs:
        model.predict(img, imgsz=imgsz, device=device, verbose=False)
    return (time.time() - t0) / len(imgs) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--weights', default='models/yolo/best.pt')
    ap.add_argument('--data', default='vision/configs/yolo_data.yaml')
    ap.add_argument('--imgsz', type=int, default=640)
    ap.add_argument('--device', default=None)
    ap.add_argument('--speed-images', type=int, default=100)
    ap.add_argument('--name', default='eval')
    args = ap.parse_args()

    from ultralytics import YOLO
    model = YOLO(args.weights)

    m = model.val(data=args.data, imgsz=args.imgsz, device=args.device, plots=True, name=args.name)
    print(f'\nmAP50 {m.box.map50:.4f}   mAP50-95 {m.box.map:.4f}')
    print(f'precision {m.box.mp:.4f}   recall {m.box.mr:.4f}')
    for i, c in enumerate(m.box.ap_class_index):
        print(f'  {m.names[int(c)]:6s} AP50 {m.box.ap50[i]:.4f}  AP50-95 {m.box.ap[i]:.4f}')
    print(f'혼동 행렬, PR 곡선: {m.save_dir}')

    # val 이미지로 추론 속도 측정
    import yaml
    cfg = yaml.safe_load(open(args.data, encoding='utf-8'))
    root = Path(args.data).parent / cfg.get('path', '.')
    ms = speed_test(model, root / cfg['val'], args.imgsz, args.speed_images, args.device)
    if ms:
        print(f'추론 속도 {ms:.1f} ms/장 ({1000 / ms:.1f} FPS)')


if __name__ == '__main__':
    main()
