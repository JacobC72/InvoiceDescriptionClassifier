import os
from pathlib import Path
import json

import pandas as pd
import numpy as np
import torch
from torch.utils.data import Dataset, DataLoader
from torch.optim import AdamW
from tqdm import tqdm

from sklearn.metrics import accuracy_score, f1_score, classification_report, ConfusionMatrixDisplay
import matplotlib.pyplot as plt

import mlflow

from transformers import BertTokenizerFast, BertForSequenceClassification, get_linear_schedule_with_warmup

ROOT = Path(__file__).resolve().parents[2]  # legacy/classifier


# ----------------------------
# Dataset
# ----------------------------
class InvoiceDataset(Dataset):
    def __init__(self, texts, labels, tokenizer, max_length=128):
        self.encodings = tokenizer(
            list(texts),
            truncation=True,
            padding=True,
            max_length=max_length,
        )
        self.labels = list(labels)

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, idx):
        item = {k: torch.tensor(v[idx]) for k, v in self.encodings.items()}
        item["labels"] = torch.tensor(self.labels[idx], dtype=torch.long)
        return item


# ----------------------------
# Training loop
# ----------------------------
def train_one_epoch(model, dataloader, optimizer, scheduler, device):
    model.train()
    total_loss = 0.0

    for batch in tqdm(dataloader, desc="Training", leave=False):
        batch = {k: v.to(device) for k, v in batch.items()}

        optimizer.zero_grad()
        outputs = model(**batch)
        loss = outputs.loss
        loss.backward()
        optimizer.step()
        if scheduler is not None:
            scheduler.step()

        total_loss += loss.item() * batch["input_ids"].size(0)

    return total_loss / len(dataloader.dataset)


def evaluate_model(model, dataloader, device):
    model.eval()
    all_labels = []
    all_preds = []

    with torch.no_grad():
        for batch in tqdm(dataloader, desc="Evaluating", leave=False):
            labels = batch["labels"].numpy()
            batch = {k: v.to(device) for k, v in batch.items()}

            outputs = model(**batch)
            logits = outputs.logits
            preds = logits.argmax(dim=-1).cpu().numpy()

            all_labels.append(labels)
            all_preds.append(preds)

    all_labels = np.concatenate(all_labels)
    all_preds = np.concatenate(all_preds)

    acc = accuracy_score(all_labels, all_preds)
    f1 = f1_score(all_labels, all_preds, average="weighted")
    report = classification_report(all_labels, all_preds, digits=4)

    return acc, f1, report, all_labels, all_preds


def get_misclassified_examples(texts, true_ids, pred_ids, id2label):
    texts = pd.Series(texts).reset_index(drop=True)
    y_true = pd.Series(true_ids)
    y_pred = pd.Series(pred_ids)

    wrong_mask = y_true != y_pred

    df_wrong = pd.DataFrame({
        "description": texts[wrong_mask].values,
        "true_label_id": y_true[wrong_mask].values,
        "pred_label_id": y_pred[wrong_mask].values,
        "true_label": [id2label[i] for i in y_true[wrong_mask].values],
        "pred_label": [id2label[i] for i in y_pred[wrong_mask].values],
    })

    return df_wrong.reset_index(drop=True)


def plot_confusion_matrix(y_true, y_pred, labels, save_path):
    disp = ConfusionMatrixDisplay.from_predictions(
        y_true,
        y_pred,
        display_labels=labels,
        xticks_rotation=45,
        colorbar=False,
    )
    disp.ax_.set_title("BERT – Confusion Matrix")
    plt.tight_layout()
    plt.savefig(save_path)
    plt.close()


# ----------------------------
# Main fineBERT function
# ----------------------------
def main():
    # ---- Paths ----
    mlflow.set_tracking_uri((ROOT / "mlruns").as_uri())
    train_path = ROOT / "data/processed/train.csv"
    test_path = ROOT / "data/processed/test.csv"
    artifacts_dir = ROOT / "artifacts_finebert"
    artifacts_dir.mkdir(exist_ok=True, parents=True)

    # ---- Hyperparameters ----
    model_name = "bert-base-uncased"
    max_length = 64
    batch_size = 16
    num_epochs = 3
    learning_rate = 2e-5
    weight_decay = 0.01

    # ---- Device ----
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    # ---- Load data ----
    train_df = pd.read_csv(train_path)
    test_df = pd.read_csv(test_path)

    X_train = train_df["Description"]
    y_train_raw = train_df["Category"]

    X_test = test_df["Description"]
    y_test_raw = test_df["Category"]

    # ---- Label mapping ----
    labels = sorted(y_train_raw.unique())
    label2id = {label: idx for idx, label in enumerate(labels)}
    id2label = {idx: label for label, idx in label2id.items()}

    y_train = y_train_raw.map(label2id).values
    y_test = y_test_raw.map(label2id).values

    # Save mapping for later use
    mapping_path = artifacts_dir / "label_mapping.json"
    with open(mapping_path, "w") as f:
        json.dump({"label2id": label2id, "id2label": id2label}, f, indent=2)

    # ---- Tokenizer & model ----
    tokenizer = BertTokenizerFast.from_pretrained(model_name)

    model = BertForSequenceClassification.from_pretrained(
        model_name,
        num_labels=len(labels),
        id2label=id2label,
        label2id=label2id,
    )
    model.to(device)

    # ---- Datasets & loaders ----
    train_dataset = InvoiceDataset(X_train, y_train, tokenizer, max_length=max_length)
    test_dataset = InvoiceDataset(X_test, y_test, tokenizer, max_length=max_length)

    train_loader = DataLoader(train_dataset, batch_size=batch_size, shuffle=True)
    test_loader = DataLoader(test_dataset, batch_size=batch_size, shuffle=False)

    # ---- Optimiser & scheduler ----
    optimizer = AdamW(model.parameters(), lr=learning_rate, weight_decay=weight_decay)

    num_training_steps = num_epochs * len(train_loader)
    scheduler = get_linear_schedule_with_warmup(
        optimizer,
        num_warmup_steps=int(0.1 * num_training_steps),
        num_training_steps=num_training_steps,
    )

    # ---- MLflow run ----
    with mlflow.start_run(run_name="finebert"):
        mlflow.log_param("model", model_name)
        mlflow.log_param("vectorizer", "bert-tokenizer")
        mlflow.log_param("max_length", max_length)
        mlflow.log_param("batch_size", batch_size)
        mlflow.log_param("num_epochs", num_epochs)
        mlflow.log_param("learning_rate", learning_rate)
        mlflow.log_param("weight_decay", weight_decay)
        mlflow.log_param("num_labels", len(labels))

        # Training loop
        for epoch in range(num_epochs):
            print(f"\nEpoch {epoch+1}/{num_epochs}")
            train_loss = train_one_epoch(model, train_loader, optimizer, scheduler, device)
            print(f"Train loss: {train_loss:.4f}")
            mlflow.log_metric("train_loss", train_loss, step=epoch)

        # Evaluation
        acc, f1, report, y_true_ids, y_pred_ids = evaluate_model(
            model, test_loader, device
        )
        print("\n===== fineBERT Evaluation =====")
        print(f"Accuracy: {acc:.4f}")
        print(f"F1 (weighted): {f1:.4f}")
        print(report)

        mlflow.log_metric("accuracy", acc)
        mlflow.log_metric("f1", f1)

        # Save classification report
        report_path = artifacts_dir / "finebert_classification_report.txt"
        with open(report_path, "w") as f:
            f.write(report)
        mlflow.log_artifact(str(report_path))

        # Misclassified examples
        df_wrong = get_misclassified_examples(
            X_test, y_true_ids, y_pred_ids, id2label
        )
        wrong_path = artifacts_dir / "finebert_misclassified.csv"
        df_wrong.to_csv(wrong_path, index=False)
        mlflow.log_artifact(str(wrong_path))

        # Confusion matrix
        cm_path = artifacts_dir / "finebert_confusion_matrix.png"
        plot_confusion_matrix(y_true_ids, y_pred_ids, labels, save_path=cm_path)
        mlflow.log_artifact(str(cm_path))

        # Save model & tokenizer
        save_dir = artifacts_dir / "finebert_model"
        save_dir.mkdir(exist_ok=True, parents=True)
        model.save_pretrained(save_dir)
        tokenizer.save_pretrained(save_dir)
        mlflow.log_artifacts(str(save_dir), artifact_path="finebert_model")


if __name__ == "__main__":
    main()