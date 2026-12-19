from glob import glob

from setuptools import setup

package_name = 'atom_bridge'

setup(
    name=package_name,
    version='1.0.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', glob('launch/*.launch.py')),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='hong',
    maintainer_email='138351042+seungmihong@users.noreply.github.com',
    description='web server <-> ROS2 bridge',
    license='MIT',
    entry_points={
        'console_scripts': [
            'amr_client = atom_bridge.amr_client:main',
            'arm_bridge = atom_bridge.arm_bridge:main',
        ],
    },
)
