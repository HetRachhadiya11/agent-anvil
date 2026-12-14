-- Databricks SQL. Run each query after both batches.
-- Replace <catalog> with the lab catalog name before running.
USE SCHEMA <catalog>.car_sales_lab;

-- Expect 1,852 sales, 1,852 unique sales, 3,744 units and 19,314,945,671 revenue.
SELECT COUNT(*) AS sales, COUNT(DISTINCT sale_id) AS unique_sales,
       SUM(units) AS units, SUM(revenue) AS revenue
FROM demo_fact_sales;

-- Expect two audit rows. These are snapshots. Do not sum their cumulative sales.
SELECT batch_id, batch_rows, sales, units, revenue, quarantined, missing_dealer_names
FROM demo_audit
ORDER BY batch_id;

-- Expect four sales, ten units and 74,061,297 revenue in the second batch.
SELECT s.batch_id, MIN(s.sale_date) AS earliest, MAX(s.sale_date) AS latest,
       COUNT(*) AS transactions, SUM(s.units) AS units, SUM(s.revenue) AS revenue
FROM demo_silver s
GROUP BY s.batch_id ORDER BY s.batch_id;

-- Expect a single record with an invalid calendar date.
SELECT `Year`, `Month`, `Day`, reject_reason FROM demo_quarantine;

-- Expect no rows. A missing or duplicated match would distort reporting.
SELECT f.sale_id
FROM demo_fact_sales f
LEFT JOIN demo_dim_date d ON f.date_key=d.date_key
LEFT JOIN demo_dim_model m ON f.model_key=m.model_key
LEFT JOIN demo_dim_branch b ON f.branch_key=b.branch_key
LEFT JOIN demo_dim_dealer g ON f.dealer_key=g.dealer_key
GROUP BY f.sale_id
HAVING COUNT(*) <> 1 OR COUNT(d.date_key) <> 1 OR COUNT(m.model_key) <> 1
    OR COUNT(b.branch_key) <> 1 OR COUNT(g.dealer_key) <> 1;
