# Databricks notebook source
# MAGIC %md
# MAGIC # Gold-layer quality checks and supersession chains
# MAGIC
# MAGIC Runs after `1_dim_gold`. Uses the same check code as the local tests (`src/quality`),
# MAGIC so a check that passes in CI behaves the same here.
# MAGIC
# MAGIC * writes every check result to `gold.quality_report` (one row per check per run),
# MAGIC * resolves supersession chains into `gold.gld_supersession_chain`,
# MAGIC * fails the job if any `error`-severity check fails, so a broken export never reaches
# MAGIC   the models silently.

# COMMAND ----------

import os
import sys
from datetime import UTC, datetime

sys.path.append(os.path.abspath("../src"))  # repo checkout in Databricks Repos

import pandas as pd  # noqa: E402

from quality import checks, supersession  # noqa: E402

catalog_name = "yamaha-catalog"


def gold(name: str) -> pd.DataFrame:
    return spark.table(f"`{catalog_name}`.gold.{name}").toPandas()  # noqa: F821  (spark is provided by Databricks)


# COMMAND ----------

orders = pd.concat([gold("gld_mc_spareparts_orders"), gold("gld_obm_spareparts_orders")], ignore_index=True)
dealers = spark.table(f"`{catalog_name}`.silver.slv_dealers").toPandas()  # noqa: F821
stock = gold("gld_stock_position")
unit_sales = gold("gld_unit_sales")

results = (
    checks.check_orders(orders, dealers)
    + checks.check_stock_position(stock)
    + checks.check_unit_sales(unit_sales)
)

# COMMAND ----------

chain, chain_report = supersession.resolve(stock)
spark.createDataFrame(chain).write.format("delta").mode("overwrite").saveAsTable(  # noqa: F821
    f"`{catalog_name}`.gold.gld_supersession_chain"
)
print(chain_report["counts"])

# COMMAND ----------

run_at = datetime.now(UTC).isoformat()
report = pd.DataFrame([{**r.as_dict(), "examples": str(r.examples[:5]), "run_at": run_at} for r in results])
spark.createDataFrame(report).write.format("delta").mode("append").saveAsTable(  # noqa: F821
    f"`{catalog_name}`.gold.quality_report"
)
display(report)  # noqa: F821

errors = report[(~report["passed"]) & (report["severity"] == "error")]
if len(errors):
    raise RuntimeError(f"{len(errors)} gold-layer checks failed: {errors['check'].tolist()}")
