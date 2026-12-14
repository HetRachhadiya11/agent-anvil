# Databricks notebook source
# MAGIC %md
# MAGIC ## Vehicle sales | One immutable batch per run
# MAGIC Requires a dedicated catalog.car_sales_lab schema with an external volume named landing.
# MAGIC The job writes demo_* tables only in this sandbox. Use a single writer.

# COMMAND ----------

dbutils.widgets.text("batch_id", "")
dbutils.widgets.text("target_schema", "")
batch_number = int(dbutils.widgets.get("batch_id"))
target_schema = dbutils.widgets.get("target_schema")

# COMMAND ----------

"""Incremental sales example. Uses the same transformations locally and on Databricks."""
import re
from pathlib import Path
from pyspark.sql import functions as F, Window

COLUMNS = ("Branch_ID Dealer_ID Model_ID Revenue Units_Sold Date_ID Day Month Year "
           "BranchName DealerName Product_Name").split()
EXPECTED_ROWS = {1: 1849, 2: 4}

def key(*cols):
    return F.sha2(F.to_json(F.struct(*[F.col(c) for c in cols])), 256)

def clean(raw):
    """Preserve source Date_ID only for auditing. It does not identify a unique day."""
    df = raw.select("batch_id", *[F.trim(F.col(k)).alias(k) for k in COLUMNS])
    text_day = F.concat_ws("-", "Year", F.lpad("Month", 2, "0"), F.lpad("Day", 2, "0"))
    df = (df.withColumn("sale_id", key(*COLUMNS))
          .withColumn("sale_date", F.try_to_timestamp(text_day, F.lit("yyyy-MM-dd")).cast("date"))
          .withColumn("amount", F.expr("try_cast(Revenue as bigint)"))
          .withColumn("quantity", F.expr("try_cast(Units_Sold as int)"))
          .withColumn("name_missing", F.coalesce(F.col("DealerName"), F.lit("")) == ""))
    missing = F.lit(False)
    for col in ["Branch_ID","Dealer_ID","Model_ID","BranchName","Product_Name"]:
        missing = missing | (F.coalesce(F.col(col), F.lit("")) == "")
    reason = (F.when(F.col("sale_date").isNull() |
                     ~F.col("Day").rlike("^[0-9]{1,2}$") | ~F.col("Month").rlike("^[0-9]{1,2}$"),
                     "Invalid calendar date")
              .when(missing, "Missing key or label")
              .when(F.col("amount").isNull() | (F.col("amount") < 0) |
                    F.col("quantity").isNull() | (F.col("quantity") <= 0), "Invalid measure"))
    df = df.withColumn("reject_reason", reason)
    rejected = df.filter("reject_reason is not null").select("batch_id", *COLUMNS, "reject_reason")
    valid = df.filter("reject_reason is null").select(
        "sale_id", "batch_id", "sale_date", F.col("Date_ID").alias("source_date_id"),
        F.col("Branch_ID").alias("branch_code"), F.col("BranchName").alias("branch_name"),
        F.col("Dealer_ID").alias("dealer_code"),
        F.when(F.col("name_missing"), "Unknown dealer").otherwise(F.col("DealerName")).alias("dealer_name"),
        "name_missing", F.col("Model_ID").alias("model_code"), F.col("Product_Name").alias("product"),
        F.col("amount").alias("revenue"), F.col("quantity").alias("units"))
    return valid, rejected

def dealer_history(silver):
    """Type 2 by arrival batch. The source does not provide effective timestamps."""
    versions = silver.select("dealer_code","dealer_name","batch_id").distinct()
    if versions.groupBy("dealer_code","batch_id").count().filter("count > 1").take(1):
        raise ValueError("A dealer has competing names in one batch. Resolve before publishing.")
    window = Window.partitionBy("dealer_code").orderBy("batch_id")
    changes = (versions.withColumn("prior_name", F.lag("dealer_name").over(window))
               .where("prior_name is null or prior_name <> dealer_name").drop("prior_name"))
    return (changes.withColumn("valid_to_batch", F.lead("batch_id").over(window))
            .withColumnRenamed("batch_id","valid_from_batch")
            .withColumn("dealer_key",key("dealer_code","valid_from_batch"))
            .withColumn("is_current",F.col("valid_to_batch").isNull()))

def dimensions(silver):
    dates = (silver.select("sale_date").distinct()
             .withColumn("date_key",F.date_format("sale_date","yyyyMMdd").cast("int"))
             .withColumn("calendar_year",F.year("sale_date"))
             .withColumn("month_start",F.trunc("sale_date","month")))
    branches = silver.select("branch_code","branch_name").distinct().withColumn("branch_key",key("branch_code"))
    models = silver.select("model_code","product").distinct().withColumn("model_key",key("model_code"))
    for df, name in [(branches,"branch_code"), (models,"model_code")]:
        if df.groupBy(name).count().filter("count > 1").take(1):
            raise ValueError(f"Conflicting {name} labels. Review before publish.")
    return {"dim_date":dates, "dim_branch":branches, "dim_model":models, "dim_dealer":dealer_history(silver)}

def make_facts(silver, dims):
    d=dims["dim_dealer"].alias("d")
    s=silver.alias("s")
    match = ((s.dealer_code == d.dealer_code) & (s.batch_id >= d.valid_from_batch)
             & (d.valid_to_batch.isNull() | (s.batch_id < d.valid_to_batch)))
    return (s.join(d,match,"inner").select("s.*","d.dealer_key")
            .join(dims["dim_model"].select("model_code","model_key"),"model_code")
            .join(dims["dim_branch"].select("branch_code","branch_key"),"branch_code")
            .join(dims["dim_date"].select("sale_date","date_key"),"sale_date")
            .select("sale_id","batch_id","date_key","branch_key","model_key","dealer_key","revenue","units"))

def totals(df):
    return df.agg(F.count("*").alias("sales"),F.countDistinct("sale_id").alias("unique_sales"),
                  F.sum("revenue").alias("revenue"),F.sum("units").alias("units")).first().asDict()

class SalesLake:
    """A single writer, two immutable batches, an audit checkpoint after all writes."""
    def __init__(self,spark,root=None,schema=None):
        self.spark = spark
        if bool(root) == bool(schema):
            raise ValueError("Set either a local root or a dedicated Unity Catalog schema")
        if schema and not re.fullmatch(r"[a-zA-Z0-9_]+[.]car_sales_lab(_[a-zA-Z0-9_]+)?",schema):
            raise ValueError("Use a dedicated catalog.car_sales_lab schema")
        self.schema = schema
        self.root = Path(root).resolve() if root else None

    def target(self,name):
        return f"{self.schema}.demo_{name}" if self.schema else str(self.root/name)

    def exists(self,name):
        if self.schema:
            return self.spark.catalog.tableExists(self.target(name))
        return (Path(self.target(name))/"_delta_log").is_dir()

    def get(self,name):
        if self.schema:
            return self.spark.table(self.target(name))
        return self.spark.read.format("delta").load(self.target(name))

    def put(self,name,df,mode="overwrite"):
        writer=df.write.format("delta").mode(mode)
        if self.schema:
            writer.saveAsTable(self.target(name))
        else:
            writer.save(self.target(name))

    def process(self,batch,path):
        if batch not in EXPECTED_ROWS:
            raise ValueError("The course source has only batches 1 and 2")
        raw = (self.spark.read.option("header",True).option("mode","FAILFAST")
               .option("escape",'"').csv(str(path)))
        if raw.columns != COLUMNS:
            raise ValueError(f"Unexpected CSV columns: {raw.columns}")
        incoming = raw.withColumn("batch_id",F.lit(batch).cast("int"))
        n = incoming.count()
        if n != EXPECTED_ROWS[batch]:
            raise ValueError(f"Expected {EXPECTED_ROWS[batch]} rows in batch {batch}, got {n}")
        last = self.get("audit").agg(F.max("batch_id")).first()[0] if self.exists("audit") else 0
        if batch > last+1:
            raise ValueError("Process batches in order")
        existing = self.get("bronze").filter(F.col("batch_id")==batch) if self.exists("bronze") else None
        staged = existing is not None and bool(existing.take(1))
        if staged:
            if existing.exceptAll(incoming).take(1) or incoming.exceptAll(existing).take(1):
                raise ValueError("Batch already exists with different contents")
        if batch<=last:
            if not staged:
                raise ValueError("Missing bronze history")
            return {"batch_id": batch,"state":"replay skipped","inserted":0,**totals(self.get("fact_sales"))}
        if not staged:
            self.put("bronze",incoming,"append")
        bronze = self.get("bronze").filter(F.col("batch_id")<=batch)
        valid, rejected = clean(bronze)
        # Rebuild these small derived tables. Retry after interruption reconstructs from bronze.
        summary = totals(valid)
        rejected_count = rejected.count()
        if (summary["sales"]+rejected_count!=bronze.count() or summary["sales"]==0 or
            summary["sales"]!=summary["unique_sales"]):
            raise ValueError("Missing or duplicate sales. Source has no unique transaction ID.")
        self.put("quarantine",rejected)
        self.put("silver",valid)
        silver=self.get("silver")
        dims = dimensions(silver)
        for name,df in dims.items():
            self.put(name,df)
        facts=make_facts(silver,{name:self.get(name) for name in dims})
        if totals(facts)!=summary:
            raise ValueError("Dimension joins lost or multiplied sales")
        self.put("fact_sales",facts)
        report = {"batch_id":batch,"batch_rows":n,"quarantined":rejected_count,
                  "missing_dealer_names":silver.filter("name_missing").count(),**summary}
        self.put("audit",self.spark.createDataFrame([report]),"append")
        return {"state":"committed",**report}

# COMMAND ----------

import json
lake = SalesLake(spark, schema=target_schema)
catalog, schema = target_schema.split(".")
source = f"/Volumes/{catalog}/{schema}/landing/sales_{batch_number}.csv"
run = lake.process(batch_number, source)
dbutils.notebook.exit(json.dumps(run))
