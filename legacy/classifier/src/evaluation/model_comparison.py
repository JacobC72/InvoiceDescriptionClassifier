import os
import mlflow
import pandas as pd
from mlflow.tracking import MlflowClient
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # legacy/classifier

def fetch_runs(experiment_name="Default"):
    client = mlflow.tracking.MlflowClient()
    exp = client.get_experiment_by_name(experiment_name)
    if exp is None:
        raise ValueError(f"Experiment '{experiment_name}' not found.")
    runs = client.search_runs(experiment_ids=[exp.experiment_id])
    return runs

def get_latest_successful_runs(experiment_name="Default"):
    client = MlflowClient()
    exp = client.get_experiment_by_name(experiment_name)
    runs = client.search_runs([exp.experiment_id])

    df = pd.DataFrame([
        {
            "run_id": r.info.run_id,
            "model": r.data.params.get("model"),
            "status": r.info.status,
            "start_time": r.info.start_time
        }
        for r in runs
        if r.data.params.get("model") is not None   # skip runs without model name
    ])

    # Only finished runs
    df = df[df["status"] == "FINISHED"]

    # Get latest run per model
    latest = df.sort_values("start_time").groupby("model").tail(1)

    # Extract run IDs
    latest_run_ids = latest["run_id"].tolist()
    return latest_run_ids

def build_dataframe(runs):
    rows = []

    for r in runs:
        rows.append({
            "run_id": r.info.run_id,
            "model": r.data.params.get("model"),
            "vectorizer": r.data.params.get("vectorizer"),
            "accuracy": r.data.metrics.get("accuracy") or None,
            "f1": (
                r.data.metrics.get("f1")
                or r.data.metrics.get("f1_score")
                or None
            ),
            "status": r.info.status,
        })

    df = pd.DataFrame(rows)

    # ensure existence of important columns
    for col in ["accuracy", "f1"]:
        if col not in df:
            df[col] = None

    return df

def save_reports(df):
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    df.to_csv(reports / "model_comparison.csv", index=False)
    print(f"Saved CSV: {reports / 'model_comparison.csv'}")

    df.to_html(reports / "model_comparison.html", index=False)
    print(f"Saved HTML: {reports / 'model_comparison.html'}")

def main():
    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    latest_run_ids = get_latest_successful_runs("Default")
    client = mlflow.tracking.MlflowClient()
    runs = [client.get_run(rid) for rid in latest_run_ids]

    df = build_dataframe(runs)

    # Sort by f1 if exists, else accuracy, else run_id
    sort_cols = [c for c in ["f1", "accuracy"] if c in df.columns]
    df = df.sort_values(sort_cols or ["run_id"], ascending=False)

    print(df)
    save_reports(df)

if __name__ == "__main__":
    main()