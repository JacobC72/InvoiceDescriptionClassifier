import pandas as pd
import matplotlib.pyplot as plt
import joblib
from pathlib import Path
import mlflow
import mlflow.sklearn

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.svm import LinearSVC
from sklearn.neural_network import MLPClassifier
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.naive_bayes import MultinomialNB
from sklearn.neighbors import KNeighborsClassifier

from sklearn.model_selection import GridSearchCV
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    classification_report,
    ConfusionMatrixDisplay,
)

ROOT = Path(__file__).resolve().parents[2]  # legacy/classifier

classifiers = {
    "logistic_regression": LogisticRegression(max_iter=300),
    "svm": LinearSVC(),
    #"mlp": MLPClassifier(max_iter=300),
    "decision_tree": DecisionTreeClassifier(),
    "random_forest": RandomForestClassifier(),
    "naive_bayes": MultinomialNB(),
    "knn": KNeighborsClassifier(),
}

def load_data(train_path, test_path):
    train_df = pd.read_csv(train_path)
    test_df = pd.read_csv(test_path)

    X_train, y_train = train_df["Description"], train_df["Category"]
    X_test, y_test = test_df["Description"], test_df["Category"]

    return X_train, y_train, X_test, y_test

def vectorize_text(X_train, X_test):
    vectorizer = TfidfVectorizer(
        max_features=5000,
        ngram_range=(1, 2)
    )
    X_train_vec = vectorizer.fit_transform(X_train)
    X_test_vec = vectorizer.transform(X_test)
    return vectorizer, X_train_vec, X_test_vec

param_grids = {
    "logistic_regression": {
        "C": [0.1, 1, 10],
        "penalty": ["l2"],
        "solver": ["liblinear", "lbfgs"],
    },
    "svm": {
        "C": [0.1, 1, 10],
    },
    "random_forest": {
        "n_estimators": [100, 200],
        "max_depth": [None, 10, 20],
    },
    "knn": {
        "n_neighbors": [3, 5, 7],
        "weights": ["uniform", "distance"],
    },
}

def fit_classifier(name, clf, X_train, y_train, use_grid=True):
    """
    Returns (best_model, best_params_dict)
    """
    if use_grid and name in param_grids:
        grid = GridSearchCV(
            estimator=clf,
            param_grid=param_grids[name],
            scoring="f1_weighted",
            cv=3,
            n_jobs=-1,
            verbose=1,
        )
        grid.fit(X_train, y_train)
        return grid.best_estimator_, grid.best_params_
    else:
        clf.fit(X_train, y_train)
        return clf, {}

def evaluate_and_plot(name, model, X_test, y_test, artifact_dir):
    """Returns (accuracy, f1). Saves confusion matrix to MLflow."""
    preds = model.predict(X_test)

    acc = accuracy_score(y_test, preds)
    f1 = f1_score(y_test, preds, average="weighted")

    print(f"\n===== {name} =====")
    print(f"Accuracy: {acc:.4f}")
    print(f"F1: {f1:.4f}")
    print(classification_report(y_test, preds))

    # Save confusion matrix plot
    plt.figure(figsize=(6, 5))
    disp = ConfusionMatrixDisplay.from_predictions(
        y_test, preds, xticks_rotation=45, colorbar=False
    )
    disp.ax_.set_title(f"{name} — Confusion Matrix")
    plt.tight_layout()

    cm_path = Path(artifact_dir) / f"{name}_confusion_matrix.png"
    plt.savefig(cm_path)
    plt.close()

    mlflow.log_artifact(str(cm_path))

    return acc, f1

def get_misclassified_examples(model, X_raw, X_vec, y_true):

    # Ensure X_raw and y_true are pandas Series
    X_raw = pd.Series(X_raw).reset_index(drop=True)
    y_true = pd.Series(y_true).reset_index(drop=True)

    preds = model.predict(X_vec)
    preds = pd.Series(preds)

    wrong_idx = preds != y_true

    df_wrong = pd.DataFrame({
        "description": X_raw[wrong_idx],
        "true": y_true[wrong_idx],
        "pred": preds[wrong_idx]
    })

    return df_wrong.reset_index(drop=True)

def main():
    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    train_path = ROOT / "data/processed/train.csv"
    test_path = ROOT / "data/processed/test.csv"
    artifact_dir = ROOT / "artifacts"

    # Load + vectorize once
    X_train, y_train, X_test, y_test = load_data(train_path, test_path)
    vectorizer, X_train_vec, X_test_vec = vectorize_text(X_train, X_test)

    # Save tfidf vectorizer
    artifact_dir.mkdir(exist_ok=True)
    mlflow.sklearn.log_model(vectorizer, artifact_path="tfidf_vectorizer")

    results = []

    for name, clf in classifiers.items():
        with mlflow.start_run(run_name=name):

            mlflow.log_param("model", name)
            mlflow.log_param("vectorizer", "tfidf(max_features=5000, ngram=(1,2))")

            # Train (with or without grid search)
            model, best_params = fit_classifier(name, clf, X_train_vec, y_train)

            for p_name, p_value in best_params.items():
                mlflow.log_param(f"best_{p_name}", p_value)

            # Evaluate
            acc, f1 = evaluate_and_plot(
                name, model, X_test_vec, y_test, artifact_dir=artifact_dir
            )

            mlflow.log_metric("accuracy", acc)
            mlflow.log_metric("f1", f1)

            # Log model
            mlflow.sklearn.log_model(model, artifact_path=f"{name}_model")

            # Log misclassified examples
            df_wrong = get_misclassified_examples(
            model, X_test, X_test_vec, y_test
            )

            wrong_path = artifact_dir / f"{name}_misclassified.csv"
            df_wrong.to_csv(wrong_path, index=False)
            mlflow.log_artifact(wrong_path)

            # For leaderboard
            result_row = {"model": name, "accuracy": acc, "f1": f1}
            result_row.update({f"best_{k}": v for k, v in best_params.items()})
            results.append(result_row)

    # Leaderboard
    results_df = pd.DataFrame(results).sort_values("f1", ascending=False)
    print("\n===== Leaderboard (sorted by F1) =====")
    print(results_df)

    # Save leaderboard also to MLflow
    results_df_path = artifact_dir / "leaderboard.csv"
    results_df.to_csv(results_df_path, index=False)
    mlflow.log_artifact(results_df_path)


if __name__ == "__main__":
    main()