"""Register the timetable used by the Itaú fractional quote DAG."""

from airflow.plugins_manager import AirflowPlugin

from include.itau_corretora.timetable import B3FractionalQuoteTimetable


class ItauFractionalQuoteTimetablePlugin(AirflowPlugin):
    """Expose the B3 quote timetable to Airflow DAG serialization."""

    name = "itau_fractional_quote_timetable"
    timetables = [B3FractionalQuoteTimetable]
