"""A minimal, offline stand-in for `dbt build` on SQLite.

The real project runs with dbt + DuckDB (see README and CI). This harness lets
the SQL be exercised without installing anything beyond Python: it renders the
dbt models with Jinja, runs them in dependency order against SQLite, applies
incremental delete+insert semantics, and executes the schema and singular
tests. It intentionally supports only the dbt features this project uses.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import jinja2
import yaml

DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"
SCHEMAS = ["bronze", "silver", "gold"]


@dataclass
class Model:
    name: str
    schema: str
    sql: str
    deps: set[str] = field(default_factory=set)
    config: dict = field(default_factory=dict)


class Runner:
    def __init__(self, warehouse: str):
        self.warehouse = Path(warehouse)
        self.con = sqlite3.connect(self.warehouse)
        raw = str(self.warehouse.with_suffix("")) + "_raw.db"
        self.con.execute(f"attach database '{raw}' as raw")
        for s in SCHEMAS:
            path = str(self.warehouse.with_suffix("")) + f"_{s}.db"
            self.con.execute(f"attach database '{path}' as {s}")
        project = yaml.safe_load((DBT_DIR / "dbt_project.yml").read_text())
        self.vars = project.get("vars", {})
        self.macros = "\n".join(p.read_text() for p in sorted((DBT_DIR / "macros").glob("*.sql")))
        generic = "\n".join(p.read_text() for p in sorted((DBT_DIR / "tests/generic").glob("*.sql")))
        generic = re.sub(r"{%\s*test\s+(\w+)\(", r"{% macro test_\1(", generic)
        self.generic_tests = re.sub(r"{%\s*endtest\s*%}", "{% endmacro %}", generic)
        self.env = jinja2.Environment(undefined=jinja2.StrictUndefined, extensions=["jinja2.ext.do"])
        self.models = self._discover()

    # ---------------------------------------------------------------- models
    def _discover(self) -> dict[str, Model]:
        models = {}
        for path in sorted((DBT_DIR / "models").rglob("*.sql")):
            schema = path.parent.name
            sql = path.read_text()
            deps = set(re.findall(r"ref\(\s*'(\w+)'\s*\)", sql))
            models[path.stem] = Model(path.stem, schema, sql, deps)
        return models

    def order(self) -> list[str]:
        done, out = set(), []

        def visit(n: str, stack=()):
            if n in done:
                return
            if n in stack:
                raise RuntimeError(f"cycle: {stack + (n,)}")
            for d in self.models[n].deps:
                visit(d, stack + (n,))
            done.add(n)
            out.append(n)

        for n in self.models:
            visit(n)
        return out

    def _exists(self, m: Model) -> bool:
        q = f"select 1 from {m.schema}.sqlite_master where type='table' and name=?"
        return self.con.execute(q, [m.name]).fetchone() is not None

    def render(self, text: str, model: Model | None = None, incremental: bool = False, **extra) -> str:
        cfg: dict = {}

        def config(**kw):
            cfg.update(kw)
            return ""

        ctx = dict(
            ref=lambda n: f"{self.models[n].schema}.{n}",
            source=lambda s, t: f"{s}.{t}",
            var=lambda k, d=None: self.vars.get(k, d),
            config=config,
            is_incremental=lambda: incremental,
            this=f"{model.schema}.{model.name}" if model else None,
            target=type("T", (), {"type": "sqlite", "schema": "main"})(),
            **extra,
        )
        out = self.env.from_string(self.macros + "\n" + text).render(**ctx)
        if model is not None:
            model.config = cfg
        return out

    def run_model(self, name: str, full_refresh: bool = False) -> int:
        m = self.models[name]
        self.render(m.sql, m)  # populate config
        incremental = (m.config.get("materialized") == "incremental"
                       and not full_refresh and self._exists(m))
        sql = self.render(m.sql, m, incremental=incremental)
        target = f"{m.schema}.{m.name}"
        if incremental:
            key = m.config["unique_key"]
            self.con.execute("drop table if exists temp.__new")
            self.con.execute(f"create temp table __new as {sql}")
            self.con.execute(f"delete from {target} where {key} in (select {key} from temp.__new)")
            self.con.execute(f"insert into {target} select * from temp.__new")
        else:
            self.con.execute(f"drop table if exists {target}")
            self.con.execute(f"create table {target} as {sql}")
        self.con.commit()
        return self.con.execute(f"select count(*) from {target}").fetchone()[0]

    # ----------------------------------------------------------------- tests
    def _schema_tests(self):
        for yml in sorted((DBT_DIR / "models").rglob("*.yml")):
            doc = yaml.safe_load(yml.read_text()) or {}
            for src in doc.get("sources", []):
                for t in src.get("tables", []):
                    for col in t.get("columns", []):
                        for test in col.get("tests", []):
                            yield f"{src['name']}.{t['name']}", col["name"], test
            for mdl in doc.get("models", []):
                rel = f"{self.models[mdl['name']].schema}.{mdl['name']}"
                for col in mdl.get("columns", []):
                    for test in col.get("tests", []):
                        yield rel, col["name"], test
                for test in mdl.get("tests", []):
                    yield rel, None, test

    def _test_sql(self, rel: str, col: str | None, test) -> str:
        name, args = (test, {}) if isinstance(test, str) else next(iter(test.items()))
        if name == "unique":
            return f"select {col} from {rel} where {col} is not null group by {col} having count(*) > 1"
        if name == "not_null":
            return f"select * from {rel} where {col} is null"
        if name == "accepted_values":
            vals = ", ".join(f"'{v}'" for v in args["values"])
            return f"select * from {rel} where {col} not in ({vals})"
        if name == "relationships":
            to = self.render("{{ " + args["to"] + " }}")
            return (f"select c.{col} from {rel} c left join {to} p on c.{col} = p.{args['field']} "
                    f"where c.{col} is not null and p.{args['field']} is null")
        call = "{{ test_%s(model=%r, %s) }}" % (
            name, rel, ", ".join(f"{k}={v!r}" for k, v in args.items()))
        return self.render(self.generic_tests + "\n" + call)

    def run_tests(self) -> list[tuple[str, int]]:
        results = []
        for rel, col, test in self._schema_tests():
            sql = self._test_sql(rel, col, test)
            n = self.con.execute(f"select count(*) from ({sql})").fetchone()[0]
            label = test if isinstance(test, str) else next(iter(test))
            results.append((f"{label}:{rel}{'.' + col if col else ''}", n))
        for path in sorted((DBT_DIR / "tests").glob("*.sql")):
            sql = self.render(path.read_text())
            n = self.con.execute(f"select count(*) from ({sql})").fetchone()[0]
            results.append((f"singular:{path.stem}", n))
        return results

    def build(self, full_refresh: bool = False) -> dict[str, int]:
        return {n: self.run_model(n, full_refresh) for n in self.order()}
