# PatchCore 학습 (anomalib 1.x)
# 정상 이미지(train/good)만으로 학습. test/defect가 있으면 평가도 같이 함
# 캔, 박스는 따로 학습
#   datasets/patchcore/can/train/good, test/good, test/defect
#   datasets/patchcore/box/train/good, ...
# python vision/train_patchcore.py --cls can --backbone wide_resnet50_2
# python vision/train_patchcore.py --cls can --compare resnet18 resnet34 resnet50 wide_resnet50_2
import argparse
import shutil
from pathlib import Path

BACKBONES = ['resnet18', 'resnet34', 'resnet50', 'wide_resnet50_2']


def train_one(root: Path, backbone: str, name: str, batch: int, coreset: float, out: Path = None, pretrained=True):
    from anomalib.data import Folder
    from anomalib.engine import Engine
    from anomalib.models import Patchcore

    has_test = (root / 'test' / 'defect').exists()
    datamodule = Folder(
        name=name,
        root=str(root),
        normal_dir='train/good',
        abnormal_dir='test/defect' if has_test else None,
        normal_test_dir='test/good' if (root / 'test' / 'good').exists() else None,
        task='classification',  # 마스크(불량 위치 라벨)가 없어서 분류로
        image_size=(256, 256),
        train_batch_size=batch,
        eval_batch_size=batch,
        num_workers=0,  # 윈도우에서 오류 나서 0
    )
    model = Patchcore(backbone=backbone, pre_trained=pretrained, coreset_sampling_ratio=coreset)
    engine = Engine(default_root_dir=f'results/{name}')
    engine.fit(datamodule=datamodule, model=model)
    metrics = engine.test(datamodule=datamodule, model=model) if has_test else None

    ckpt = Path(engine.trainer.checkpoint_callback.best_model_path or engine.trainer.checkpoint_callback.last_model_path)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ckpt, out)
        print(f'saved: {out}')
    return ckpt, metrics


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cls', default='can', help='can 또는 box')
    ap.add_argument('--root', default=None, help='기본값 datasets/patchcore/<cls>')
    ap.add_argument('--backbone', default='wide_resnet50_2', choices=BACKBONES)
    ap.add_argument('--compare', nargs='*', choices=BACKBONES, help='백본 비교')
    ap.add_argument('--batch', type=int, default=1, help='메모리 부족하면 1')
    ap.add_argument('--coreset', type=float, default=0.1, help='coreset_sampling_ratio')
    ap.add_argument('--no-pretrained', action='store_true', help='인터넷 안 될 때 테스트용')
    ap.add_argument('--out', default=None, help='기본값 models/patchcore/<cls>.ckpt')
    args = ap.parse_args()
    root = Path(args.root or f'datasets/patchcore/{args.cls}')
    out = Path(args.out or f'models/patchcore/{args.cls}.ckpt')

    if args.compare:
        rows = []
        for bb in args.compare:
            ckpt, metrics = train_one(root, bb, f'{args.cls}_{bb}', args.batch, args.coreset, pretrained=not args.no_pretrained)
            rows.append((bb, ckpt, metrics[0] if metrics else {}))
        print('\n=== backbone comparison ===')
        for bb, ckpt, m in rows:
            auroc = m.get('image_AUROC', float('nan'))
            print(f'{bb:18s} image_AUROC={auroc:.4f}  {ckpt}')
        return

    train_one(root, args.backbone, f'{args.cls}_{args.backbone}', args.batch, args.coreset, out, pretrained=not args.no_pretrained)


if __name__ == '__main__':
    main()
