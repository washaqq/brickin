"""Comprehensive Phase C3b tests for LDraw 3D scene extraction and /api/ldraw/analyze scene payload."""

from __future__ import annotations

import base64
import http.client
import io
import json
import math
import os
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import server
from backend import ldraw

os.environ["APP_QUIET"] = "1"
ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _make_io_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class _SessionClient:
    """Minimal stateful HTTP client with an independent cookie jar."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def _update_cookies(self, set_cookie_headers: list[str]) -> None:
        for hdr in set_cookie_headers:
            jar = SimpleCookie()
            jar.load(hdr)
            for name, morsel in jar.items():
                max_age = morsel["max-age"]
                val = urllib.parse.unquote(morsel.value)
                if (max_age is not None and str(max_age).strip() == "0") or val == "":
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value

    def json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        headers: dict[str, str] = {"Connection": "close"}
        payload: bytes | None = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw_bytes = resp.read()
            self._update_cookies(resp.headers.get_all("Set-Cookie") or [])
            return resp.status, (json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {})
        finally:
            conn.close()

    def register(
        self,
        username: str,
        password: str,
        warehouse_name: str = "",
    ) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {"username": username, "password": password}
        if warehouse_name:
            payload["warehouse_name"] = warehouse_name
        return self.json("POST", "/api/auth/register", payload)


class LDraw3DSceneUnitTest(unittest.TestCase):
    """Unit tests for backend.ldraw.extract_ldraw_scene()."""

    def test_1_single_model_ldr_dims_rotations_and_ldconfig_visuals(self) -> None:
        ldr = "\n".join(
            [
                "0 Title: Single Model",
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 41 40 -24 20 0 0 1 0 1 0 -1 0 0 999999.dat",
                "1 0x2FF8800 -20 8 0 1 0 0 0 1 0 0 0 1 3070b.dat",
            ]
        )
        scene = ldraw.extract_ldraw_scene(ldr)
        self.assertEqual(scene["instance_count"], 3)
        self.assertEqual(scene["primitive_count"], 0)
        self.assertEqual(scene["step_count"], 1)
        self.assertFalse(scene["truncated"])

        inst0, inst1, inst2 = scene["instances"]
        self.assertEqual(inst0["part_code"], "3001")
        self.assertEqual(inst0["pos"], [0.0, 0.0, 0.0])
        self.assertEqual(inst0["rot"], [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0])
        self.assertEqual(inst0["dims"], [80.0, 24.0, 40.0])
        self.assertTrue(inst0["studs"])
        self.assertEqual(inst0["hex"], "#c91a09")
        self.assertEqual(inst0["alpha"], 1.0)

        # Unknown part falls back to (20.0, 24.0, 20.0, True); transparent color 41 has alpha 0.55
        self.assertEqual(inst1["part_code"], "999999")
        self.assertEqual(inst1["pos"], [40.0, -24.0, 20.0])
        self.assertEqual(inst1["rot"], [0.0, 0.0, 1.0, 0.0, 1.0, 0.0, -1.0, 0.0, 0.0])
        self.assertEqual(inst1["dims"], [20.0, 24.0, 20.0])
        self.assertTrue(inst1["studs"])
        self.assertEqual(inst1["hex"], "#aee9ef")
        self.assertEqual(inst1["alpha"], 0.55)

        # Direct hex 0x2FF8800 -> #ff8800, opaque 1.0; tile 3070b has studs=False
        self.assertEqual(inst2["part_code"], "3070b")
        self.assertEqual(inst2["hex"], "#ff8800")
        self.assertEqual(inst2["alpha"], 1.0)
        self.assertFalse(inst2["studs"])

    def test_2_mpd_recursive_transform_color16_and_cycle_depth_guards(self) -> None:
        mpd = "\n".join(
            [
                "0 FILE main.ldr",
                "1 14 20 0 0 0 0 1 0 1 0 -1 0 0 sub.ldr",
                "0 FILE sub.ldr",
                "1 16 10 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "0 NOFILE",
            ]
        )
        scene = ldraw.extract_ldraw_scene(mpd, main_name="main.ldr")
        self.assertEqual(scene["instance_count"], 1)
        inst = scene["instances"][0]
        self.assertEqual(inst["part_code"], "3001")
        # Rotated +10 along local X with 90deg Y rot [0,0,1; 0,1,0; -1,0,0] -> (20, 0, -10)
        self.assertEqual(inst["pos"], [20.0, 0.0, -10.0])
        self.assertEqual(inst["rot"], [0.0, 0.0, 1.0, 0.0, 1.0, 0.0, -1.0, 0.0, 0.0])
        # Inherited color 14 (Yellow)
        self.assertEqual(inst["ldraw_color"], 14)
        self.assertEqual(inst["hex"], "#f2cd37")

        # Cycle guard: a.ldr -> b.ldr -> a.ldr
        cyclic_mpd = "\n".join(
            [
                "0 FILE a.ldr",
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 16 0 0 0 1 0 0 0 1 0 0 0 1 b.ldr",
                "0 FILE b.ldr",
                "1 1 20 0 0 1 0 0 0 1 0 0 0 1 3002.dat",
                "1 16 0 0 0 1 0 0 0 1 0 0 0 1 a.ldr",
            ]
        )
        cyclic_scene = ldraw.extract_ldraw_scene(cyclic_mpd)
        self.assertEqual(cyclic_scene["instance_count"], 2)

        # Depth cap guard: MAX_SUBMODEL_DEPTH = 16
        chain_len = ldraw.MAX_SUBMODEL_DEPTH + 4
        depth_lines: list[str] = []
        for idx in range(chain_len):
            depth_lines.append(f"0 FILE sub_{idx}.ldr")
            depth_lines.append("1 4 0 0 0 1 0 0 0 1 0 0 0 1 3005.dat")
            if idx + 1 < chain_len:
                depth_lines.append(f"1 16 0 0 0 1 0 0 0 1 0 0 0 1 sub_{idx + 1}.ldr")
        depth_scene = ldraw.extract_ldraw_scene("\n".join(depth_lines))
        self.assertGreater(depth_scene["instance_count"], 0)
        self.assertLess(depth_scene["instance_count"], chain_len)
        self.assertEqual(depth_scene["instance_count"], ldraw.MAX_SUBMODEL_DEPTH + 1)

    def test_3_inline_triangle_and_quad_world_transform_and_bounds(self) -> None:
        mpd = "\n".join(
            [
                "0 FILE main.ldr",
                "1 4 10 20 30 1 0 0 0 1 0 0 0 1 prims.ldr",
                "0 FILE prims.ldr",
                "3 16 0 0 0 10 0 0 0 10 0",
                "4 1 0 0 0 0 0 10 10 0 10 10 0 0",
            ]
        )
        scene = ldraw.extract_ldraw_scene(mpd, main_name="main.ldr")
        self.assertEqual(scene["instance_count"], 0)
        self.assertEqual(scene["primitive_count"], 2)
        tri, quad = scene["primitives"]
        self.assertEqual(tri["color"], 4)
        self.assertEqual(tri["hex"], "#c91a09")
        self.assertEqual(tri["verts"], [[10.0, 20.0, 30.0], [20.0, 20.0, 30.0], [10.0, 30.0, 30.0]])
        self.assertEqual(quad["color"], 1)
        self.assertEqual(
            quad["verts"],
            [[10.0, 20.0, 30.0], [10.0, 20.0, 40.0], [20.0, 20.0, 40.0], [20.0, 20.0, 30.0]],
        )
        self.assertEqual(scene["bounds"]["min"], [10.0, 20.0, 30.0])
        self.assertEqual(scene["bounds"]["max"], [20.0, 30.0, 40.0])
        self.assertEqual(scene["bounds"]["center"], [15.0, 25.0, 35.0])
        self.assertEqual(scene["bounds"]["radius"], round(math.sqrt(5.0**2 + 5.0**2 + 5.0**2), 2))

    def test_4_step_tracking_and_truncation_limits(self) -> None:
        ldr = "\n".join(
            [
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "0 STEP",
                "1 1 20 0 0 1 0 0 0 1 0 0 0 1 3002.dat",
                "0 STEP",
                "1 14 40 0 0 1 0 0 0 1 0 0 0 1 3003.dat",
                "1 15 60 0 0 1 0 0 0 1 0 0 0 1 3004.dat",
                "3 4 0 0 0 10 0 0 0 10 0",
                "3 1 0 0 0 10 0 0 0 10 0",
                "4 14 0 0 0 10 0 0 10 10 0 0 10 0",
            ]
        )
        full_scene = ldraw.extract_ldraw_scene(ldr)
        self.assertFalse(full_scene["truncated"])
        self.assertEqual(full_scene["step_count"], 3)
        self.assertEqual([i["step"] for i in full_scene["instances"]], [1, 2, 3, 3])
        self.assertEqual([p["step"] for p in full_scene["primitives"]], [3, 3, 3])

        trunc_inst = ldraw.extract_ldraw_scene(ldr, max_instances=2, max_primitives=10)
        self.assertTrue(trunc_inst["truncated"])
        self.assertEqual(trunc_inst["instance_count"], 2)
        self.assertEqual(trunc_inst["primitive_count"], 3)

        trunc_prim = ldraw.extract_ldraw_scene(ldr, max_instances=10, max_primitives=1)
        self.assertTrue(trunc_prim["truncated"])
        self.assertEqual(trunc_prim["instance_count"], 4)
        self.assertEqual(trunc_prim["primitive_count"], 1)

    def test_7_empty_and_primitive_only_bounds_edge_cases(self) -> None:
        empty_scene = ldraw.extract_ldraw_scene("0 Title: Empty\n0 Name: empty.ldr\n")
        self.assertEqual(empty_scene["instance_count"], 0)
        self.assertEqual(empty_scene["primitive_count"], 0)
        self.assertEqual(empty_scene["step_count"], 0)
        self.assertFalse(empty_scene["truncated"])
        self.assertEqual(
            empty_scene["bounds"],
            {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0], "center": [0.0, 0.0, 0.0], "radius": 0.0},
        )

        prim_only = ldraw.extract_ldraw_scene("3 4 0 0 0 20 0 0 0 20 0\n")
        self.assertEqual(prim_only["instance_count"], 0)
        self.assertEqual(prim_only["primitive_count"], 1)
        self.assertEqual(prim_only["step_count"], 1)
        self.assertEqual(prim_only["bounds"]["min"], [0.0, 0.0, 0.0])
        self.assertEqual(prim_only["bounds"]["max"], [20.0, 20.0, 0.0])
        self.assertEqual(prim_only["bounds"]["center"], [10.0, 10.0, 0.0])
        self.assertEqual(prim_only["bounds"]["radius"], round(math.sqrt(10.0**2 + 10.0**2), 2))

    def test_9_stacked_model_ldraw_y_origin_bounds(self) -> None:
        ldr = "\n".join(
            [
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 1 0 -24 0 1 0 0 0 1 0 0 0 1 3003.dat",
                "1 14 0 -32 0 1 0 0 0 1 0 0 0 1 3022.dat",
            ]
        )
        scene = ldraw.extract_ldraw_scene(ldr)
        self.assertEqual(scene["instance_count"], 3)
        self.assertEqual(scene["bounds"]["min"], [-40.0, -36.0, -20.0])
        self.assertEqual(scene["bounds"]["max"], [40.0, 24.0, 20.0])
        self.assertEqual(scene["bounds"]["center"], [0.0, -6.0, 0.0])


class LDraw3DApiIntegrationTest(unittest.TestCase):
    """HTTP integration tests for scene payload in POST /api/ldraw/analyze."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "ldraw_3d_api.db"
        self.cfg = server.AppConfig(db_path=self.db_path, public_dir=PUBLIC_DIR)
        server.ensure_initialized(self.cfg)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.cfg))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        self.owner = _SessionClient(self.port)
        st, reg = self.owner.register("owner_3d", "OwnerPass123!", warehouse_name="3D Depot")
        self.assertEqual(st, 201, reg)

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def test_5_analyze_scene_per_instance_status_matches_inventory(self) -> None:
        # Seed 1x 3001 Red (ok for qty 1) and 1x 3002 Blue (partial for qty 2); 3005 Yellow is missing
        st, _ = self.owner.json(
            "POST", "/api/parts", {"part_code": "3001", "part_name": "Brick 2x4", "color": "Red", "quantity": 1}
        )
        self.assertEqual(st, 201)
        st, _ = self.owner.json(
            "POST", "/api/parts", {"part_code": "3002", "part_name": "Brick 2x3", "color": "Blue", "quantity": 1}
        )
        self.assertEqual(st, 201)

        ldr_bytes = "\n".join(
            [
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "1 1 80 0 0 1 0 0 0 1 0 0 0 1 3002.dat",
                "1 1 160 0 0 1 0 0 0 1 0 0 0 1 3002.dat",
                "1 14 240 0 0 1 0 0 0 1 0 0 0 1 3005.dat",
            ]
        ).encode("utf-8")

        st, report = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(ldr_bytes), "filename": "status_check.ldr", "match_mode": "exact"},
        )
        self.assertEqual(st, 200, report)
        scene = report["scene"]
        self.assertEqual(scene["instance_count"], 4)
        status_by_part = {inst["part_code"]: inst["status"] for inst in scene["instances"]}
        self.assertEqual(status_by_part["3001"], "ok")
        self.assertEqual(status_by_part["3002"], "partial")
        self.assertEqual(status_by_part["3005"], "missing")

    def test_6_studio_io_zip_scene_extraction_via_api(self) -> None:
        ldr_bytes = "\n".join(
            [
                "1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat",
                "0 STEP",
                "1 14 0 -24 0 1 0 0 0 1 0 0 0 1 3005.dat",
            ]
        ).encode("utf-8")
        io_bytes = _make_io_zip({"model.ldr": ldr_bytes})

        st, report = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(io_bytes), "filename": "studio_ship.io", "match_mode": "exact"},
        )
        self.assertEqual(st, 200, report)
        scene = report["scene"]
        self.assertEqual(scene["instance_count"], 2)
        self.assertEqual(scene["step_count"], 2)
        self.assertGreater(scene["bounds"]["radius"], 0.0)
        self.assertEqual([i["part_code"] for i in scene["instances"]], ["3001", "3005"])

    def test_8_c3a_bom_backward_compatibility_with_scene_present(self) -> None:
        st, _ = self.owner.json(
            "POST", "/api/parts", {"part_code": "3001", "part_name": "Brick 2x4", "color": "Red", "quantity": 1}
        )
        self.assertEqual(st, 201)

        ldr_bytes = b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n1 1 20 0 0 1 0 0 0 1 0 0 0 1 3002.dat\n"
        st, report = self.owner.json(
            "POST",
            "/api/ldraw/analyze",
            {"data": _b64(ldr_bytes), "filename": "compat.ldr", "match_mode": "exact"},
        )
        self.assertEqual(st, 200, report)
        for key in (
            "total_required",
            "total_available",
            "total_missing",
            "buildability_pct",
            "unique_required",
            "unique_complete",
            "unique_missing",
            "submodels_found",
            "match_mode",
            "items",
            "missing_items",
            "warnings",
            "scene",
        ):
            self.assertIn(key, report)
        self.assertEqual(report["total_required"], 2)
        self.assertEqual(report["total_available"], 1)
        self.assertEqual(report["total_missing"], 1)
        self.assertEqual(report["buildability_pct"], 50.0)


if __name__ == "__main__":
    unittest.main()
