"""Run the full exercise. No Azure connection or keys required."""
import argparse
import json
import csv
from pathlib import Path
from bootstrap import inputs, local_spark
from pipeline import SalesLake, F, totals, dealer_history

def verify(lake,reports):
    table=lake.get
    checks={}
    def check(name,ok):
        checks[name]=bool(ok)
        if not ok:
            raise AssertionError(name)
    check("Two committed batches",table("audit").count()==2)
    check("Initial sales and units",reports[0]["sales"]==1848 and reports[0]["units"]==3734)
    check("Four additional sales",reports[1]["sales"]-reports[0]["sales"]==4)
    check("Incremental amount",reports[1]["revenue"]-reports[0]["revenue"]==74061297)
    check("Replay changes nothing",reports[2]["state"]=="replay skipped" and
          all(reports[1][key]==reports[2][key] for key in ("sales","units","revenue")))
    check("Source count",table("bronze").count()==1853)
    bad=table("quarantine").collect()
    check("One impossible date",len(bad)==1 and (bad[0].Year,bad[0].Month,bad[0].Day)==("2019","2","29"))
    check("Dealer placeholders",table("silver").filter("name_missing").count()==31)
    gold=totals(table("fact_sales"))
    check("Totals and unique sale IDs",gold==dict(sales=1852,unique_sales=1852,units=3744,revenue=19314945671))
    check("No multiplication or lost facts",gold==totals(table("silver")))
    dates=table("silver").groupBy("batch_id").agg(F.max("sale_date").alias("latest")).orderBy("batch_id").collect()
    check("Date watermark would miss four sales",str(dates[0].latest)=="2020-12-31" and str(dates[1].latest)=="2020-05-31")
    # A separate made-up dealer to exercise an actual change. Never written to the lake.
    sample=lake.spark.createDataFrame([("X","Old",1),("X","Old",2),("X","New",3)],
                                       "dealer_code string, dealer_name string, batch_id int")
    hist=dealer_history(sample).orderBy("valid_from_batch").collect()
    check("Type 2 history for a synthetic rename",[(x.valid_from_batch,x.valid_to_batch,x.is_current) for x in hist]==[(1,3,False),(3,None,True)]
          and hist[0].dealer_key!=hist[1].dealer_key)
    return checks

def export(lake,folder):
    folder.mkdir(parents=True,exist_ok=True)
    for name in ["fact_sales","dim_date","dim_model","dim_branch","dim_dealer","quarantine","audit"]:
        df=lake.get(name)
        first={"fact_sales":"sale_id","dim_date":"date_key","dim_model":"model_key",
               "dim_branch":"branch_key","dim_dealer":"dealer_key","audit":"batch_id"}.get(name,df.columns[0])
        with (folder/(name+".csv")).open("w",encoding="utf-8",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(df.columns)
            writer.writerows(df.orderBy(first).toLocalIterator())

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=Path("sales_run"))
    p.add_argument("--inputs",type=Path,default=Path("inputs"))
    args=p.parse_args()
    files=inputs(args.inputs)
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=False)
    spark=local_spark(root)
    try:
        lake=SalesLake(spark,root=root/"delta")
        runs=[]
        for index in (1,2,2):
            report=lake.process(index,files[index-1])
            print(report,flush=True)
            runs.append(report)
        checks=verify(lake,runs)
        export(lake,root/"powerbi")
        with (root/"validation.json").open("w") as fp:
            json.dump({"spark":spark.version,"runs":runs,"checks":checks},fp,indent=2)
        print(sum(checks.values()),"checks passed")
    finally:
        spark.stop()
