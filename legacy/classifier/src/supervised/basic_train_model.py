import pandas as pd
from sklearn.pipeline import Pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.metrics import classification_report
import joblib
from pathlib import Path
import mlflow
import mlflow.sklearn

ROOT = Path(__file__).resolve().parents[2]  # legacy/classifier

def train_model(train_path, model_path):
    train_df = pd.read_csv(train_path)

    X_train, y_train = train_df["Description"], train_df["Category"]

    model = Pipeline([
        ("tfidf", TfidfVectorizer(max_features=5000, ngram_range=(1,2))),
        ("clf", LogisticRegression(max_iter=300))
    ])

    model.fit(X_train, y_train)

    Path(model_path).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_path)
    print(f"Model saved to {model_path}")

def evaluate_model(model_path, test_path):
    test_df = pd.read_csv(test_path)
    X_test, y_test = test_df["Description"], test_df["Category"]
    model = joblib.load(model_path)
    preds = model.predict(X_test)

    acc = accuracy_score(y_test, preds)
    f1 = f1_score(y_test, preds, average="weighted")

    print(classification_report(y_test, preds))
    return {"accuracy": acc, "f1": f1}

if __name__ == "__main__":
    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    with mlflow.start_run():
        # Log parameters
        mlflow.log_param("vectorizer", "tfidf")
        mlflow.log_param("model", "logistic_regression")

        # Train model
        model = train_model(
        ROOT / "data/processed/train.csv",
        ROOT / "app/model/invoice_classifier.pkl"
        )

        # Evaluate
        metrics = evaluate_model(ROOT / "app/model/invoice_classifier.pkl", ROOT / "data/processed/test.csv")
        mlflow.log_metric("f1_score", metrics["f1"])
        mlflow.log_metric("accuracy", metrics["accuracy"])

        # Save and log model
        mlflow.sklearn.log_model(model, artifact_path="model")

        print("Run logged:", mlflow.active_run().info.run_id)