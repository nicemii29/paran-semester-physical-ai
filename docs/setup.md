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

Visit http://127.0.0.1:3000. The mock responses are synthetic, including inspection scores and arrival events.

## Tests

```bash
cd server && npm test
```

For the depth and augmentation unit tests, from the repository root:

```bash
python -m pip install pytest numpy opencv-python-headless
python -m pytest ros2_ws/src/atom_vision/test vision/tests
```

These tests exercise deterministic algorithms and the WebSocket workflow, not real hardware or trained-model accuracy.

## ROS 2 integration

The team bridge exposes the interface in [protocol.md](protocol.md). The AMR/Nav2 controller, arm motion controller, camera driver, model weights and datasets are separate prerequisites. Configure the actual ROS 2 distribution, matching JetPack/PyTorch dependencies, camera topics and registered RGB-D inputs. Model paths in the vision YAML files are relative to the launch working directory; adjust them to your checkpoint location.

Build the bridge/vision packages from the repository root:

```bash
cd ros2_ws
colcon build --packages-select atom_bridge atom_vision
source install/setup.bash
```

Use the launch arguments and YAML parameters to set the server address and models. The server binds to loopback by default. Only bind to a network interface for an isolated trusted robot development network (set HOST explicitly); the role handshake is not authentication. Never expose this server directly to the internet.

The stop/resume buttons send application-level messages, **not safety-rated emergency stops**. Before enabling motion, validate topic compatibility, command acknowledgments, cancellation and independent hardware E-stop behavior with actuators disabled. Timeout and link-loss handling do not prove the real robot has stopped. Cancellation currently requests a return without waiting for an explicit arm-stop acknowledgment; verify or implement that handshake before physical deployment. Do not run mock clients at the same time as real robot clients.
