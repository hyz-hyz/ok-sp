import unittest

from release_notes import changes, filenames, render


class ReleaseNotesTests(unittest.TestCase):
    repo = "Els00Qan/ok-sp"
    tag = "v0.2.0"
    assets = [
        "ok-sp-win32-Standard-setup-0.2.0-http-update.exe",
        "ok-sp-win32-Standard-setup-0.2.0.exe",
        "ok-sp-win32-Standard-full-v0.2.0.zip",
        "ok-sp-win32-Standard-update.json",
    ]

    def test_announcement_contains_only_changelog_bullets(self):
        log = (
            "# 更新记录\n\n"
            "## OK-SP v0.2.0 · 测试版本\n\n"
            "- 第一项更新\n"
            "- 第二项更新\n\n"
            "[完整更新记录](https://example.invalid/)\n\n"
            "## OK-SP v0.1.9\n\n"
            "- 旧版本内容\n"
        )
        notes = render(self.repo, self.tag, self.assets, log)
        self.assertEqual(notes, "- 第一项更新\n- 第二项更新\n")
        for unwanted in ("下载", "安装", "http", "|", "风险", "旧版本内容"):
            self.assertNotIn(unwanted, notes)

    def test_missing_asset(self):
        for name in self.assets:
            with self.subTest(name=name), self.assertRaises(ValueError):
                render(self.repo, self.tag, set(self.assets) - {name}, "## OK-SP v0.2.0\n- 更新")

    def test_missing_notes(self):
        with self.assertRaises(ValueError):
            render(self.repo, self.tag, self.assets, "## OK-SP v0.1.9\n- 旧版本内容")

    def test_prerelease(self):
        tag = "v0.2.0-beta.1"
        assets = [name.replace("0.2.0", "0.2.0-beta.1") for name in self.assets]
        notes = render(self.repo, tag, assets, "## OK-SP v0.2.0-beta.1\n- 测试版更新")
        self.assertEqual(notes, "- 测试版更新\n")

    def test_only_current_notes(self):
        log = "## OK-SP v0.2.0-beta.1\n- beta\n## OK-SP v0.2.0 · 版本说明\n\n- 本次更新\n## OK-SP v0.1.17\n- old"
        self.assertEqual(changes(self.tag, log), "- 本次更新")
        self.assertEqual(changes("v0.2.1", log), "")

    def test_invalid_label(self):
        with self.assertRaises(ValueError):
            filenames("v0.2.0/test")


if __name__ == "__main__":
    unittest.main()
