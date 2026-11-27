"""Airflow orchestration for the retail ELT pipeline.
Requires apache-airflow in the runtime image.
"""
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator

DEFAULT_ARGS = {
    "owner": "data-engineering",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="retail_cloud_elt",
    default_args=DEFAULT_ARGS,
    start_date=datetime(2026, 1, 1),
    schedule="0 6 * * *",
    catchup=False,
    max_active_runs=1,
    tags=["etl", "data-quality", "analytics"],
) as dag:
    ingest_transform_load = BashOperator(
        task_id="ingest_transform_load",
        bash_command="python /opt/project/src/pipeline.py --db-url $DATABASE_URL",
    )
    dbt_test = BashOperator(
        task_id="dbt_test",
        bash_command="cd /opt/project/dbt && dbt test --profiles-dir .",
    )
    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command="cd /opt/project/dbt && dbt build --profiles-dir .",
    )
    ingest_transform_load >> dbt_test >> dbt_build
