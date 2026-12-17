# Public URDF regression fixtures

The ZIP files preserve upstream model files and folder structure. These are test inputs for the isolated editor harness. The xArm gripper is extracted in memory during the assembly test. Product names identify the models. No vendor endorsement is implied.

| ZIP | Source | License file |
|---|---|---|
| open_manipulator_x, omx_f, omy_3m | [ROBOTIS](https://github.com/ROBOTIS-GIT/open_manipulator/tree/1938884c7697fb3e9e5aefaea307f5b570dd6fa0) | [Apache 2.0](licenses/open_manipulator_x.license) |
| go2_description | [Unitree](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4) | [BSD](licenses/go2_description.license) |
| model (KUKA iiwa) | [Bullet data](https://github.com/bulletphysics/bullet3/tree/d3afe76132fc76b0f9b2359cbaef47a3766e7fbb/data/kuka_iiwa) | [BSD](licenses/model.license) |
| kuka (KUKA LWR) | [Bullet data](https://github.com/bulletphysics/bullet3/tree/d3afe76132fc76b0f9b2359cbaef47a3766e7fbb/data/kuka_lwr) | [BSD declaration](licenses/kuka.license) |
| panda | [Bullet data](https://github.com/bulletphysics/bullet3/tree/d3afe76132fc76b0f9b2359cbaef47a3766e7fbb/examples/pybullet/gym/pybullet_data/franka_panda) | [Apache 2.0](licenses/panda.license) |
| xarm6_with_gripper | [Bullet data](https://github.com/bulletphysics/bullet3/tree/d3afe76132fc76b0f9b2359cbaef47a3766e7fbb/examples/pybullet/gym/pybullet_data/xarm) | [UFactory license](licenses/xarm6_with_gripper.license) |

Run these commands in the Render repository with the matching API and Frontend repositories as siblings. The first command verifies the 148 Git blobs against [the pinned source manifest](../vendor_sources.json) offline. The second starts disposable local services and Chrome. See [verification](../../docs/verification.md) for dependencies.

```powershell
python -m benchmarks.vendor_fixtures benchmarks/fixtures
python -m benchmarks.vendor_models benchmarks/fixtures
```
