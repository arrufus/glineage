from datetime import datetime, timezone

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.providers.openlineage.extractors import OperatorLineage
from openlineage.client.event_v2 import Dataset


class FixtureReader(BashOperator):
    def get_openlineage_facets_on_start(self):
        return OperatorLineage(inputs=[Dataset(namespace="postgresql://warehouse", name="crm.public.customer")])

    def get_openlineage_facets_on_complete(self, task_instance):
        return OperatorLineage()


with DAG(
    dag_id="glineage_m0",
    start_date=datetime(2026, 11, 22, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
):
    FixtureReader(
        task_id="read_customers",
        bash_command="true",
    )
