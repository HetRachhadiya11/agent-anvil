-- Run in Databricks SQL after editing the two placeholders.
-- Use a NEW lab schema on a catalog you administer. Stop if it already exists.
CREATE SCHEMA <catalog>.car_sales_lab;
CREATE EXTERNAL VOLUME <catalog>.car_sales_lab.landing
LOCATION 'abfss://sales-lab@<storage-account>.dfs.core.windows.net/landing/';
-- A storage credential and an external location governing this ADLS path must exist first.
-- The job identity needs USE CATALOG, USE SCHEMA, READ VOLUME and CREATE TABLE in the lab.
-- Keep the job identity as owner of the demo tables for reruns.
