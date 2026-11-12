ARG AIRFLOW_VERSION=3.3.2
FROM apache/airflow:${AIRFLOW_VERSION}-python3.12

ARG AIRFLOW_VERSION

COPY requirements.txt /requirements.txt

RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.12.txt" \
    "apache-airflow==${AIRFLOW_VERSION}" \
    -r /requirements.txt

RUN mkdir -p /opt/airflow/auth-state

COPY --chown=airflow:root dags /opt/airflow/dags
COPY --chown=airflow:root include /opt/airflow/include
COPY --chown=airflow:root --chmod=755 docker/airflow-init.sh /opt/airflow/docker/airflow-init.sh

ENV PYTHONPATH=/home/airflow/.local/lib/python3.12/site-packages:/opt/airflow
