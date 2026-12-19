# ros2 launch atom_bridge upper.launch.py with_detector:=true with_vision:=true
# 웹 서버는 따로 실행 (cd server && npm start)
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    cfg = os.path.join(get_package_share_directory('atom_bridge'), 'config', 'bridge.yaml')
    vision_dir = os.path.join(get_package_share_directory('atom_vision'), 'config')
    return LaunchDescription([
        DeclareLaunchArgument('server_url', default_value='ws://127.0.0.1:3000/ws'),
        DeclareLaunchArgument('with_detector', default_value='false'),
        DeclareLaunchArgument('with_vision', default_value='false'),
        Node(
            package='atom_bridge', executable='arm_bridge', name='atom_arm_bridge', output='screen',
            parameters=[cfg, {'server_url': LaunchConfiguration('server_url')}],
        ),
        Node(
            package='atom_vision', executable='inspection_node', name='atom_inspection', output='screen',
            parameters=[os.path.join(vision_dir, 'inspection.yaml')],
            condition=IfCondition(LaunchConfiguration('with_vision')),
        ),
        Node(
            package='atom_vision', executable='detector_node', name='atom_detector', output='screen',
            parameters=[os.path.join(vision_dir, 'detector.yaml')],
            condition=IfCondition(LaunchConfiguration('with_detector')),
        ),
    ])
