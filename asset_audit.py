#!/usr/bin/env python3
"""Audit Wavefront OBJ exports before importing them into a game engine.

Dependency-free, read-only, and suitable for local batch jobs and CI.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import sys
from typing import Iterable

VERSION = "0.1.0"


@dataclass
class Finding:
    severity: str
    code: str
    message: str
    line: int | None = None


@dataclass
class Report:
    path: str
    vertices: int = 0
    faces: int = 0
    triangles: int = 0
    uv_coordinates: int = 0
    normals: int = 0
    materials_used: list[str] = field(default_factory=list)
    objects: int = 0
    boundary_edges: int = 0
    nonmanifold_edges: int = 0
    bounds: dict | None = None
    findings: list[Finding] = field(default_factory=list)

    def add(self, severity: str, code: str, message: str, line=None):
        self.findings.append(Finding(severity, code, message, line))


def index(value: str, count: int) -> int:
    """Resolve OBJ's one-based positive and relative negative indices."""
    raw = int(value)
    if raw == 0:
        raise ValueError("OBJ indices cannot be zero")
    resolved = raw - 1 if raw > 0 else count + raw
    if not 0 <= resolved < count:
        raise ValueError(f"index {raw} is outside the available elements ({count})")
    return resolved


def vector(values: list[str], minimum: int, maximum: int) -> tuple[float, ...]:
    if not minimum <= len(values) <= maximum:
        raise ValueError(f"expected {minimum}–{maximum} coordinates")
    result = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in result):
        raise ValueError("non-finite coordinate")
    return result


def triangle_sqr_area(a, b, c):
    u = tuple(b[i] - a[i] for i in range(3))
    v = tuple(c[i] - a[i] for i in range(3))
    cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
    return sum(x*x for x in cross) / 4


def audit(path: Path, *, max_triangles: int | None = None,
          require_uv: bool = False, require_closed: bool = False,
          check_materials: bool = True) -> Report:
    report = Report(str(path))
    vertices: list[tuple[float, ...]] = []
    edge_use: Counter[tuple[int, int]] = Counter()
    used_materials: set[str] = set()
    libraries: set[str] = set()
    missing_uv = 0
    faces_without_material = 0
    material = None
    try:
        handle = path.open(encoding="utf-8-sig", errors="strict")
        with handle:
            for line_no, raw in enumerate(handle, 1):
                line = raw.split("#", 1)[0].strip()
                if not line:
                    continue
                parts = line.split()
                tag, args = parts[0], parts[1:]
                try:
                    if tag == "v":
                        # Some exporters append RGB/RGBA vertex colors.
                        v = vector(args, 3, 7)
                        vertices.append(v[:3])
                    elif tag == "vt":
                        vector(args, 1, 3)
                        report.uv_coordinates += 1
                    elif tag == "vn":
                        vector(args, 3, 3)
                        report.normals += 1
                    elif tag == "o":
                        report.objects += 1
                    elif tag == "usemtl":
                        if not args:
                            raise ValueError("missing material name")
                        material = " ".join(args)
                    elif tag == "mtllib":
                        if not args:
                            raise ValueError("missing material library filename")
                        # Prefer a single filename that actually exists, including spaces.
                        joined = " ".join(args)
                        libraries.update([joined] if (path.parent / joined).is_file() else args)
                    elif tag == "f":
                        if len(args) < 3:
                            raise ValueError("a polygon requires at least three corners")
                        polygon = []
                        face_has_uv = True
                        for corner in args:
                            fields = corner.split("/")
                            if len(fields) > 3 or not fields[0]:
                                raise ValueError(f"invalid face corner: {corner}")
                            polygon.append(index(fields[0], len(vertices)))
                            if len(fields) >= 2 and fields[1]:
                                index(fields[1], report.uv_coordinates)
                            else:
                                face_has_uv = False
                            if len(fields) == 3 and fields[2]:
                                index(fields[2], report.normals)
                        report.faces += 1
                        report.triangles += len(polygon) - 2
                        if not face_has_uv:
                            missing_uv += 1
                        if material:
                            used_materials.add(material)
                        else:
                            faces_without_material += 1
                        if len(set(polygon)) != len(polygon):
                            report.add("error", "REPEATED_CORNER", "Face repeats a vertex.", line_no)
                        if all(triangle_sqr_area(vertices[polygon[0]], vertices[polygon[i]],
                                                 vertices[polygon[i+1]]) <= 1e-24
                               for i in range(1, len(polygon)-1)):
                            report.add("error", "ZERO_AREA", "Face has effectively zero area.", line_no)
                        for a, b in zip(polygon, polygon[1:] + polygon[:1]):
                            if a != b:
                                edge_use[tuple(sorted((a, b)))] += 1
                except (ValueError, OverflowError) as exc:
                    report.add("error", "INVALID_RECORD", f"{tag}: {exc}", line_no)
    except (OSError, UnicodeError) as exc:
        report.add("error", "READ_ERROR", str(exc))

    report.vertices = len(vertices)
    report.materials_used = sorted(used_materials)
    report.boundary_edges = sum(n == 1 for n in edge_use.values())
    report.nonmanifold_edges = sum(n > 2 for n in edge_use.values())
    if vertices:
        lo = [min(v[i] for v in vertices) for i in range(3)]
        hi = [max(v[i] for v in vertices) for i in range(3)]
        report.bounds = {"min": lo, "max": hi, "size": [hi[i]-lo[i] for i in range(3)]}
    if not report.faces or not report.vertices:
        report.add("error", "EMPTY_MESH", "No valid polygon geometry found.")
    if report.nonmanifold_edges:
        report.add("error", "NONMANIFOLD", f"{report.nonmanifold_edges} edges belong to more than two faces.")
    if report.boundary_edges:
        report.add("error" if require_closed else "warning", "BOUNDARY",
                   f"{report.boundary_edges} boundary edges; open surfaces may be intentional.")
    if require_uv and missing_uv:
        report.add("error", "MISSING_UV", f"{missing_uv} faces have at least one corner without UVs.")
    if max_triangles is not None and report.triangles > max_triangles:
        report.add("error", "TRIANGLE_BUDGET", f"{report.triangles} estimated triangles exceed {max_triangles}.")
    if faces_without_material:
        report.add("warning", "NO_MATERIAL", f"{faces_without_material} faces have no material assignment.")
    if check_materials:
        known = set()
        for name in sorted(libraries):
            candidate = path.parent / name
            try:
                # No access outside the export directory, even via a symlink.
                if not candidate.resolve().is_relative_to(path.parent.resolve()):
                    report.add("error", "UNSAFE_MTL_PATH", f"External material library path: {name}")
                    continue
                with candidate.open(encoding="utf-8-sig") as mtl:
                    for raw in mtl:
                        parts = raw.split("#", 1)[0].split(maxsplit=1)
                        if len(parts) == 2 and parts[0] == "newmtl":
                            known.add(parts[1].strip())
            except (OSError, UnicodeError):
                report.add("error", "MISSING_MTL", f"Cannot read material library: {name}")
        for name in sorted(used_materials - known):
            report.add("error", "UNDEFINED_MATERIAL", f"Material not found in local MTL files: {name}")
    return report


def discover(paths: Iterable[Path]) -> list[Path]:
    found = set()
    for path in paths:
        if path.is_dir():
            found.update(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() == ".obj")
        elif path.is_file() and path.suffix.lower() == ".obj":
            found.add(path)
        else:
            raise ValueError(f"Not an existing OBJ or directory: {path}")
    return sorted(found, key=str)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", metavar="PATH", nargs="+", type=Path)
    parser.add_argument("--max-triangles", type=int, help="Estimated triangle limit per file.")
    parser.add_argument("--require-uv", action="store_true")
    parser.add_argument("--require-closed", action="store_true")
    parser.add_argument("--skip-materials", action="store_true", help="Skip MTL existence and material name checks.")
    parser.add_argument("--warnings-as-errors", action="store_true")
    parser.add_argument("--json", action="store_true", help="Output machine-readable findings.")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)
    if args.max_triangles is not None and args.max_triangles < 0:
        parser.error("--max-triangles must not be negative")
    try:
        paths = discover(args.paths)
    except ValueError as exc:
        parser.error(str(exc))
    if not paths:
        parser.error("No OBJ files found")
    reports = [audit(p, max_triangles=args.max_triangles, require_uv=args.require_uv,
                     require_closed=args.require_closed, check_materials=not args.skip_materials) for p in paths]
    errors = sum(f.severity == "error" for r in reports for f in r.findings)
    warnings = sum(f.severity == "warning" for r in reports for f in r.findings)
    if args.json:
        print(json.dumps({"version": VERSION, "files": [asdict(r) for r in reports],
                          "summary": {"errors": errors, "warnings": warnings}}, indent=2))
    else:
        for r in reports:
            print(f"{r.path}: {r.vertices} vertices, {r.faces} faces, ~{r.triangles} triangles")
            for f in r.findings:
                location = f":{f.line}" if f.line else ""
                print(f"  {f.severity.upper()} {f.code}{location}: {f.message}")
        print(f"{len(reports)} file(s) | {errors} error(s) | {warnings} warning(s)")
    return int(bool(errors or (args.warnings_as_errors and warnings)))


if __name__ == "__main__":
    sys.exit(main())
