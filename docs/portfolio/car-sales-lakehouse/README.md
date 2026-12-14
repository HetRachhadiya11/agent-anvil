# Car Sales Lakehouse

[Het Rachhadiya’s portfolio](../../MAINTAINER.md) · [Applied case studies](../../CASE_STUDIES.md)

**How can a sales report include late transactions without counting them twice?** The initial file already includes a sale on 31 December 2020. Every row in the next file is from May 2020. Filtering for newer sale dates would silently lose all four records.

This PySpark and Delta Lake project tracks file arrivals separately from transaction dates. It builds a star schema for Power BI, checks the joins and tests a repeat delivery against the same tables.

[Open the notebook](Car_Sales_Lakehouse.ipynb) · [Inspect all 12 checks](examples/validation.json) · [Download the offline dashboard](https://raw.githubusercontent.com/HetRachhadiya11/agent-anvil/main/docs/portfolio/car-sales-lakehouse/Car_Sales_Dashboard.html) · [Explore the Azure templates](azure/SETUP.md)

![After the first load, 1,848 valid sales. Four late sales bring the total to 1,852. Replaying the second file adds zero sales.](run-summary.svg)

## The result

| Local run | Accepted sales | Units | Revenue in source units |
|---|---:|---:|---:|
| Initial delivery | 1,848 | 3,734 | 19,240,884,374 |
| Including late sales | 1,852 | 3,744 | 19,314,945,671 |
| After replay | 1,852 | 3,744 | 19,314,945,671 |

The second file adds 10 units and 74,061,297 in revenue. The source does not specify a currency. The total is a result for this sample only.

The offline [HTML report](Car_Sales_Dashboard.html) contains aggregate data. Save it locally and open it in a browser. Choose **Late sales only** and filter by year to inspect where the missing sales would have appeared.

## Design decisions

| Question | Implementation |
|---|---|
| How are late records captured? | Bronze stores each file under an immutable arrival batch. A retry compares all rows and their multiplicity before skipping an exact match. An altered delivery with the same batch ID stops the run. |
| What happens to suspect rows? | Silver separates the invalid date of 29 February 2019 for review. It retains 31 sales with blank dealer names under “Unknown dealer”, preserving their valid amounts and dates. |
| Which keys are reliable? | The source Date_ID repeats across days. The reporting key uses YYYYMMDD. With no transaction ID available, the lab hashes the 12 trimmed fields and stops on indistinguishable records. |
| How are changes tracked? | A Type 2 dealer dimension stores versions by the batch in which each change was first observed. A synthetic rename tests this logic because the source contains no real renames. |
| How do we know the joins worked? | Gold joins each valid sale to date, branch, model and dealer dimensions. The pipeline reconciles row count, distinct sale IDs, units and revenue against Silver before writing the fact table. |

See [pipeline.py](pipeline.py) for the transformations and [run.py](run.py) for the test assertions and exports.

## Reproduce the local run

This standalone portfolio example lives in the documentation folder. It uses its own environment and requirements. It runs independently of the Agent Anvil package.

The reference run used Python 3.12, Java 21, PySpark 4.0.1 and Delta Lake 4.0.0 on two Spark threads. Use a Java 17 or 21 JDK and Python 3.12. No Azure account is needed. On macOS, Linux or WSL, run the following in a new directory.

```sh
git clone --depth 1 https://github.com/HetRachhadiya11/agent-anvil.git
cd agent-anvil/docs/portfolio/car-sales-lakehouse
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
python dashboard.py sales_run/powerbi my_report.html
```

The [bootstrap code](bootstrap.py) verifies SHA-256 digests for two pinned CSVs from GitHub and the Delta JARs from Maven Central. The reference run used verified local copies. A fresh run requires internet access for these downloads. On subsequent runs, choose a new directory with `python run.py --output sales_run_2`. The replay test happens inside each run.

For Jupyter, use a fresh kernel and run [the standalone notebook](Car_Sales_Lakehouse.ipynb) from the top. Its Python code and reference outputs are included.

## Power BI

Use the seven CSVs generated under `sales_run/powerbi/`. Load `fact_sales` and the four dimensions. Connect each dimension to the matching key on the fact table in a one-to-many relationship with single-direction filtering. Use text for hash keys, whole numbers for date_key, units and revenue, and Date for sale_date. Keep the audit snapshots and rejected rows separate from the sales model.

| Dimension | Matching field in fact_sales |
|---|---|
| dim_date | date_key |
| dim_branch | branch_key |
| dim_model | model_key |
| dim_dealer | dealer_key |

Create these four measures individually.

```dax
Sales = COUNTROWS(fact_sales)
Units = SUM(fact_sales[units])
Revenue = SUM(fact_sales[revenue])
Revenue per Unit = DIVIDE([Revenue], [Units])
```

Filter batch_id to 2. The four sales should appear in May 2020. The dashboard is an HTML reference implementation. The repository provides the exports through code and includes the DAX for a separate Power BI build.

## Scope and attribution

- **Local execution.** The command-line run and notebook produced identical CSV outputs. Twelve pipeline checks passed. The dashboard was checked across 15 combinations of year and delivery filters.
- **Azure design.** [Data Factory resources](azure/adf), [Azure SQL staging](make_stage.py), a [Databricks notebook](azure/CarSalesLab.py) and [SQL reconciliation queries](azure/check_results.sql) are included. The templates have not been deployed or tested in a live Azure environment.
- **Limits.** A single writer appends new Bronze batches. This small exercise rebuilds downstream tables after each new delivery. Delta commits are per table. Real feeds would need a transaction ID, a correction policy and a plan for consistent publication across tables.
- **Source.** This AI-assisted learning project adapts [Ansh Lamba’s Azure data engineering bootcamp](https://www.youtube.com/watch?v=6_hXeNg9TJ0) using [the original sample data](https://github.com/anshlambagit/Azure-DE-Project-Resources/tree/e446bd0267a149f62afb6888ae87e8cc39d3e075/Raw%20Data). The reference implementation adds local execution, replay checks, a separate review table and an offline dashboard. Source records are retrieved from the original repository and are excluded from this one.
