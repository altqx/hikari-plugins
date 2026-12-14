import json
import unittest

from registry import package
from tests.fixtures import PLATFORMS, SVG, files_for, jpeg, manifest, png, tool, with_tools, zip_bytes


def opened(files, **kw):
    return package.open_package(zip_bytes(files, **kw), api_version=1)


class PackageTests(unittest.TestCase):
    def refused(self, files, pattern, **kw):
        with self.assertRaisesRegex(package.PackageError, pattern):
            opened(files, **kw)

    def test_a_good_package(self):
        pkg = opened(files_for(manifest()))
        self.assertEqual(pkg.manifest["id"], "alice.karaoke-flow")
        self.assertEqual(pkg.readme, "# Karaoke Flow\n")
        self.assertEqual(pkg.screenshot_sizes, [(1280, 720)])

    def test_media_are_optional_to_pl1(self):
        opened(files_for(manifest(icon=None, screenshots=None), **{"icon.png": None, "shots/one.png": None}))

    def test_paths_follow_pl1(self):
        for bad in ("../evil.lua", "/abs.lua", "con.lua", "a/lpt1.txt", "trailing.", "ü.lua", "a//b.lua"):
            with self.subTest(bad):
                self.refused(files_for(manifest(), **{bad: b"x"}), "bad path")
        self.refused(files_for(manifest(), **{"MAIN.lua": b"x"}), "bad path")
        self.refused(files_for(manifest(), **{"shots": b"x"}), "share the name")
        self.refused(files_for(manifest(), **{"link.lua": b"/etc/passwd"}), "symbolic link", symlink="link.lua")

    def test_limits(self):
        many = {f"f{i}.txt": b"" for i in range(package.MAX_PACKAGE_FILES)}
        self.refused({**files_for(manifest()), **many}, "more than 4096 files")

    def test_manifest(self):
        self.refused(files_for(manifest(), **{"hikari-plugin.json": None}), "no hikari-plugin.json")
        self.refused(files_for(manifest(), **{"hikari-plugin.json": b"{"}), "not JSON")
        self.refused(files_for(manifest(id="Not An Id")), "manifest: id")
        self.refused(files_for(manifest(summary="x" * 101)), "manifest: summary")
        self.refused(files_for(manifest(summary="two\nlines")), "manifest: summary")
        self.refused(files_for(manifest(api=2)), "needs API 2")
        self.refused(files_for(manifest(main="other.lua")), "main file missing")
        self.refused(files_for(manifest(icon="icon.gif")), "manifest: icon")
        self.refused(files_for(manifest(screenshots=[{"path": "a.png"}])), "manifest: screenshots")

    def test_icon(self):
        self.refused(files_for(manifest(), **{"icon.png": png(128, 128)}), r"icon\.png is 128x128 px, not 256x256 px\.$")
        self.refused(files_for(manifest(), **{"icon.png": jpeg(256, 256)}), r"icon\.png isn't a PNG")
        self.refused(files_for(manifest(icon="missing.png")), r"missing\.png names no file in the package")
        opened(files_for(manifest(icon="icon.svg"), **{"icon.svg": SVG}))
        opened(files_for(manifest(icon="icon.svg"), **{"icon.svg": b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
                                                       b'"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">' + SVG}))
        opened(files_for(manifest(icon="icon.svg"), **{"icon.svg": SVG.replace(b'fill="#145c4c"', b'fill="url(#g)"')}))
        for svg, why in [
            (SVG.replace(b"0 0 48 48", b"0 0 48 40"), "has no square viewBox on its <svg>"),
            (SVG.replace(b"<rect", b"<script>alert(1)</script><rect"), "holds a <script> element"),
            (SVG.replace(b"<rect", b'<rect onclick="x()"'), "has an onclick attribute"),
            (SVG.replace(b"<rect", b'<image href="https://evil.example/x.png"/><rect'), "has an href that points outside"),
            (SVG.replace(b"<rect", b'<image HREF="https://evil.example/x.png"/><rect'), "has an HREF that points outside"),
            (SVG.replace(b'fill="#145c4c"', b'fill="url(https://evil.example/p)"'), "url\\( that points outside"),
            (SVG.replace(b'fill="#145c4c"', b'fill="&#117;rl(https://evil.example/p)"'), "url\\( that points outside"),
            (SVG.replace(b'fill="#145c4c"', b'fill="\\75 rl(https://evil.example/p)"'), "url\\( that points outside"),
            (SVG.replace(b'fill="#145c4c"', b'fill="\\@import x"'), "imports a style sheet"),
            (SVG.replace(b'fill="#145c4c"', b'fill="expression(alert(1))"'), "CSS expression"),
            (SVG.replace(b"<rect", b"<text>url(https://evil.example/p)</text><rect"), "url\\( that points outside"),
            (SVG.replace(b"<rect", b"<style>rect{fill:red}</style><rect"), "holds a <style> element"),
            (SVG.replace(b"<rect", b"<style>@import 'https://evil.example/a.css';</style><rect"), "holds a <style> element"),
            (SVG.replace(b"<rect", b'<rect style="fill:red"'), "has a style attribute"),
            (b'<!DOCTYPE svg [<!ENTITY x "y">]>' + SVG, "declares entities or attributes in its DOCTYPE"),
            (b"<svg", "isn't well-formed XML"),
        ]:
            with self.subTest(why):
                self.refused(files_for(manifest(icon="icon.svg"), **{"icon.svg": svg}),
                             r"^The package breaks the media rules: icon\.svg .*" + why)

    def test_screenshots(self):
        opened(files_for(manifest(screenshots=[{"path": "s.jpg", "caption": "c"}]), **{"s.jpg": jpeg(1920, 1080)}))
        opened(files_for(manifest(), **{"shots/one.png": png(1366, 768)}))
        for shot, why in [(png(1280, 960), "16:9"), (png(1024, 576), "16:9"), (png(2560, 1440), "16:9"),
                          (jpeg(1280, 720), "isn't a PNG")]:
            with self.subTest(why):
                self.refused(files_for(manifest(), **{"shots/one.png": shot}), why)
        twice = [{"path": "shots/one.png", "caption": "a"}, {"path": "shots/one.png", "caption": "b"}]
        self.refused(files_for(manifest(screenshots=twice)), r"shots/one\.png repeats another screenshot")
        self.refused(files_for(manifest(), **{"shots/one.png": png(1280, 720) + bytes(2 * 1024 * 1024)}),
                     r"shots/one\.png is larger than 2 MiB")
        self.refused(files_for(manifest(), **{"shots/one.png": png(1280, 960)}),
                     r"shots/one\.png is 1280x960 px; a screenshot is 16:9, from 1280x720 to 1920x1080 px\.$")

    def test_readme(self):
        self.refused(files_for(manifest(), **{"README.md": b"\xff\xfe"}), r"README\.md isn't UTF-8")
        self.refused(files_for(manifest(), **{"README.md": b"a" * (128 * 1024 + 1)}), r"README\.md is larger than 128 KiB")

    def test_schema_matches_pl1_plus_media(self):
        schema = json.loads(package.SCHEMA.read_text())
        self.assertFalse(schema["additionalProperties"])
        for field in ("summary", "icon", "screenshots"):
            self.assertIn(field, schema["properties"])

    def test_fields_only_the_app_schema_had(self):
        node = {"id": "glow", "title": "Glow", "file": "nodes/glow.lua",
                "inputs": [{"name": "strength", "type": "Number", "default": 1}], "outputs": [{"name": "tags", "type": "Tags"}]}
        restricted = manifest(permissions={"vcs.read": "Compares with a branch."},
                              contributes={"panels": [{"id": "marks", "title": "Marks", "area": "left"}], "nodes": [node]})
        opened(files_for(restricted, **{"nodes/glow.lua": b"tags = ''\n"}))
        qml = manifest(tier="unrestricted", contributes={"panels": [{"id": "view", "title": "View", "qml": "view.qml"}]})
        opened(files_for(qml, **{"view.qml": b"import QtQuick\nItem {}\n"}))

    def test_a_qml_panel_needs_the_unrestricted_tier(self):
        qml = manifest(contributes={"panels": [{"id": "view", "title": "View", "qml": "view.qml"}]})
        self.refused(files_for(qml, **{"view.qml": b"import QtQuick\nItem {}\n"}), "manifest")

    def test_wasm_plugin_and_webview_entry_and_min_hikari(self):
        wasm_manifest = manifest(
            main=None,
            wasm="plugin.wasm",
            hikari=">=0.1.0",
            contributes={"commands": [{"id": "run", "title": "Run"}]},
        )
        wasm_files = files_for(wasm_manifest, **{"main.lua": None, "plugin.wasm": b"\x00asm\x01\x00\x00\x00"})
        pkg = opened(wasm_files)
        self.assertEqual(pkg.manifest["wasm"], "plugin.wasm")
        self.assertEqual(pkg.manifest["hikari"], ">=0.1.0")
        self.refused(files_for(wasm_manifest, **{"main.lua": None}), "wasm file missing")
        self.refused(files_for({**wasm_manifest, "hikari": ">=0.1.0-beta.7"}, **{"main.lua": None, "plugin.wasm": b"\x00asm"}), "manifest: hikari")

        web_restricted = manifest(
            main=None,
            wasm="plugin.wasm",
            contributes={"panels": [{"id": "view", "title": "View", "entry": "ui/index.html"}]},
        )
        self.refused(files_for(web_restricted, **{"main.lua": None, "plugin.wasm": b"\x00asm", "ui/index.html": b"<!doctype html>"}), "manifest")
        web_full = {**web_restricted, "tier": "unrestricted"}
        opened(files_for(web_full, **{"main.lua": None, "plugin.wasm": b"\x00asm", "ui/index.html": b"<!doctype html>"}))
        self.refused(files_for(web_full, **{"main.lua": None, "plugin.wasm": b"\x00asm"}), "panel entry file missing")

    def test_a_package_for_one_platform_may_hold_256_mib(self):
        m = with_tools()
        big = {**files_for(m), tool("linux-x64"): b"x", "data/big.bin": bytes(100 * 1024 * 1024)}
        data = zip_bytes(big)
        package.open_package(data, 1, "linux-x64")
        with self.assertRaisesRegex(package.PackageError, "over 64 MiB unpacked"):
            package.open_package(data, 1)
        everything = {**big, tool("windows-x64"): b"x"}
        with self.assertRaisesRegex(package.PackageError, "over 64 MiB unpacked"):
            package.open_package(zip_bytes(everything), 1, "linux-x64")
        with self.assertRaisesRegex(package.PackageError, "over 256 MiB unpacked"):
            package.open_package(zip_bytes({**big, "data/more.bin": bytes(160 * 1024 * 1024)}), 1, "linux-x64")

    def test_programs_need_their_permission_and_unique_ids(self):
        m = with_tools()
        tools = {tool(p): b"x" for p in PLATFORMS}
        opened(files_for(m, **tools))
        self.refused(files_for({**m, "permissions": {}}, **tools), "programs need permissions.programs")
        twice = {**m, "contributes": {"programs": m["contributes"]["programs"] * 2}}
        self.refused(files_for(twice, **tools), "two programs share an id")
        half = {"url": "https://example.com/t.zip", "sha256": "0" * 64, "size": 1, "archive": "zip"}
        download = {**m, "contributes": {"programs": [{"id": "t", "title": "T", "platforms": {"linux-x64": {"download": half}}}]}}
        self.refused(files_for(download), "archive and entry come together")


if __name__ == "__main__":
    unittest.main()
