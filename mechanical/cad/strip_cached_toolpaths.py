"""Copy editable Bambu 3MF projects without cached machine toolpaths.

Usage: python3 strip_cached_toolpaths.py INPUT_DIRECTORY OUTPUT_DIRECTORY
Model and project-settings payloads are preserved byte for byte. Always slice
the output again for the actual printer, nozzle, material, and support choices.
"""
from pathlib import Path
import argparse
import re
import zipfile


def strip_project(source: Path, destination: Path) -> None:
    if source.resolve() == destination.resolve():
        raise ValueError("Choose an output path separate from the source project")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(
        destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as output:
        for item in original.infolist():
            name = item.filename
            if name.endswith((".gcode", ".gcode.md5")) or name in (
                "Metadata/slice_info.config",
                "Metadata/filament_sequence.json",
            ):
                continue
            payload = original.read(name)
            if name.endswith(".rels"):
                payload = re.sub(
                    rb'\s*<Relationship\b[^>]*\bTarget="[^"]*\.gcode"[^>]*/>',
                    b"", payload,
                )
            elif name == "Metadata/model_settings.config":
                payload = re.sub(
                    rb'\s*<metadata\b[^>]*\bkey="gcode_file"[^>]*/>',
                    b"", payload,
                )
            elif name == "[Content_Types].xml":
                payload = re.sub(
                    rb'\s*<Default\b[^>]*\bExtension="gcode"[^>]*/>',
                    b"", payload,
                )
            output.writestr(item, payload, compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_directory", type=Path)
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    projects = sorted(args.input_directory.glob("*.3mf"))
    if not projects:
        parser.error("No 3MF projects found in the input directory")
    for project in projects:
        strip_project(project, args.output_directory / project.name)
        print(project.name)
