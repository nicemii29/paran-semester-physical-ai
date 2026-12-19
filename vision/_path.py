# 학습 스크립트에서 ros2_ws의 atom_vision 모듈을 같이 쓰기 위한 경로 설정
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(ROOT, '..', 'ros2_ws', 'src', 'atom_vision')
if PKG not in sys.path:
    sys.path.insert(0, os.path.abspath(PKG))
