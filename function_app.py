"""
Azure Function handler that serves predictions from a trained pipeline
(StandardScaler + RandomForestRegressor) for the diabetes dataset.
"""

import json
import os
import tempfile
import azure.functions as func
from azure.storage.blob import BlobServiceClient
import joblib

# --- Configuration ---
CONN_STR = os.environ["AzureWebJobsStorage"]
CONTAINER = os.environ.get("MODEL_CONTAINER", "modelos")
BLOB_NAME = os.environ.get("MODEL_BLOB", "pipeline_diabetes.pkl")

# Global in-memory cache: if the Function stays "warm" between invocations,
# the pipeline is not downloaded or loaded again on the next request.
_pipeline = None

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def _load_pipeline():
    """Download the pipeline from Blob Storage (if not cached) and load it."""
    global _pipeline
    if _pipeline is None:
        service = BlobServiceClient.from_connection_string(CONN_STR)
        blob = service.get_blob_client(container=CONTAINER, blob=BLOB_NAME)
        tmp_path = os.path.join(tempfile.gettempdir(), "pipeline_diabetes.pkl")
        with open(tmp_path, "wb") as f:
            f.write(blob.download_blob().readall())
        _pipeline = joblib.load(tmp_path)
    return _pipeline


@app.route(route="predict")
def predict(req: func.HttpRequest) -> func.HttpResponse:
    """
    Entry point of the Function (HTTP trigger).

    Expects a POST with JSON body containing the 10 features of the
    diabetes dataset in this order:
    age, sex, bmi, bp, s1, s2, s3, s4, s5, s6

    Example: {"features": [0.038, 0.050, 0.061, 0.021, -0.044,
                            -0.034, -0.043, -0.002, 0.019, -0.017]}
    """
    try:
        # 1. Extract features from the request body
        data = req.get_json()
        features = data["features"]

        if len(features) != 10:
            raise ValueError("Exactly 10 features are expected.")

        # 2. Load the pipeline (downloads from Blob Storage the first time)
        pipeline = _load_pipeline()

        # 3. Predict. The pipeline already includes the StandardScaler.
        prediction = pipeline.predict([features])[0]

        # 4. Return the response
        return func.HttpResponse(
            body=json.dumps({
                "prediction": round(float(prediction), 2),
                "note": "Predicted disease progression score (continuous value)"
            }),
            status_code=200,
            mimetype="application/json",
        )

    except (ValueError, KeyError) as e:
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=400,
            mimetype="application/json",
        )
    except Exception as e:
        return func.HttpResponse(
            body=json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json",
        )