# ros2 launch atom_bridge amr_client.launch.py server_url:=ws://<상부IP>:3000/ws
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    cfg = os.path.join(get_package_share_directory('atom_bridge'), 'config', 'bridge.yaml')
    return LaunchDescription([
        DeclareLaunchArgument('server_url', default_value='ws://localhost:3000/ws'),
        Node(
            package='atom_bridge', executable='amr_client', name='atom_amr_client', output='screen',
            parameters=[cfg, {'server_url': LaunchConfiguration('server_url')}],
        ),
    ])
