import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import os
import mlflow
from mlflow.tracking import MlflowClient
from model_comparison import get_latest_successful_runs  # same folder; run as a script
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # legacy/classifier
REPORTS = ROOT / "reports"

def create_plots(df):
    os.makedirs(REPORTS / "plots", exist_ok=True)

    # Bar chart for F1
    if "f1" in df.columns:
        plt.figure(figsize=(12,6))
        sns.barplot(x="model", y="f1", data=df)
        plt.xticks(rotation=45)
        plt.tight_layout()
        plt.savefig(REPORTS / "plots/f1_scores.png")

    # Bar chart for accuracy
    if "accuracy" in df.columns:
        plt.figure(figsize=(12,6))
        sns.barplot(x="model", y="accuracy", data=df)
        plt.xticks(rotation=45)
        plt.tight_layout()
        plt.savefig(REPORTS / "plots/accuracy_scores.png")

def generate_summary_html(df):
    html = """
    <html>
    <head><title>Model Comparison Report</title></head>
    <body>
    <h1>Model Comparison Summary</h1>
    """

    html += df.to_html(index=False)

    html += """
    <h2>F1 Scores</h2>
    <img src="plots/f1_scores.png">

    <h2>Accuracy Scores</h2>
    <img src="plots/accuracy_scores.png">

    </body>
    </html>
    """

    with open(REPORTS / "model_report.html", "w", encoding="utf-8") as f:
        f.write(html)

    print("Saved: reports/model_report.html")

def add_confusion_matrices_to_html(html_path, output_folder=None):
    """
    Fetch confusion matrices from MLflow and embed them in the HTML report.
    """

    output_folder = output_folder or REPORTS / "confusion_matrices"
    client = MlflowClient()

    experiment = client.get_experiment_by_name("Default")

    latest_run_ids = get_latest_successful_runs("Default")
    runs = [client.get_run(rid) for rid in latest_run_ids]

    os.makedirs(output_folder, exist_ok=True)

    html_section = "<h2>Confusion Matrices</h2>\n"

    for r in runs:
        model_name = r.data.params.get("model") or r.info.run_id

        artifacts = client.list_artifacts(r.info.run_id)

        # Look for anything ending in _confusion_matrix.png
        for a in artifacts:
            if a.path.endswith("confusion_matrix.png"):
                local_path = client.download_artifacts(r.info.run_id, a.path)
                # Copy into output folder
                dest = os.path.join(output_folder, f"{model_name}_confusion_matrix.png")
                os.replace(local_path, dest)

                html_section += f"""
                <h3>{model_name}</h3>
                <img src="confusion_matrices/{model_name}_confusion_matrix.png" 
                     style="width:400px; border:1px solid #ccc; margin-bottom:20px;">
                """

    # Append to report
    with open(html_path, "a", encoding="utf-8") as f:
        f.write(html_section)

    print("Confusion matrices added to HTML report.")

def main():
    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    df = pd.read_csv(REPORTS / "model_comparison.csv")
    create_plots(df)
    generate_summary_html(df)

    add_confusion_matrices_to_html(REPORTS / "model_report.html")

if __name__ == "__main__":
    main()