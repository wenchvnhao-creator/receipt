"""C11 scan 测试：FAIL 必须非零退出，误报反例必须干净。"""

from __future__ import annotations

import os
import tempfile
import unittest

import support
from receipt_kit.report import scan

VALID_ID = "110101199001011237"
PHONE = "13800138000"


class SelfTestTests(unittest.TestCase):
    def test_builtin_selftest_passes(self):
        ok, failures = scan.run_selftest()
        self.assertTrue(ok, failures)

    def test_selftest_contains_false_positive_cases(self):
        names = [case[0] for case in scan.SELFTEST_CASES]
        for expected in ("git 40 位哈希", "日期戳", "备份文件名", "正常正文含数字", "私网 IP"):
            self.assertIn(expected, names)


class RuleTests(unittest.TestCase):
    def test_valid_id_fails(self):
        findings = scan.scan_text(f"证件 {VALID_ID}")
        self.assertTrue(scan.has_failure(findings))
        self.assertIn("id_card", [finding.rule for finding in findings])

    def test_masked_id_passes(self):
        self.assertEqual(scan.scan_text("证件 110101********1237"), [])

    def test_invalid_checksum_passes(self):
        self.assertEqual(scan.scan_text("准考证号 110101199001011234"), [])

    def test_phone_fails(self):
        findings = scan.scan_text(f"电话 {PHONE}")
        self.assertTrue(scan.has_failure(findings))

    def test_private_key_fails(self):
        findings = scan.scan_text("-----BEGIN OPENSSH PRIVATE KEY-----")
        self.assertTrue(scan.has_failure(findings))

    def test_secret_assignment_fails(self):
        findings = scan.scan_text('token = "abcdef123456"')
        self.assertTrue(scan.has_failure(findings))

    def test_environment_variable_is_not_a_secret(self):
        self.assertEqual(scan.scan_text('token = os.environ["API_TOKEN"]'), [])

    def test_cloud_key_fails(self):
        findings = scan.scan_text("AKIAABCDEFGHIJKLMNOP")
        self.assertTrue(scan.has_failure(findings))

    def test_public_ip_warns_but_does_not_fail(self):
        findings = scan.scan_text("服务器 203.0.113.9")
        self.assertFalse(scan.has_failure(findings))
        self.assertIn("public_ipv4", [finding.rule for finding in findings])

    def test_private_ip_is_clean(self):
        self.assertEqual(scan.scan_text("内网 192.168.1.10"), [])

    def test_placeholder_residue_warns(self):
        findings = scan.scan_text("证件号（略）")
        self.assertFalse(scan.has_failure(findings))
        self.assertIn("placeholder_residue", [finding.rule for finding in findings])

    def test_real_name_fails_only_when_listed(self):
        text = "考生示例甲的成绩已更正"
        self.assertEqual(scan.scan_text(text), [])
        findings = scan.scan_text(text, names=["示例甲"])
        self.assertTrue(scan.has_failure(findings))

    def test_suppression_marker(self):
        findings = scan.scan_text(f"文档里的示例 {VALID_ID}  # scan:allow")
        self.assertEqual(findings, [])

    def test_counts(self):
        findings = scan.scan_text(f"{VALID_ID}\n203.0.113.9")
        self.assertEqual(scan.counts(findings)[scan.FAIL], 1)
        self.assertEqual(scan.counts(findings)[scan.WARN], 1)


class PathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relative, text):
        path = os.path.join(self.root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True) if os.path.dirname(path) else None
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_scan_path_finds_leak(self):
        self.write("report.md", f"| 电话 | {PHONE} |")
        findings = scan.scan_path(self.root)
        self.assertTrue(scan.has_failure(findings))
        self.assertTrue(all(finding.filename for finding in findings))

    def test_scan_path_skips_git_dir(self):
        self.write(".git/config.md", f"token = {PHONE}")
        findings = scan.scan_path(self.root)
        self.assertEqual(findings, [])

    def test_scan_path_skips_binary_suffixes(self):
        self.write("image.png", f"{PHONE}")
        findings = scan.scan_path(self.root)
        self.assertEqual(findings, [])

    def test_scan_path_accepts_single_file(self):
        path = self.write("one.txt", f"{VALID_ID}")
        findings = scan.scan_path(path)
        self.assertTrue(scan.has_failure(findings))


if __name__ == "__main__":
    unittest.main()
