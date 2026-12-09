"""C12 config 测试：配置缺失立即失败（G-03），换配置即换行业（N14/ST-014）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

import support
from receipt_kit.core import gate
from receipt_kit.core.config import ConfigError, config_from_dict, load_config


def base_config():
    with open(support.DEFAULT_CONFIG, encoding="utf-8") as handle:
        return json.load(handle)


class LoadTests(unittest.TestCase):
    def test_default_config_loads(self):
        cfg = support.default_cfg()
        self.assertEqual(cfg.project, "receipt")
        self.assertEqual(cfg.state_label("blocked"), "待批准")
        self.assertEqual(len(cfg.scope_ids()), 3)

    def test_all_states_have_labels(self):
        cfg = support.default_cfg()
        for state in ("intake", "precheck", "backup", "ready", "executed", "verified", "ledgered", "closed", "blocked"):
            self.assertTrue(cfg.state_label(state))
            self.assertNotEqual(cfg.state_label(state), state, "状态必须显示业务语义（N12）")

    def test_missing_file_raises(self):
        with self.assertRaises(ConfigError):
            load_config("/nonexistent/config.json")

    def test_invalid_json_raises(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            handle.write("{oops")
            path = handle.name
        try:
            with self.assertRaises(ConfigError):
                load_config(path)
        finally:
            os.remove(path)


class ValidationTests(unittest.TestCase):
    def assert_invalid(self, data, needle):
        with self.assertRaises(ConfigError) as ctx:
            config_from_dict(data)
        self.assertIn(needle, str(ctx.exception))

    def test_missing_key(self):
        data = base_config()
        del data["kinds"]
        self.assert_invalid(data, "kinds")

    def test_bad_schema_version(self):
        data = base_config()
        data["schemaVersion"] = 2
        self.assert_invalid(data, "schemaVersion")

    def test_unknown_state(self):
        data = base_config()
        data["states"]["done"] = "完成"
        self.assert_invalid(data, "done")

    def test_missing_state_label(self):
        data = base_config()
        del data["states"]["blocked"]
        self.assert_invalid(data, "blocked")

    def test_empty_scope_levels(self):
        data = base_config()
        data["scopeLevels"] = []
        self.assert_invalid(data, "两档")

    def test_duplicate_scope_id(self):
        data = base_config()
        data["scopeLevels"].append({"id": "record-only", "label": "重复"})
        self.assert_invalid(data, "重复")

    def test_gate_without_label(self):
        data = base_config()
        data["gates"]["data-write"] = {"approverRole": "谁"}
        self.assert_invalid(data, "label")

    def test_threshold_must_be_numeric(self):
        data = base_config()
        data["thresholds"] = {"firstResponseMinutes": "十分钟"}
        self.assert_invalid(data, "数值")


class ConfigSwapTests(unittest.TestCase):
    """同一套 core，换成保洁派工口径后链路照样走通，核心代码零改动。"""

    def test_cleaning_chain(self):
        cfg = support.cleaning_cfg()
        self.assertEqual(cfg.kind_label("deep-clean"), "深度保洁")

        events = [support.opened(cfg, "C-0001", "deep-clean", "app", "客户要求改约到周六上午（合成样本）")]
        events = support.append_transition(
            events, cfg, "precheck", {"read_scope": "看现场照片", "expected_hits": 3}
        )
        events = support.append_transition(events, cfg, "backup", {"backup_path": "/tmp/photo.zip"})
        events = support.append_transition(
            events,
            cfg,
            "ready",
            {
                "change_plan": "改派到周六 09:00",
                "rollback_plan": "改回原时段",
                "scope": "order-and-photo",
                "gates": ["refund"],
            },
        )
        events = support.append_transition(events, cfg, "blocked")
        ticket = support.replay(events)
        self.assertEqual(ticket.status, "blocked")

        approval = support.normalize(
            gate.approval_event(cfg, ticket, "refund", "店长", support.FIXED_AT),
            len(events) + 1,
        )
        events = support.append_transition(events + [approval], cfg, "ready")
        events = support.append_transition(
            events, cfg, "executed", {"executor": "客服 01", "executed_at": support.FIXED_AT}
        )
        events = support.append_transition(events, cfg, "verified", {"verify_result": "客户已确认"})
        events = support.append_transition(events, cfg, "ledgered", {"ledger_ref": "结算单 S-778"})
        events = support.append_transition(events, cfg, "closed", {"result": "finished"})
        self.assertEqual(support.replay(events).status, "closed")

    def test_package_config_copies_are_in_sync(self):
        """仓库根 config/ 与包内 src/receipt_kit/config/ 必须逐字一致，防止两份漂移。"""
        for name in ("default.zh-CN.json", "generic.zh-CN.json", "sample.cleaning.json"):
            with open(os.path.join(support.ROOT, "config", name), encoding="utf-8") as left:
                root_text = left.read()
            with open(os.path.join(support.ROOT, "src", "receipt_kit", "config", name), encoding="utf-8") as right:
                package_text = right.read()
            self.assertEqual(root_text, package_text, f"{name} 两份副本不一致")

    def test_same_state_means_different_words(self):
        default = support.default_cfg()
        cleaning = support.cleaning_cfg()
        self.assertEqual(default.state_label("closed"), "已闭环")
        self.assertEqual(cleaning.state_label("closed"), "已完工")


if __name__ == "__main__":
    unittest.main()
