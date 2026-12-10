"""数据库适配器：脚本内容、参数校验、bash 语法、SQLite 端到端跑通四道门槛。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import support
from receipt_kit.adapters import db
from receipt_kit.core.config import load_config
from receipt_kit.core.store import Store
from receipt_kit.runner import pipeline
from receipt_kit.runner.types import EXIT_OK, RunSpec

GENERIC = os.path.join(support.ROOT, "config", "generic.zh-CN.json")
CLI = os.path.join(support.ROOT, "cli.py")


def py(code: str):
    return [sys.executable, "-c", code]


def spec(**overrides) -> db.DbAdapterSpec:
    base = dict(dialect="postgres", table="public.users", where="status = 'old'")
    base.update(overrides)
    return db.DbAdapterSpec(**base)


class RenderTests(unittest.TestCase):
    def test_postgres_files_and_hits_contract(self):
        files = db.render(spec())
        self.assertIn("hits=${hits}", files["precheck.sh"])
        self.assertIn("RECEIPT_PG_DSN", files["precheck.sh"])
        self.assertIn("count(*)", files["precheck.sql"])
        self.assertIn("LIMIT 20", files["preview.sql"])
        self.assertIn("preview.sql", files["preview.sh"])
        self.assertIn("\\\\copy", files["backup.sql"])
        self.assertIn("STDOUT", files["backup.sql"])
        self.assertIn("receipt run", files["README.md"])
        self.assertIn("receipt run", files["README.md"])

    def test_mysql_uses_env_contract(self):
        files = db.render(spec(dialect="mysql", table="users"))
        for key in ("RECEIPT_MYSQL_HOST", "RECEIPT_MYSQL_USER", "RECEIPT_MYSQL_DATABASE", "RECEIPT_MYSQL_PWD"):
            self.assertIn(key, files["precheck.sh"])
        self.assertIn("mysql --batch", files["backup.sh"])
        self.assertIn("skip-column-names", files["verify.sh"])

    def test_sqlite_uses_database_file(self):
        files = db.render(spec(dialect="sqlite", table="items", where="value = 'old'"))
        self.assertIn("RECEIPT_SQLITE_DB", files["precheck.sh"])
        self.assertIn("sqlite3", files["backup.sh"])
        self.assertIn("value = 'old'", files["precheck.sql"])

    def test_after_where_used_by_verify(self):
        files = db.render(spec(after_where="status = 'new'"))
        self.assertIn("status = 'new'", files["verify.sql"])
        self.assertIn("status = 'old'", files["precheck.sql"])

    def test_default_name_is_dialect_and_table(self):
        self.assertEqual(spec().resolved_name(), "postgres-public.users")

    def test_rejects_bad_identifiers_and_empty_where(self):
        for bad in (
            db.DbAdapterSpec(dialect="postgres", table="items; drop table x", where="1=1"),
            db.DbAdapterSpec(dialect="postgres", table="items", where="   "),
            db.DbAdapterSpec(dialect="postgres", table="items", where="a = 1; b = 2"),
            db.DbAdapterSpec(dialect="sqlite3", table="items", where="a = 1"),
        ):
            with self.assertRaises(db.AdapterError):
                db.render(bad)

    def test_scripts_are_valid_bash_for_all_dialects(self):
        for dialect in db.DIALECTS:
            files = db.render(spec(dialect=dialect, table="items"))
            for name in ("precheck.sh", "backup.sh", "verify.sh"):
                result = subprocess.run(
                    ["bash", "-n"], input=files[name], text=True, capture_output=True
                )
                self.assertEqual(result.returncode, 0, f"{dialect}/{name}: {result.stderr}")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, CLI, "adapter", *args],
            capture_output=True, text=True, timeout=60,
        )

    def test_generates_directory(self):
        out = os.path.join(self.tmp.name, "adapters")
        result = self.invoke("sqlite", "--table", "items", "--where", "value = 'old'", "--out", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("precheck.sh", "backup.sh", "verify.sh", "precheck.sql", "README.md", "rollback.md"):
            self.assertTrue(os.path.exists(os.path.join(out, name)), name)

    def test_bad_table_exits_two(self):
        out = os.path.join(self.tmp.name, "x")
        result = self.invoke("sqlite", "--table", "bad name", "--where", "1=1", "--out", out)
        self.assertEqual(result.returncode, 2)
        self.assertIn("表名不合法", result.stderr)

    def test_existing_dir_refuses_without_force(self):
        out = os.path.join(self.tmp.name, "x")
        self.assertEqual(self.invoke("sqlite", "--table", "items", "--where", "1=1", "--out", out).returncode, 0)
        again = self.invoke("sqlite", "--table", "items", "--where", "1=1", "--out", out)
        self.assertEqual(again.returncode, 2)
        self.assertIn("--force", again.stderr)


@unittest.skipUnless(shutil.which("sqlite3"), "需要 sqlite3 CLI")
class SqliteEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.db_path = os.path.join(self.dir, "e2e.sqlite")
        self.reset_db()
        self.adapter_dir = os.path.join(self.dir, "adapters")
        db.write(db.DbAdapterSpec(
            dialect="sqlite",
            table="items",
            where="value = 'old'",
            after_where="value = 'new'",
            out=self.adapter_dir,
            name="items",
        ))
        self.env = dict(os.environ, RECEIPT_SQLITE_DB=self.db_path)
        self._old_env = os.environ.get("RECEIPT_SQLITE_DB")
        os.environ["RECEIPT_SQLITE_DB"] = self.db_path

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("RECEIPT_SQLITE_DB", None)
        else:
            os.environ["RECEIPT_SQLITE_DB"] = self._old_env
        self.tmp.cleanup()

    def reset_db(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        subprocess.run(
            ["sqlite3", self.db_path,
             "CREATE TABLE items(id INTEGER PRIMARY KEY, value TEXT);"
             "INSERT INTO items(value) VALUES ('old'),('old'),('keep');"],
            check=True,
        )

    def script(self, name: str) -> str:
        return os.path.join(self.adapter_dir, name)

    def test_scripts_work_directly(self):
        precheck = subprocess.run(["bash", self.script("precheck.sh")], env=self.env,
                                  capture_output=True, text=True, check=True)
        self.assertIn("hits=2", precheck.stdout)

        preview = subprocess.run(["bash", self.script("preview.sh")], env=self.env,
                                 capture_output=True, text=True, check=True)
        self.assertIn("old", preview.stdout)

        backup = os.path.join(self.dir, "backup.csv")
        subprocess.run(["bash", self.script("backup.sh"), backup], env=self.env,
                       capture_output=True, text=True, check=True)
        self.assertGreater(os.path.getsize(backup), 0)

        subprocess.run(py(
            f"import sqlite3;c=sqlite3.connect({self.db_path!r});"
            "c.execute(\"update items set value='new' where value='old'\");c.commit()"
        ), check=True)

        ok = subprocess.run(["bash", self.script("verify.sh"), "2"], env=self.env,
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        bad = subprocess.run(["bash", self.script("verify.sh"), "3"], env=self.env,
                             capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)

    def test_full_receipt_run_with_generated_scripts(self):
        self.reset_db()
        store = Store(os.path.join(self.dir, "receipts.jsonl"))
        cfg = load_config(GENERIC)
        backup = os.path.join(self.dir, "backup-run.csv")
        migrate = py(
            f"import sqlite3;c=sqlite3.connect({self.db_path!r});"
            "c.execute(\"update items set value='new' where value='old'\");c.commit()"
        )
        run_spec = RunSpec(
            intent="数据库适配器端到端",
            command=migrate,
            rollback="按备份 CSV 还原",
            scope="record-only",
            precheck=["bash", self.script("precheck.sh")],
            expect_hits=2,
            backup_command=["bash", self.script("backup.sh"), backup],
            backup_to=backup,
            verify_command=["bash", self.script("verify.sh"), "2"],
            by="ops",
            execute=True,
            timeout=60,
            receipt_dir=os.path.join(self.dir, "receipts"),
            log_dir=os.path.join(self.dir, "logs"),
        )
        outcome = pipeline.run(run_spec, cfg, store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        self.assertEqual(outcome.status, "closed")
        self.assertEqual(outcome.observed_hits, 2)
        self.assertEqual(store.integrity(), [])


if __name__ == "__main__":
    unittest.main()
