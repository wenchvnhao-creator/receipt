"""C4 redact 测试：只按精确名单替换、证件号必须过校验位、脱敏后不得有残留。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core import redact
from receipt_kit.core.redact import RedactError

VALID_ID = "110101199001011237"
INVALID_ID = "110101199001011234"  # 校验位不对：18 位但应是准考证号一类
PHONE = "13800138000"
GIT_HASH = "da39a3ee5e6b4b0d3255bfef95601890afd80709"


class IdCardTests(unittest.TestCase):
    def test_valid_id_has_valid_checksum(self):
        self.assertTrue(redact.is_valid_id_card(VALID_ID))
        self.assertFalse(redact.is_valid_id_card(INVALID_ID))

    def test_invalid_checksum_is_not_treated_as_id(self):
        result = redact.redact_text(f"准考证号 {INVALID_ID}")
        self.assertEqual(result.text, f"准考证号 {INVALID_ID}")
        self.assertEqual(result.summary(), {})

    def test_id_mask_keeps_front_and_back(self):
        result = redact.redact_text(f"身份证 {VALID_ID}")
        self.assertIn("110101********1237", result.text)
        self.assertNotIn(VALID_ID, result.text)

    def test_id_embedded_in_longer_token_is_not_matched(self):
        result = redact.redact_text(f"x{VALID_ID}x")
        self.assertEqual(result.text, f"x{VALID_ID}x")


class PhoneTests(unittest.TestCase):
    def test_phone_is_masked(self):
        result = redact.redact_text(f"电话 {PHONE}")
        self.assertIn("138****8000", result.text)
        self.assertNotIn(PHONE, result.text)

    def test_git_hash_is_not_a_phone(self):
        """既有工程踩过的坑：40 位哈希曾被误判成手机号。"""
        result = redact.redact_text(f"commit {GIT_HASH}")
        self.assertEqual(result.text, f"commit {GIT_HASH}")

    def test_phone_inside_alphanumeric_token_is_not_matched(self):
        result = redact.redact_text(f"abc{PHONE}def")
        self.assertEqual(result.text, f"abc{PHONE}def")

    def test_phone_after_chinese_char_is_matched(self):
        result = redact.redact_text(f"电话{PHONE}")
        self.assertIn("138****8000", result.text)


class NameTests(unittest.TestCase):
    def test_exact_name_is_replaced_with_label(self):
        result = redact.redact_text("考生示例甲反馈问题", names=["示例甲"])
        self.assertEqual(result.text, "考生对象A反馈问题")
        self.assertEqual(result.mapping, {"示例甲": "对象A"})

    def test_labels_are_sequential(self):
        result = redact.redact_text("示例甲与示例乙", names=["示例乙", "示例甲"])
        self.assertEqual(result.text, "对象A与对象B")

    def test_phrase_is_not_destroyed(self):
        """既有事故：宽泛正则把"考生编排协调"删成"考生排协调"。"""
        text = "本次考生编排协调 3 次，考生示例甲参与 1 次"
        result = redact.redact_text(text, names=["示例甲"])
        self.assertIn("考生编排协调 3 次", result.text)
        self.assertIn("考生对象A", result.text)

    def test_single_char_name_is_refused(self):
        with self.assertRaises(RedactError) as ctx:
            redact.redact_text("张老师", names=["张"])
        self.assertIn("只有 1 个字", str(ctx.exception))

    def test_name_not_present_is_not_counted(self):
        result = redact.redact_text("无关正文", names=["示例甲"])
        self.assertEqual(result.text, "无关正文")
        self.assertEqual(result.hits, {})

    def test_duplicate_names_are_deduped(self):
        result = redact.redact_text("示例甲", names=["示例甲", " 示例甲 "])
        self.assertEqual(result.text, "对象A")
        self.assertEqual(result.hits["name"], 1)


class StrategyTests(unittest.TestCase):
    def test_remove_strategy_deletes_value(self):
        result = redact.redact_text(f"电话 {PHONE}。", strategies={"phone": "remove"})
        self.assertEqual(result.text, "电话 。")

    def test_name_remove_strategy(self):
        result = redact.redact_text("考生示例甲", names=["示例甲"], strategies={"name": "remove"})
        self.assertEqual(result.text, "考生")

    def test_label_strategy_is_invalid_for_id_card(self):
        with self.assertRaises(RedactError) as ctx:
            redact.redact_text(VALID_ID, strategies={"id_card": "label"})
        self.assertIn("不支持策略", str(ctx.exception))

    def test_unknown_kind_is_refused(self):
        with self.assertRaises(RedactError):
            redact.redact_text("x", strategies={"bank_card": "mask"})

    def test_unknown_strategy_is_refused(self):
        with self.assertRaises(RedactError):
            redact.redact_text("x", strategies={"phone": "shred"})

    def test_template_must_contain_placeholder(self):
        with self.assertRaises(RedactError):
            redact.redact_text("示例甲", names=["示例甲"], name_label_template="匿名")

    def test_custom_template(self):
        result = redact.redact_text("示例甲", names=["示例甲"], name_label_template="客户-{n}")
        self.assertEqual(result.text, "客户-A")


class CollectTests(unittest.TestCase):
    def test_collect_counts_all_kinds(self):
        raw = f"示例甲 身份证 {VALID_ID} 电话 {PHONE}"
        found = redact.collect_sensitive(raw, ["示例甲", "不在文中的人"])
        self.assertEqual(found.summary(), {"id_card": 1, "phone": 1, "name": 1})
        self.assertEqual(found.count(), 3)

    def test_labels_run_past_z(self):
        names = [f"示例{n}" for n in range(28)]
        text = "".join(names)
        result = redact.redact_text(text, names=names)
        self.assertIn("对象Z", result.text)
        self.assertIn("对象AA", result.text)

    def test_empty_text(self):
        result = redact.redact_text("")
        self.assertEqual(result.text, "")
        self.assertEqual(result.hits, {})


if __name__ == "__main__":
    unittest.main()
