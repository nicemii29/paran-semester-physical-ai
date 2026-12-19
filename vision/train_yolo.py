# YOLOv8 학습
# python vision/train_yolo.py --data vision/configs/yolo_data.yaml --model yolov8n.pt --epochs 100
# 학습이 끝나면 best.pt를 models/yolo/best.pt로 복사
# Jetson에서 --export engine 하면 TensorRT로 변환
import argparse
import shutil
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='vision/configs/yolo_data.yaml')
    ap.add_argument('--model', default='yolov8n.pt', help='yolov8n.pt, yolov8s.pt ...')
    ap.add_argument('--epochs', type=int, default=100)
    ap.add_argument('--imgsz', type=int, default=640)
    ap.add_argument('--batch', type=int, default=16, help='메모리 부족하면 줄이기')
    ap.add_argument('--device', default=None, help='0, cpu ...')
    ap.add_argument('--name', default='atom_can')
    ap.add_argument('--patience', type=int, default=30)
    ap.add_argument('--export', choices=['onnx', 'engine'], default=None)
    ap.add_argument('--out', default='models/yolo/best.pt')
    args = ap.parse_args()

    from ultralytics import YOLO

    model = YOLO(args.model)
    model.train(
        data=args.data, epochs=args.epochs, imgsz=args.imgsz, batch=args.batch, device=args.device,
        name=args.name, patience=args.patience,
        # 조명, 각도 변화 대비
        hsv_h=0.015, hsv_s=0.6, hsv_v=0.5, degrees=8.0, translate=0.1, scale=0.4,
        perspective=0.0005, fliplr=0.5, mosaic=1.0,
    )
    metrics = model.val()
    print(f'mAP50={metrics.box.map50:.4f}  mAP50-95={metrics.box.map:.4f}')

    best = Path(model.trainer.save_dir) / 'weights' / 'best.pt'
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best, out)
    print(f'saved: {out}')

    if args.export:
        YOLO(str(out)).export(format=args.export, imgsz=args.imgsz, half=args.export == 'engine')


if __name__ == '__main__':
    main()
