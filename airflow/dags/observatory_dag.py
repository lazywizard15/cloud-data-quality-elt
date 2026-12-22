"""Optional scheduled ingestion from a mounted retail source directory."""
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator

with DAG(dag_id="retail_quality_observatory", start_date=datetime(2026, 1, 1),
         schedule="0 7 * * *", catchup=False, max_active_runs=1,
         default_args={"retries": 0, "execution_timeout": timedelta(minutes=20)},
         tags=["data-quality", "observability"]) as dag:
    # Inject DQ_API_URL and DQ_OPERATOR_TOKEN via runtime secrets.
    BashOperator(task_id="validate_orders",
        bash_command="python /opt/project/scripts/submit_dataset.py /opt/project/data/raw/orders.csv")
