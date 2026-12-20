# Public Robot Library: loaded visual triangle counts

Measured all 16 public archives listed by manifest revision `4f6e250eac30674360722886c45eb38114bdcf4e`, using the native Scene parser at revision `5363e5ff1cb3d62ded011a768c614bb98824f5be`. This is the public 16-model subset, not a recount of the separate 220-archive Windows inventory.

For each archive, verify SHA-256 against the manifest, load native URDF articulation, then sum the referenced mesh face counts across visual scene graph instances at the default pose. Count repeated visual instances separately. Collision-only geometry is excluded. All 16 counts were unchanged after changing the joint pose. This is a geometry measurement, not a timing or hardware-throughput claim.

| Vendor | Category | Model | Loaded visible triangles |
| --- | --- | --- | ---: |
| Wonik Robotics | dexterous_hand | Wonik Allegro V5 Left A | 493,166 |
| Wonik Robotics | dexterous_hand | Wonik Allegro V5 Right A | 480,078 |
| OnRobot | gripper | OnRobot 3FG25 | 241,716 |
| Techman Robot | arm | Techman TM16X | 212,150 |
| OnRobot | gripper | OnRobot 3FG15 | 207,646 |
| Techman Robot | arm | Techman TM20X | 191,098 |
| Techman Robot | arm | Techman TM30S | 92,918 |
| Techman Robot | arm | Techman TM25S | 91,226 |
| Techman Robot | arm | Techman TM5S | 90,554 |
| Techman Robot | arm | Techman TM20S | 82,223 |
| Techman Robot | arm | Techman TM12S | 76,862 |
| Techman Robot | arm | Techman TM14S | 76,096 |
| Techman Robot | arm | Techman TM6S | 73,561 |
| Techman Robot | arm | Techman TM7S | 72,812 |
| Robotiq | gripper | Robotiq Hand-E C10 | 19,000 |
| qbrobotics | dexterous_hand | qb SoftHand | 7,672 |

| Group | n | Median | P95 | Max | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| All public archives | 16 | 90,890 | 493,166 | 493,166 | 2,508,778 |
| OnRobot | 2 | 224,681 | 241,716 | 241,716 | 449,362 |
| Robotiq | 1 | 19,000 | 19,000 | 19,000 | 19,000 |
| Techman Robot | 10 | 86,388.5 | 212,150 | 212,150 | 1,059,500 |
| Wonik Robotics | 2 | 486,622 | 493,166 | 493,166 | 973,244 |
| qbrobotics | 1 | 7,672 | 7,672 | 7,672 | 7,672 |
| arm | 10 | 86,388.5 | 212,150 | 212,150 | 1,059,500 |
| dexterous_hand | 3 | 480,078 | 493,166 | 493,166 | 980,916 |
| gripper | 3 | 207,646 | 241,716 | 241,716 | 468,362 |

P95 is nearest-rank, rounded up to an observed value; median averages the middle pair for even n.

Strict thresholds: over 50,000: 14, over 100,000: 6, over 300,000: 2, over 500,000: 0.
