import mlflow
import pandas as pd

def get_experiment_runs(experiment_name="Default"):
    client = mlflow.tracking.MlflowClient()
    exp = client.get_experiment_by_name(experiment_name)

    if exp is None:
        raise ValueError(f"Experiment '{experiment_name}' does not exist.")

    runs = client.search_runs(experiment_ids=[exp.experiment_id])
    return runs