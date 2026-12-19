# Team vision pipeline

팀의 RGB-D 검사 시스템과 학습·평가 도구입니다. 제 개인 담당은 웹 관제 및 검사 결과 표시와 데이터 지원입니다. 모델 가중치와 데이터셋은 별도로 준비해야 합니다. 아래 성능 수치는 최종 발표 자료의 팀 성과입니다.

## 팀 캔/박스 검출 (YOLOv8)

상부 카메라로 캔(콜라캔)과 박스를 찾아 위치를 로봇팔에 넘깁니다. 모의 주행에서는 콜라캔으로 테스트했습니다.

```bash
# 1. 이미지 수집 (s: 저장, a: 자동 저장, q: 종료)
python vision/tools/capture.py -o datasets/raw/can --cam 0
python vision/tools/extract_frames.py videos/*.mp4 -o datasets/raw/can --every 5

# 2. Label Studio로 라벨링 (can, box) -> YOLO 형식으로 내보내기
# 3. train/val 나누기 + 클래스별 개수 확인
python vision/tools/split_dataset.py --images export/images --labels export/labels -o datasets/yolo --val 0.2
python vision/tools/augment.py yolo datasets/yolo/images/train --labels datasets/yolo/labels/train -n 1

# 4. 학습, 평가 (mAP, 클래스별 AP, 혼동 행렬, 추론 속도)
python vision/train_yolo.py --data vision/configs/yolo_data.yaml --model yolov8n.pt --epochs 100
python vision/eval_yolo.py --weights models/yolo/best.pt

# 5. 웹캠/영상으로 확인
python vision/detect.py --weights models/yolo/best.pt --source 0
```

ROS2에서는 `detector_node`가 `/vision/detections`로 검출 결과를 보냅니다.

```json
[{"class": "can", "conf": 0.91, "bbox": [301, 188, 372, 330], "position_m": [0.012, -0.034, 0.418]}]
```

`position_m`은 Depth가 있을 때 박스 중심의 카메라 기준 좌표(m)입니다.

## 불량 판정

```
Astra RGB-D -> YOLOv8 물체 검출 -> ROI 자르기 (비율 유지 + 여백, 256x256)
   1차 PatchCore: 정상 이미지로만 학습, 이상 점수와 anomaly map
   2차 Depth: 가로 분석선마다 표면 기준점을 찾아 찌그러짐 확인
   둘 중 하나라도 불량이면 불량, 5프레임 다수결
```

- 불량 데이터는 모으기 어려워서 정상 데이터만으로 학습하는 PatchCore를 사용했습니다.
- 캔과 박스는 정상 모양이 달라 클래스별 PatchCore 모델을 사용하는 구조입니다 (`models/patchcore/can.ckpt`, `box.ckpt`).
- Depth 검사는 원통 모양 기준이라 캔에만 적용합니다.
- 640x480 영상에서는 작은 찌그러짐이나 가운데가 눌린 경우가 잘 안 보여서 Depth 검사를 추가했습니다.
- Jetson에서 YOLO, PatchCore, ACT를 같이 돌리면 메모리가 부족해서 YOLO로 자른 ROI만 PatchCore에 넣습니다.

데이터는 4번에 걸쳐 다시 만들었습니다.

| 차수 | 데이터 | 문제 / 개선 |
|---|---|---|
| 1차 | 흰 종이컵 | 배경과 색이 비슷해서 배경을 학습함 |
| 2차 | 펩시제로 캔 약 250장 | 물체는 잘 잡지만 양과 해상도 부족 |
| 3차 | 4K 약 400장 | YOLO로 배경 제거, 비율 유지/여백 추가. 메모리 부족은 입력 크기와 배치 줄여서 해결 |
| 4차 | HD 약 900장 | 양과 해상도 맞춤, 백본 비교 (ResNet18/34/50, WideResNet50-2) |

학습/평가

```bash
pip install -r vision/requirements.txt
python vision/tools/extract_frames.py videos/*.mp4 -o datasets/raw/normal --every 5
python vision/tools/build_roi_dataset.py datasets/raw/normal --split train/good    # -> datasets/patchcore/can|box/train/good
python vision/tools/build_roi_dataset.py datasets/raw/dent --split test/defect --classes can
python vision/train_patchcore.py --cls can --backbone wide_resnet50_2
python vision/train_patchcore.py --cls can --compare resnet18 resnet34 resnet50 wide_resnet50_2
python vision/eval_patchcore.py --ckpt models/patchcore/can.ckpt --root datasets/patchcore/can/test --sweep
python vision/inspect_cam.py --yolo models/yolo/best.pt --can models/patchcore/can.ckpt --source 0
```

anomalib 1.x는 numpy 1.x가 필요해서 Python 3.11 이하에서 돌려야 하고, 버전은 `vision/requirements.txt`에 맞춰 설치합니다.
체크포인트 점수는 학습 때 정해진 임계값이 0.5가 되도록 바꿔서 쓰기 때문에 `score_threshold` 기본값은 0.5입니다.

결과

- 팀 PatchCore 평가: 100장 중 92장 정분류 (92%)
- 팀 불량품 파지 63.6%, 폐기 96.4% (파지 단계 개선 필요)

Depth 검사 기준값(4mm, 2줄 연속)은 아직 실제 데이터로 맞추지 않은 값이라 조정이 필요합니다.

