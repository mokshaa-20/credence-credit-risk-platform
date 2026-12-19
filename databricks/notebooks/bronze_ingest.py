# Databricks notebook source
import re
from importlib import import_module
from typing import Any


_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_identifier(value: str, label: str) -> str:
    if not _SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(
            f"{label} must start with a letter or underscore and contain only "
            "letters, numbers, and underscores."
        )
    return value


def run_bronze_ingestion(
    spark: Any,
    dbutils: Any,
    *,
    catalog: str,
    schema: str,
    volume: str,
    bronze_table: str,
) -> None:
    catalog = _validate_identifier(catalog, "Catalog")
    schema = _validate_identifier(schema, "Schema")
    volume = _validate_identifier(volume, "Volume")
    bronze_table = _validate_identifier(bronze_table, "Bronze table")

    # PySpark is provided by Databricks and is intentionally not a local dependency.
    F = import_module("pyspark.sql.functions")

    volume_root = f"/Volumes/{catalog}/{schema}/{volume}"
    source_path = f"{volume_root}/uploads/csv"
    schema_location = f"{volume_root}/metadata/bronze/csv_schema"
    checkpoint_location = f"{volume_root}/metadata/bronze/csv_checkpoint"
    table_name = f"`{catalog}`.`{schema}`.`{bronze_table}`"

    dbutils.fs.mkdirs(schema_location)
    dbutils.fs.mkdirs(checkpoint_location)

    source_records = (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "csv")
        .option("cloudFiles.schemaLocation", schema_location)
        .option("cloudFiles.inferColumnTypes", "false")
        .option("cloudFiles.schemaEvolutionMode", "addNewColumns")
        .option("header", "true")
        .load(source_path)
    )

    bronze_records = (
        source_records.select(
            "*",
            F.col("_metadata.file_path").alias("_source_file_path"),
        ).withColumn("_ingested_at", F.current_timestamp())
    )

    query = (
        bronze_records.writeStream.format("delta")
        .outputMode("append")
        .option("checkpointLocation", checkpoint_location)
        .option("mergeSchema", "true")
        .trigger(availableNow=True)
        .toTable(table_name)
    )
    query.awaitTermination()
    print(f"Bronze ingestion completed for {table_name}.")


_notebook_globals = globals()
_notebook_dbutils = _notebook_globals.get("dbutils")
_notebook_spark = _notebook_globals.get("spark")

if _notebook_dbutils is not None and _notebook_spark is not None:
    _notebook_dbutils.widgets.text("catalog", "", "Unity Catalog catalog")
    _notebook_dbutils.widgets.text("schema", "", "Unity Catalog schema")
    _notebook_dbutils.widgets.text("volume", "", "Unity Catalog Volume")
    _notebook_dbutils.widgets.text(
        "bronze_table",
        "bronze_loan_applications",
        "Bronze Delta table",
    )

    run_bronze_ingestion(
        _notebook_spark,
        _notebook_dbutils,
        catalog=_notebook_dbutils.widgets.get("catalog"),
        schema=_notebook_dbutils.widgets.get("schema"),
        volume=_notebook_dbutils.widgets.get("volume"),
        bronze_table=_notebook_dbutils.widgets.get("bronze_table"),
    )
