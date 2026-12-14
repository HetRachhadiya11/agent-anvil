"""Create a local Azure SQL script for the two verified files. Makes no database connection."""
from pathlib import Path
import csv
import sys
from bootstrap import inputs

def quote(text):
    return "N'" + text.replace("'","''") + "'"

def stage(out,folder):
    files = inputs(folder)
    columns = "Branch_ID Dealer_ID Model_ID Revenue Units_Sold Date_ID Day Month Year BranchName DealerName Product_Name".split()
    rows = []
    for batch, path in enumerate(files,1):
        with open(path,encoding="utf-8-sig",newline="") as src:
            ds = csv.DictReader(src)
            if ds.fieldnames != columns:
                raise ValueError("Unexpected headers")
            for i, row in enumerate(ds,1):
                rows.append(f"({batch},{i},"+",".join(quote(row[col]) for col in columns)+")")
    assert len(rows)==1853
    with out.open("x", encoding="utf-8-sig", newline="\n") as f:
        f.write("""-- New, dedicated Azure SQL sandbox only. Run in a client that respects GO.
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF SCHEMA_ID(N'sales_lab') IS NOT NULL THROW 51000, 'Lab schema already exists. Stop.', 1;
EXEC(N'CREATE SCHEMA sales_lab');
CREATE TABLE sales_lab.manifest(
    batch_id int PRIMARY KEY, committed_at datetime2 NULL
);
INSERT INTO sales_lab.manifest(batch_id) VALUES (1),(2);
CREATE TABLE sales_lab.source_sales(
    batch_id int NOT NULL REFERENCES sales_lab.manifest(batch_id),
    row_no int NOT NULL,
""")
        f.write("".join(f"    [{col}] nvarchar(128) NOT NULL,\n" for col in columns))
        f.write("    PRIMARY KEY(batch_id,row_no)\n);\n")
        for i in range(0,len(rows),400):
            f.write("INSERT INTO sales_lab.source_sales VALUES\n"+",\n".join(rows[i:i+400])+";\n")
        f.write("""EXEC(N'CREATE PROCEDURE sales_lab.commit_batch @batch_id int AS
BEGIN
    SET NOCOUNT ON;
    UPDATE sales_lab.manifest SET committed_at = SYSUTCDATETIME()
    WHERE batch_id=@batch_id AND committed_at IS NULL;
END;');
COMMIT TRANSACTION;
SELECT batch_id, COUNT(*) AS source_rows FROM sales_lab.source_sales GROUP BY batch_id;
GO
""")
    print("Wrote",out,"with",len(rows),"rows.")

if __name__ == "__main__":
    stage(Path("stage.sql"), Path(sys.argv[1] if len(sys.argv)>1 else "inputs"))
