"""Download the two pinned data files and set up local Apache Spark + Delta Lake."""
import hashlib
import os
from pathlib import Path
from urllib.request import urlopen

REVISION = "e446bd0267a149f62afb6888ae87e8cc39d3e075"
DATA_ROOT = "https://raw.githubusercontent.com/anshlambagit/Azure-DE-Project-Resources/" + REVISION + "/Raw%20Data/"
DIGESTS = {
    "SalesData.csv": "62f395551b40f516ded01dde982c5df55f7a0b677a90ae0913276b99a601c4ae",
    "IncrementalSales.csv": "7e4de354db3b7b82a45632e710fee43e6ded08cb6f7c8bbf13670fb7362d2c19"
}
JARS = {
    "delta-spark_2.13": "538511702aae0ef6973a6a70af3d4543c9009f8edbed786a00737e2d3cd7f04e",
    "delta-storage": "9bdb9fb450f1e119eba53feb427f331b0d09072d26485b8273883ad72c9a2e1d"
}

def obtain(url, path, digest):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        data = path.read_bytes()
    else:
        with urlopen(url, timeout=90) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Content differs from the pinned version. Check " + str(path))
    if not path.exists():
        path.write_bytes(data)
    return path.resolve()

def inputs(folder):
    return [obtain(DATA_ROOT + f, Path(folder) / f, sha) for f, sha in DIGESTS.items()]

def local_spark(folder):
    from pyspark.sql import SparkSession
    jar_folder = Path(os.environ.get("SALES_LAB_JARS", str(Path(folder) / "jars")))
    jars = [obtain(f"https://repo.maven.apache.org/maven2/io/delta/{lib}/4.0.0/{lib}-4.0.0.jar",
                   jar_folder / (lib + ".jar"), sha).as_uri() for lib, sha in JARS.items()]
    if SparkSession.getActiveSession() is not None:
        raise RuntimeError("Use a fresh local Python process or restart the notebook kernel first.")
    session = (SparkSession.builder.master("local[2]").appName("SalesLakehouse")
               .config("spark.jars", ",".join(jars))
               .config("spark.ui.enabled", "false")
               .config("spark.driver.bindAddress","127.0.0.1")
               .config("spark.driver.host","127.0.0.1")
               .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
               .config("spark.sql.catalog.spark_catalog","org.apache.spark.sql.delta.catalog.DeltaCatalog")
               .config("spark.sql.warehouse.dir",str(Path(folder).resolve() / "warehouse"))
               .config("spark.sql.shuffle.partitions", "2")
               .config("spark.databricks.delta.snapshotPartitions", "2")
               .config("spark.sql.session.timeZone","UTC").getOrCreate())
    session.sparkContext.setLogLevel("ERROR")
    return session
