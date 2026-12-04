"""Marketplace text in other languages: English in index.json, the rest in a signed index-i18n.json (#1239)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import registry.__main__ as cli
from registry import i18n, index, listings, minisign, publish, upload
from registry.testkey import TEST_KEY
from tests.fixtures import FakeReviewer, FakeSource, TempRoot, files_for, listing, manifest, release, signature, zip_bytes
from tests.test_publish import NOW, REPO

NET = {"network": {"hosts": ["libretranslate.com"], "reason": "%net.reason%"}}
EN = {"name": "Karaoke Flow", "summary": "Syllable effects from presets.", "shot": "The preset panel.",
      "net.reason": "Sends the selected lines to translate them."}
KO = {"name": "카라오케 흐름", "summary": "프리셋으로 만드는 음절 효과.", "net.reason": "선택한 줄을 보내 번역합니다."}


def translated(version="1.0.0", catalogs=None, **extra) -> bytes:
    m = manifest(version, name="%name%", summary="%summary%",
                 screenshots=[{"path": "shots/one.png", "caption": "%shot%"}], **extra)
    catalogs = {"en": EN, "ko": KO} if catalogs is None else catalogs
    return zip_bytes(files_for(m, **{f"i18n/{lang}.json": json.dumps(c).encode() for lang, c in catalogs.items()}))


class MarketplaceTextTests(unittest.TestCase):
    def setUp(self):
        self.root = TempRoot()
        self.out = tempfile.TemporaryDirectory()
        self.site = Path(self.out.name)
        self.uploader = upload.LocalUploader(self.site)
        self.source, self.reviewer = FakeSource(), FakeReviewer()
        self.root.add_listing(listing())

    def tearDown(self):
        self.root.cleanup()
        self.out.cleanup()

    def add(self, version, data):
        self.source.add(REPO, release(version, data, signature(data)))

    def run_once(self):
        current = listings.load_listings(self.root.path)
        config = listings.load_config(self.root.path)
        report = publish.run(self.root.path, current, config, self.source, self.uploader, self.reviewer, NOW)
        with mock.patch.object(cli, "ROOT", self.root.path):
            serial = cli.publish_index(current, [], config, self.uploader, TEST_KEY, NOW)
        return report, serial

    def signed(self, name: str) -> tuple[dict, str]:
        data = (self.site / name).read_bytes()
        verified = minisign.verify(data, (self.site / f"{name}.minisig").read_text(), [TEST_KEY.public])
        return json.loads(data), verified

    def test_the_index_holds_english_and_index_i18n_the_other_languages(self):
        self.add("1.0.0", translated())
        report, serial = self.run_once()
        self.assertEqual(report.published, ["alice.karaoke-flow 1.0.0"])
        idx, _ = self.signed("index.json")
        v = idx["plugins"][0]["versions"][0]
        self.assertEqual((v["name"], v["summary"], v["screenshots"][0]["caption"]),
                         ("Karaoke Flow", "Syllable effects from presets.", "The preset panel."))
        self.assertNotIn("texts", v)
        texts, comment = self.signed("index-i18n.json")
        self.assertEqual(texts["serial"], idx["serial"])
        self.assertEqual(texts["serial"], serial)
        self.assertEqual(texts["plugins"], {"alice.karaoke-flow": {"1.0.0": {"ko": {"/name": KO["name"], "/summary": KO["summary"]}}}})
        self.assertEqual(index.text_problems(texts), [])
        self.assertIn(f"file:index-i18n.json serial:{serial} ", comment.trusted_comment + " ")

    def test_permission_reasons_are_translated(self):
        self.add("1.0.0", translated(permissions=NET))
        current = listings.load_listings(self.root.path)
        config = listings.load_config(self.root.path)
        report = publish.run(self.root.path, current, config, self.source, self.uploader, self.reviewer, NOW)
        pid, version, record = self.reviewer.approvals[-1]
        self.root.approve(pid, version, record)
        self.run_once()
        idx, _ = self.signed("index.json")
        self.assertEqual(idx["plugins"][0]["versions"][0]["permissions"]["network"]["reason"], EN["net.reason"])
        texts, _ = self.signed("index-i18n.json")
        self.assertEqual(texts["plugins"]["alice.karaoke-flow"]["1.0.0"]["ko"]["/permissions/network/reason"], KO["net.reason"])
        self.assertEqual(report.held, ["alice.karaoke-flow 1.0.0: asks for network host libretranslate.com"])

    def test_a_key_english_lacks_is_refused(self):
        self.add("1.0.0", translated(catalogs={"en": {k: v for k, v in EN.items() if k != "summary"}}))
        report, _ = self.run_once()
        self.assertEqual(report.refused, ["alice.karaoke-flow 1.0.0: /summary names the text %summary%, "
                                          "and i18n/en.json doesn’t hold it"])

    def test_an_i18n_file_must_be_a_json_object_of_strings(self):
        self.add("1.0.0", translated(catalogs={"en": EN, "ko": {"name": 3}}))
        report, _ = self.run_once()
        self.assertEqual(report.refused, ["alice.karaoke-flow 1.0.0: i18n/ko.json isn't a JSON object of strings"])

    def test_without_translations_there_is_no_index_i18n_and_the_serial_stays(self):
        self.add("1.0.0", translated(catalogs={"en": EN}))
        _, serial = self.run_once()
        self.assertFalse((self.site / "index-i18n.json").exists())
        idx, _ = self.signed("index.json")
        self.assertEqual(idx["plugins"][0]["versions"][0]["name"], "Karaoke Flow")
        last = json.loads((self.root.path / "published" / "_index.json").read_text())
        self.assertEqual(last["sha256"], index.content_hash(index.build(listings.load_listings(self.root.path), {
            "alice.karaoke-flow": publish.load_state(self.root.path, "alice.karaoke-flow")}, [],
            listings.load_config(self.root.path))))
        self.assertEqual(self.run_once()[1], None)
        self.assertEqual(serial, 1)

    def test_new_texts_alone_raise_the_serial(self):
        self.add("1.0.0", translated())
        self.run_once()
        state = publish.load_state(self.root.path, "alice.karaoke-flow")
        state["versions"][0]["texts"]["ko"]["/name"] = "새 이름"
        publish.save_state(self.root.path, state)
        _, serial = self.run_once()
        self.assertEqual(serial, 2)
        texts, _ = self.signed("index-i18n.json")
        self.assertEqual(texts["serial"], 2)

    def test_the_schema_takes_only_text_pointers(self):
        good = {"serial": 1, "generated": "2027-01-19T10:00:00Z", "plugins": {"alice.karaoke-flow": {"1.0.0": {"ko": {
            "/name": "a", "/screenshots/0/caption": "b", "/permissions/files/1/title": "c"}}}}}
        self.assertEqual(index.text_problems(good), [])
        for forged in ("/permissions/network", "/url", "/sha256", "/version", "/packages/linux-x64/url",
                       "/permissions/network/hosts/0", "/name/x"):
            doc = json.loads(json.dumps(good))
            doc["plugins"]["alice.karaoke-flow"]["1.0.0"]["ko"][forged] = "x"
            self.assertNotEqual(index.text_problems(doc), [], forged)

    def test_only_language_catalogs_give_texts(self):
        entry = {"name": "%name%", "permissions": {}}
        texts = i18n.localize(entry, {"en": {"name": "N"}, "ko": {"name": "K"}, "notes": {"name": "X"}})
        self.assertEqual((entry["name"], texts), ("N", {"ko": {"/name": "K"}}))


if __name__ == "__main__":
    unittest.main()
