import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from asset_audit import audit, main

TRIANGLE = "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
UV = "vt 0 0\nvt 1 0\nvt 0 1\n"


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def obj(self, data, name="model.obj"):
        path = self.directory / name
        path.write_text(data, encoding="utf-8")
        return path

    def test_geometry_and_bounds(self):
        path = self.obj(TRIANGLE + UV + "f 1/1 2/2 3/3\n")
        result = audit(path, require_uv=True)
        self.assertEqual((result.vertices, result.faces, result.triangles), (3, 1, 1))
        self.assertEqual(result.bounds["size"], [1, 1, 0])
        self.assertEqual(result.boundary_edges, 3)
        self.assertFalse(any(f.severity == "error" for f in result.findings))

    def test_negative_indices_and_budget(self):
        result = audit(self.obj(TRIANGLE + "f -3 -2 -1\n"), max_triangles=0)
        self.assertEqual(result.faces, 1)
        self.assertIn("TRIANGLE_BUDGET", [f.code for f in result.findings])

    def test_invalid_index(self):
        result = audit(self.obj(TRIANGLE + "f 1 2 0\n"))
        self.assertIn("INVALID_RECORD", [f.code for f in result.findings])
        self.assertEqual(result.faces, 0)

    def test_zero_area(self):
        result = audit(self.obj("v 0 0 0\nv 1 0 0\nv 2 0 0\nf 1 2 3\n"))
        self.assertIn("ZERO_AREA", [f.code for f in result.findings])

    def test_nonmanifold(self):
        result = audit(self.obj(TRIANGLE + "v 0 -1 0\nv 0 0 1\nf 1 2 3\nf 2 1 4\nf 1 2 5\n"))
        self.assertEqual(result.nonmanifold_edges, 1)

    def test_uv_and_closed_requirement(self):
        result = audit(self.obj(TRIANGLE + "f 1 2 3\n"), require_uv=True, require_closed=True)
        errors = {f.code for f in result.findings if f.severity == "error"}
        self.assertTrue({"BOUNDARY", "MISSING_UV"} <= errors)

    def test_mtl(self):
        (self.directory / "mat library.mtl").write_text("newmtl plaster\n", encoding="utf-8")
        path = self.obj("mtllib mat library.mtl\n" + TRIANGLE + "usemtl plaster\nf 1 2 3\n")
        self.assertFalse(any(f.severity == "error" for f in audit(path).findings))
        (self.directory / "mat library.mtl").unlink()
        self.assertIn("UNDEFINED_MATERIAL", [f.code for f in audit(path).findings])

    def test_unsafe_mtl(self):
        result = audit(self.obj("mtllib ../outside.mtl\n" + TRIANGLE + "f 1 2 3\n"))
        self.assertIn("UNSAFE_MTL_PATH", [f.code for f in result.findings])

    def test_json_and_exit_status(self):
        self.obj(TRIANGLE + "f 1 2 3\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main([str(self.directory), "--json", "--warnings-as-errors"])
        self.assertEqual(status, 1)
        payload = json.loads(output.getvalue())
        self.assertEqual(len(payload["files"]), 1)
        self.assertEqual(payload["summary"]["errors"], 0)


if __name__ == "__main__":
    unittest.main()
