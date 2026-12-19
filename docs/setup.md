# Setup and integration

## Local mock robot

From the repository root, run:

```bash
cd server
npm ci
npm start
```

In a second terminal at the repository root:

```bash
node scripts/test_robot.js ws://127.0.0.1:3000/ws
```

Visit http://127.0.0.1:3000. The mock client sends test inspection scores and arrival events.

## Tests

```bash
cd server && npm test
```

For the depth and augmentation unit tests, from the repository root:

```bash
python -m pip install pytest numpy opencv-python-headless
python -m pytest ros2_ws/src/atom_vision/test vision/tests
```

Tests cover the WebSocket workflow, depth inspection and augmentation.

## ROS 2 integration

The team bridge exposes the interface in [protocol.md](protocol.md). The AMR/Nav2 controller, arm motion controller, camera driver, model weights and datasets are separate prerequisites. Configure the actual ROS 2 distribution, matching JetPack/PyTorch dependencies, camera topics and registered RGB-D inputs. Model paths in the vision YAML files are relative to the launch working directory; adjust them to your checkpoint location.

Build the bridge/vision packages from the repository root:

```bash
cd ros2_ws
colcon build --packages-select atom_bridge atom_vision
source install/setup.bash
```

Use the launch arguments and YAML parameters to set the server address and models. The server uses localhost by default. Set `HOST` for the isolated robot LAN; the role handshake is not authentication.

For hardware operation, use the independent E-stop and verify controller acknowledgments before motion. The cancel command requests return without an arm-stop acknowledgment, so confirm the arm has stopped before moving. Disconnect mock clients before connecting the robots.
