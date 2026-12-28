ARG AIRFLOW_VERSION=3.3.2
FROM apache/airflow:${AIRFLOW_VERSION}-python3.12

ARG AIRFLOW_VERSION

COPY airflow/requirements.txt /requirements.txt

RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.12.txt" \
    "apache-airflow==${AIRFLOW_VERSION}" \
    -r /requirements.txt

USER root

RUN apt-get update \
    && apt-get install --yes --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://public.cdn.getdbt.com/fs/install/install.sh \
    | sh -s -- --version 2.0.14 \
    && cp -L /root/.local/bin/dbt /usr/local/bin/dbt \
    && dbt --version

USER airflow

RUN mkdir -p /opt/airflow/auth-state

COPY --chown=airflow:root dbt /opt/airflow/dbt
COPY --chown=airflow:root airflow/docker/dbt-build-profiles.yml /tmp/profiles.yml
RUN cd /opt/airflow/dbt \
    && DBT_PROFILES_DIR=/tmp dbt deps \
    && DBT_PROFILES_DIR=/tmp dbt parse \
    && rm -f /tmp/profiles.yml

COPY --chown=airflow:root airflow/dags /opt/airflow/dags
COPY --chown=airflow:root airflow/include /opt/airflow/include
COPY --chown=airflow:root airflow/plugins /opt/airflow/plugins
COPY --chown=airflow:root --chmod=755 airflow/docker/airflow-init.sh /opt/airflow/docker/airflow-init.sh

ENV PYTHONPATH=/home/airflow/.local/lib/python3.12/site-packages:/opt/airflow
