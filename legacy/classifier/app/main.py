from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import joblib
from pathlib import Path

app = FastAPI(title="Invoice Line Categorisation")

# load model
model_path = Path(__file__).parent / "model" / "invoice_classifier.pkl"
model = joblib.load(model_path)

class InvoiceItem(BaseModel):
    description: str

# ---------- HTML FRONTEND ----------
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

# ---------- API ENDPOINT ----------
@app.post("/predict", response_class=JSONResponse)
def predict_category(item: InvoiceItem):
    pred = model.predict([item.description])[0]
    return {"predicted_category": pred}