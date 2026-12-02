# Mechanical design — HexaBot V1, revision R3

This is the 24-part mechanical revision used during the Version 1 build. **R3 is a revision within V1, not the planned Version 2.** The assembly has six legs, each with a hip-yaw joint, thigh joint, and knee joint. Printed brackets carry the servo bodies and horns; bearings, spacers, fasteners, rubber feet, and electronics are separate hardware.

![R3 mechanical assembly render](../media/cad-assembly.png)

*CAD render of the intended structural assembly. The real prototype photos show its actual wiring and assembly state.*

## Included files

| Location | Contents |
|---|---|
| [`cad/`](cad/) | Editable Blender source files, geometry-generation script, and interface/assembly checks |
| [`exports/`](exports/) | One complete set of 24 individual binary STLs, in millimetres |
| [`print_projects/`](print_projects/) | Four editable Bambu Studio 3MF projects with part arrangements |
| [`PART_ROLES.md`](PART_ROLES.md) | Part counts, purposes, and plate assignments |
| [`verification/`](verification/) | Archived design checks, print estimates, and source-asset checksums |

The supplied STLs and the model/profile payloads inside the 3MF files preserve the existing final print package. Cached machine G-code and its slice-result metadata were removed from the editable projects using [`cad/strip_cached_toolpaths.py`](cad/strip_cached_toolpaths.py); the model payloads remain byte-identical to their source projects. No geometry was redesigned while preparing this repository. Old R2 parts and duplicate exports are omitted. Use the R3 set together; interchangeability with older parts is not assumed.

## Dimensions and design choices

- 154 mm nominal chassis diameter; 42 mm internal chassis spacing.
- Nominal link references of 22 mm, 50 mm, and 70 mm for coxa, femur, and tibia.
- Servo receivers modelled at 23.8 × 13.3 × 18.5 mm, with cable relief around the mounting ears.
- Integrated lid standoffs, a removable battery sled, two separate rails, and a separate latch receiver.
- Opposite pivot cheeks include nominal 683ZZ bearing seats and M3 axle clearance. Actual bearing and spacer stacks must match the purchased hardware.

These are design dimensions, not measured dimensions of every printed part. Servo variants, horn thickness, fastener stacks, printing tolerances, and the installed electronics can change fit and clearance. The project’s later physical testing is summarized in [Testing](../docs/testing.md); historical CAD notes are retained as design-stage evidence.

## Editing and regeneration

Open `cad/hexapod_prototype.blend` for the master parts and exploded layout, or `cad/hexapod_assembled.blend` for the assembled structural view. Geometry generation and checks use Blender’s Python API, including its `MANIFOLD` Boolean solver. Blender **5.2.1 LTS** is the locally checked application version for this publication.

`cad/parameters.json` is a **record of dimensions and assumptions**, not a live configuration input to the geometry generator. Editing it alone does not update the STLs or Blender models. The generator defines geometry in `cad/build_hexapod.py` and writes the parameter record. Review the constants and downstream placements when changing geometry.

From the repository root, with the Blender executable available as `blender`:

```sh
SKIP_RENDER=1 blender --background --python mechanical/cad/build_hexapod.py
blender --background --python mechanical/cad/check_interfaces.py
SKIP_RENDER=1 blender --background --python mechanical/cad/assemble_validate.py
```

Generation overwrites the models in `cad/` and the STLs in `exports/`; use a working branch or separate copy for experiments. It also creates generated `plates/` STLs and `reports/` JSON results. Omit `SKIP_RENDER=1` to produce the generator’s renders. The four supplied Bambu projects are a separate prepared snapshot: regenerating STLs does **not** automatically refresh those 3MF projects. Reimport and arrange changed geometry in the slicer.

The publication copy adds automatic creation of output directories. Geometry formulas are unchanged. `check_interfaces.py` reports its checks in `reports/interface_audit.json`; review the `passed` values. An archived passing result is not a substitute for rerunning checks after a design change.

## Printing

The prepared projects target a **Bambu Lab P2S, 0.4 mm nozzle, and PLA**. Recorded setup included 0.16 mm layers, five walls, five top/bottom shell layers, 35% gyroid infill, and supports appropriate to each plate. Open the editable project in Bambu Studio, select the actual printer/material, and inspect a fresh slice before printing. Machine-ready G-code is deliberately not included.

| Plate | Parts | Archived slicer estimate | Material estimate |
|---|---:|---:|---:|
| Chassis and battery sled | 2 | 8 h 38 min | 150.55 g |
| Lid, rails, and latch receiver | 4 | 4 h 19 min | 81.40 g |
| Six coxa and six femur links | 12 | 20 h 30 min | 284.64 g |
| Six tibia links | 6 | 7 h 53 min | 118.40 g |
| **Total** | **24** | **41 h 20 min** | **634.99 g** |

These are estimates preserved from the original R3 slicing records, including print aids where included by the slicer. They are **not measured printing time or finished robot mass**. The exact generation date was not recorded in the source JSON; this table was curated on December 1, 2026. The detailed data is in [`verification/print_estimates.json`](verification/print_estimates.json).

## What the design checks establish

Archived checks recorded nine closed master meshes, 32 passing dimensional/interface checks, and no detected intersections for the sampled assembly and yaw configurations. The 32 interface checks were rerun successfully against the supplied prototype Blender file on December 1, 2026, using Blender 5.2.1 LTS. That fresh result is saved in [`verification/interface_check_2026-12-01.json`](verification/interface_check_2026-12-01.json). Sampling a few poses does not prove clearance through every possible gait, nor does it establish load capacity, servo torque margin, fatigue life, or printed surface quality. V1’s weight and restricted leg clearance are reasons to improve the mechanics in [Version 2](../docs/roadmap.md).

## Dimensional references

Servo dimensions were informed by the [Miuzei product drawing](https://m.media-amazon.com/images/I/711P7m2xAPL._SL1500_.jpg) linked from the [product reference page](https://manuals.plus/asin/B0BWJ26PX2), together with measured dimensions and physical fit feedback from the build. The third-party drawing is linked rather than copied into this repository. The motor bodies and reference envelopes in the CAD are simplified packaging models, not supplier CAD or verified mass models.
