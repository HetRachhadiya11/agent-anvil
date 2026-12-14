# Optional Azure practice environment

The local pipeline and dashboard are ready to run. This folder contains configuration templates for a separate cloud exercise. These templates have not been deployed to Azure. The cloud route requires your own authorised sandbox and may incur charges for SQL, storage, orchestration and compute. Review costs and limits before starting. Use isolated practice resources with short compute auto-termination. No cloud step is necessary to view the report.

## Data flow

1. `make_stage.py` prepares the two pinned deliveries for Azure SQL. This replaces a scheduled HTTP ingestion step with a reproducible one-time seed.
2. Data Factory reads the smallest uncommitted batch ID from SQL and writes that delivery to ADLS Gen2.
3. A Databricks task reads the corresponding file through a Unity Catalog external volume. It uses the same PySpark transformation code as the local run.
4. After a successful notebook exit, Data Factory marks the batch complete in the Azure SQL manifest. The Delta audit record allows an exact duplicate delivery to be skipped if the SQL step needs a retry.

## Configure the environment

### 1. Seed a dedicated Azure SQL database

From the top-level project directory run `python make_stage.py`. It downloads or verifies the pinned files and creates a new local `stage.sql`. The script makes no database connection. Read the SQL before using it. Execute it once against a fresh, dedicated test database with a client that supports GO. The script stops if the sales_lab schema already exists. Expect 1,849 rows for batch 1 and 4 rows for batch 2. Both manifest timestamps should start as NULL. Keep this database separate from business data.

### 2. Connect storage and compute

Use a dedicated ADLS Gen2 container called `sales-lab` with a `landing` directory. In your practice workspace, use a Unity Catalog storage credential and an authorised external location governing that directory. Select a compatible Unity Catalog compute environment with Spark 4, Delta Lake, and support for Unity Catalog volumes. Use managed tables in the lab schema. The schema or its parent catalog must have managed storage available outside the landing directory.

Replace the placeholders in `catalog.sql` and run it once in Databricks SQL. Use a simple catalog identifier such as `training`. The target schema would then be `training.car_sales_lab`. Only use a new dedicated schema. The notebook writes and replaces its own demo tables there.

Import `CarSalesLab.py` into Databricks as a **source notebook**. Check its actual workspace path against the pipeline parameter. The expected path is `/Shared/CarSalesLab`. Grant the job identity access to execute the notebook and use the selected compute. It needs USE CATALOG, USE SCHEMA, READ VOLUME and CREATE TABLE in this sandbox plus read and write access to its own demo tables. Do not add the local Spark bootstrap to the Databricks notebook.

### 3. Create Data Factory connections

Configure the three linked services in your own factory. Supply identity settings through your approved secret management or managed identity setup. Never commit keys or connection strings.

| Linked service name | Destination | Access needed for this exercise |
|---|---|---|
| ls_sales_sql | Azure SQL Database | SELECT on sales_lab.manifest and sales_lab.source_sales, EXECUTE on sales_lab.commit_batch |
| ls_sales_storage | ADLS Gen2 | Write, replace and inspect files under sales-lab/landing |
| ls_sales_dbx | Azure Databricks | Invoke the lab notebook on the selected Unity Catalog compute |

Test the three connections. Import the two JSON resources under `adf/dataset` and the pipeline under `adf/pipeline` using a development branch of an ADF Git-backed factory, or reproduce their configuration in the authoring interface. These are Data Factory resource definitions, not an ARM deployment. Inspect the diff and validate the resources in Data Factory. The pipeline has a single concurrent run. Do not attach an automatic schedule.

## Run and check

Use `targetSchema` set to the dedicated catalog and schema above. Check the `notebookPath` parameter. Trigger one manual test at a time.

| Run | Expected behaviour |
|---|---|
| 1 | NextBatch returns 1. StageCSV writes landing/sales_1.csv, BuildLake commits 1,848 valid sales and CommitBatch marks batch 1 complete. |
| 2 | NextBatch returns 2. The second file adds 4 sales and 10 units. The audit now has two rows. |
| 3 | NextBatch returns 0. HasData takes the empty branch. No copy or compute task should start. |

Replace the catalog placeholder in `check_results.sql`. Run it in Databricks SQL and compare its outputs with `examples/validation.json`. For a distinct replay test, manually run the imported lab notebook with batch_id set to 2 and target_schema set to the same schema. It should return **replay skipped** after checking the file. Keep the input immutable.

If a task fails, inspect the failed activity before retrying. Check the 12 source headers, the volume path and the identity executing the job. Do not mark a failed delivery as committed. If one delivery changes after it has been staged, investigate the change before replacing data. The small lab assumes one writer and has no cross-table transaction.

When finished, stop compute, check for active triggers and review resource costs. Remove only dedicated lab objects you own after saving any required evidence. Do not delete shared catalogs, storage or production resources.

## Technical references

- [Incremental loading in Azure Data Factory](https://learn.microsoft.com/en-us/azure/data-factory/tutorial-incremental-copy-overview)
- [Data Factory Azure SQL connector](https://learn.microsoft.com/en-us/azure/data-factory/connector-azure-sql-database)
- [ADLS Gen2 connector](https://learn.microsoft.com/en-us/azure/data-factory/connector-azure-data-lake-storage)
- [Databricks notebook activity](https://learn.microsoft.com/en-us/azure/data-factory/transform-data-databricks-notebook)
- [Unity Catalog volume privileges](https://learn.microsoft.com/en-us/azure/databricks/volumes/privileges)
- [Data Factory source control](https://learn.microsoft.com/en-us/azure/data-factory/source-control)
- [Delta and Spark version compatibility](https://docs.delta.io/releases/)
