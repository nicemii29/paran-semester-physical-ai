# Paran Semester | Industrial Physical AI Robot

**Web-based monitoring and task coordination for an industrial Physical AI robot**  
Ajou University · 2026-2 Paran Semester · Team ATOM

The Paran Semester project, developed by Team ATOM, is a multidisciplinary robotics project combining a four-wheel Swerve AMR, semi-humanoid manipulator, and AI-based visual inspection for industrial logistics and defect handling.

My main responsibility was the **web frontend and operations interface**: building the dashboard, designing the task selection workflow, handling WebSocket messages, and presenting robot status and inspection results. I also supported the vision workflow through data collection, organization and integration testing.

## My contributions

| Area | Work |
|---|---|
| Dashboard | Responsive HTML/CSS/JavaScript interface |
| Task control | Item and destination selection, FIFO order queue, completion feedback |
| Monitoring | Connection status, arrival notifications, processed/defect counts, camera and inspection display |
| Communication | WebSocket message handling, reconnection, configurable endpoints and ROS 2 communication experiments |
| Vision support | Image data organization, detection-result reception and display, and documentation |

ROS 2 integration, robot control, navigation, manipulation and vision model development were team components. This repository provides the web/server/vision integration in the context of my frontend work.

## System architecture

```mermaid
flowchart LR
    UI["Web dashboard"] <-->|"WebSocket JSON"| S["Node.js / Express server"]
    S <-->|"Task / status"| A["AMR bridge"]
    S <-->|"Task / inspection / camera"| B["Arm bridge"]
    A <-->|"ROS 2"| N["AMR / Nav2"]
    B <-->|"ROS 2"| R["Manipulator"]
    V["RGB-D · YOLO · PatchCore · Depth"] --> B
    subgraph "My focus"
        UI
    end
```

## Upper and lower robot integration

| Component | Source | Responsibility |
|---|---|---|
| WebSocket server | [server/src/server.js](server/src/server.js) | Client roles, task routing, robot status and inspection messages |
| Task sequencer | [server/src/sequencer.js](server/src/sequencer.js) | Coordinate AMR movement, arm work, intermediate movement and return |
| Lower AMR bridge | [amr_client.py](ros2_ws/src/atom_bridge/atom_bridge/amr_client.py) | Translate AMR move requests and completion events between WebSocket and ROS 2 |
| Upper arm bridge | [arm_bridge.py](ros2_ws/src/atom_bridge/atom_bridge/arm_bridge.py) | Translate manipulation requests, inspection results and arm-requested movements |

The integrated task sequence is implemented in the server and bridge packages. Motor-level Swerve and manipulator controllers connect through the ROS 2 topic contract in [docs/protocol.md](docs/protocol.md).

## Dashboard

- Select an item and destination using an industrial site map and order form.
- Dispatch orders in FIFO order, after the previous task completes.
- Monitor connection state, task progress, latest arrival and inspection counts.
- Receive camera frames and AI inspection results through WebSocket.
- Send stop/resume requests and home-return commands.
- Configure server and camera URLs without editing source files.

The map is a **destination selector**, not a calibrated localization map. The marker indicates the selected destination; the latest confirmed arrival is displayed separately. Clicking the map does not dispatch a motion command.

### Task workflow

```mermaid
flowchart LR
    A["Order"] --> B["Move to destination"]
    B --> C["Inspection / manipulation"]
    C --> D["Return home"]
    D --> E["Completion"]
    E --> F["Next queued order"]
```

A key problem was overlapping requests when multiple orders were entered before the previous operation completed. I separated order entry from dispatch and used completion messages to trigger the next queued task. The interface distinguishes offline, stopped and unknown inspection states.

## Team results

| Measurement | Team result |
|---|---:|
| AMR waypoint positioning, 100 trials | 1.50 cm mean error |
| PatchCore defect classification | 92 / 100 images |
| Defective object grasping | 63.6% |
| Disposal | 96.4% |

These are integrated team results from the final project presentation. The grasping stage remained the primary bottleneck.

## Run locally

Requires Node.js 18+.

Terminal 1:

```bash
cd server
npm ci
npm start
```

Terminal 2, from the repository root:

```bash
node scripts/test_robot.js ws://127.0.0.1:3000/ws
```

Open http://127.0.0.1:3000 and wait for the AMR and ARM indicators to connect. Select a destination and item, then submit an order. The mock robot provides simulated arrival and inspection events; no physical robot or ML model is required.

```bash
cd server
npm test
```

## Software checks

- 22 Node.js tests covering the sequencer, message protocol, WebSocket integration and dashboard DOM interactions.
- 17 Python tests covering depth inspection and data augmentation.

## Repository

| Path | Description |
|---|---|
| [web/](web/) | Dashboard and earlier room-selection UI |
| [server/](server/) | HTTP/WebSocket server and task sequencer |
| [scripts/](scripts/) | Mock robot integration |
| [ros2_ws/src/](ros2_ws/src/) | Team ROS 2 bridge and visual inspection nodes |
| [vision/](vision/) | Team vision data, training and evaluation scripts |
| [docs/protocol.md](docs/protocol.md) | WebSocket and ROS 2 message contract |
| [docs/technical-notes-ko.md](docs/technical-notes-ko.md) | My development notes |
| [docs/setup.md](docs/setup.md) | Local setup and hardware integration prerequisites |
| [docs/team-vision.md](docs/team-vision.md) | Team inspection workflow |

## Future work

- Persist the task queue and correlate reconnects with server-side task IDs.
- Add authenticated device sessions and explicit stop acknowledgments.
- Calibrate map coordinates if continuous localization is required.
- Evaluate end-to-end inspection display latency on the robot.

**Tech stack:** JavaScript · HTML · CSS · Node.js · Express · WebSocket · ROS 2 · Python · OpenCV · YOLO · PatchCore
