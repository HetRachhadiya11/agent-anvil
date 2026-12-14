"""Generate an offline, aggregate-only report using just the Python standard library."""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

def summarise(folder):
    def read(table):
        with (Path(folder) / (table + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    labels = {row['model_key']:row['product'] for row in read("dim_model")}
    sales = read("fact_sales")
    grouped = defaultdict(lambda:[0,0,0])
    for r in sales:
        key = (int(r["batch_id"]), int(r["date_key"][:4]), labels[r["model_key"]])
        g = grouped[key]
        g[0] += 1
        g[1] += int(r["units"])
        g[2] += int(r["revenue"])
    assert len(sales)==1852 and sum(g[2] for g in grouped.values())==19314945671, "Expected the reference training data"
    assert sum(g[2] for k,g in grouped.items() if k[0]==2)==74061297
    return [list(k)+v for k,v in sorted(grouped.items())]

def make(folder, out):
    data = json.dumps(summarise(folder),ensure_ascii=True,separators=(",",":")).replace("<",r"\u003c")
    page = (Path(__file__).resolve().parent/"dashboard_template.html").read_text(encoding="utf-8")
    Path(out).write_text(page.replace("/*DATA*/[]",data),encoding="utf-8")
    print("Saved",out)

if __name__=="__main__":
    make(sys.argv[1] if len(sys.argv)>1 else "sales_run/powerbi",
         sys.argv[2] if len(sys.argv)>2 else "Car_Sales_Dashboard.html")
